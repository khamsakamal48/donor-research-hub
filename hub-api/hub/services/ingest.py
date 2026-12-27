"""Load a feed version into Postgres: raw.feed_row (as received) → core.person (de-duplicated by ID) →
core.pipeline_membership (why this source put them in the pipeline).

People are matched on IDs only, never on name: many alumni share a name and a batch. A same-name, same-batch
person whose IDs do not rule out a match is kept separate and flagged, for a person to check."""
from __future__ import annotations

import re
from typing import Iterable

from hubfeeds.contract import FeedRow, Manifest

from ..db import J, audit, tx

ID_FIELDS = ("re_lookup_id", "re_constituent_id", "linkedin_url")
PERSON_FIELDS = ("full_name", "re_lookup_id", "re_constituent_id", "linkedin_url", "grad_year", "department",
                 "degree", "current_title", "current_company", "city", "country")


def _norm_name(s: str) -> str:
    return " ".join(re.sub(r"[^a-z ]", " ", s.lower()).split())


class _Index:
    """In-memory lookup of existing people, so a 35k-row feed does not do 140k queries."""

    def __init__(self, conn):
        self.by_lookup, self.by_cid, self.by_li, self.by_name = {}, {}, {}, {}
        self.known: dict[int, dict] = {}
        for r in conn.execute("select id, full_name, re_lookup_id, re_constituent_id, linkedin_url, grad_year "
                              "from core.person").fetchall():
            self.add(r["id"], r)

    def add(self, pid: int, r) -> None:
        """Add a person, or what another row taught us about one. Values already known are kept."""
        old = self.known.get(pid, {})
        r = {f: old.get(f) or r[f] for f in ("full_name", "grad_year", *ID_FIELDS)}
        self.known[pid] = r
        if r["re_lookup_id"]:
            self.by_lookup[r["re_lookup_id"]] = pid
        if r["re_constituent_id"]:
            self.by_cid[r["re_constituent_id"]] = pid
        if r["linkedin_url"]:
            self.by_li[r["linkedin_url"]] = pid
        if r["grad_year"]:
            self.by_name.setdefault((_norm_name(r["full_name"]), r["grad_year"]), set()).add(pid)

    def match(self, row: FeedRow) -> tuple[int | None, str]:
        if row.re_lookup_id and row.re_lookup_id in self.by_lookup:
            return self.by_lookup[row.re_lookup_id], "re_lookup_id"
        if row.re_constituent_id and row.re_constituent_id in self.by_cid:
            return self.by_cid[row.re_constituent_id], "re_constituent_id"
        if row.linkedin_url and row.linkedin_url in self.by_li:
            return self.by_li[row.linkedin_url], "linkedin_url"
        return None, "new"

    def lookalikes(self, row: FeedRow) -> list[int]:
        """People with the same name and batch whose IDs do not show they are someone else."""
        if not row.grad_year:
            return []
        return [pid for pid in sorted(self.by_name.get((_norm_name(row.full_name), row.grad_year), ()))
                if not any(self.known[pid][f] and getattr(row, f) and self.known[pid][f] != getattr(row, f)
                           for f in ID_FIELDS)]


def load_feed(man: Manifest, rows: Iterable[FeedRow], *, actor: str, source_kind: str = "feed") -> dict:
    # strongest first: if a source lists one person twice, the stronger row describes them
    rows = sorted(rows, key=lambda r: -(r.source_score if r.source_score is not None else float("-inf")))
    stats = {"rows": len(rows), "new_people": 0, "matched": {}, "needs_review": 0, "repeated_in_source": 0,
             "dropped_from_source": 0}
    with tx() as conn:
        conn.execute("""insert into core.source (id, label, description, kind) values (%s,%s,%s,%s)
                        on conflict (id) do update set label=excluded.label, description=excluded.description""",
                     (man.source, man.source_label, man.description, source_kind))
        dup = conn.execute("select id from raw.feed_version where source_id=%s and sha256=%s",
                           (man.source, man.sha256)).fetchone()
        if dup:
            return {**stats, "feed_version_id": dup["id"], "duplicate": True}
        fv = conn.execute(
            """insert into raw.feed_version (source_id, as_of, generated_at, generator, row_count, sha256, manifest, uploaded_by)
               values (%s,%s,%s,%s,%s,%s,%s,%s) returning id""",
            (man.source, man.as_of, man.generated_at, man.generator, man.row_count, man.sha256,
             J(man.model_dump(mode="json")), actor)).fetchone()["id"]
        idx = _Index(conn)
        seen_people: set[int] = set()
        for row in rows:
            pid, how = idx.match(row)
            vals = {f: getattr(row, f) for f in PERSON_FIELDS}
            if pid is None:
                alike = idx.lookalikes(row)
                pid = conn.execute(
                    f"""insert into core.person ({', '.join(PERSON_FIELDS)}) values ({', '.join(['%s'] * len(PERSON_FIELDS))})
                        on conflict do nothing returning id""", tuple(vals.values())).fetchone()
                if pid is None:  # a unique id collided with a row whose other ids differ — keep it separate for review
                    vals_r = {**vals, "re_lookup_id": None, "re_constituent_id": None, "linkedin_url": None}
                    pid = conn.execute(
                        f"""insert into core.person ({', '.join(PERSON_FIELDS)}, needs_merge_review)
                            values ({', '.join(['%s'] * len(PERSON_FIELDS))}, true) returning id""",
                        tuple(vals_r.values())).fetchone()
                    vals = vals_r
                    stats["needs_review"] += 1
                pid = pid["id"]
                idx.add(pid, vals)
                if alike:
                    conn.execute("update core.person set needs_merge_review = true where id = any(%s)", ([pid, *alike],))
                    stats["needs_review"] += 1
                stats["new_people"] += 1
            else:
                # fill gaps only; never overwrite what another source already established
                sets = ", ".join(f"{f} = coalesce({f}, %s)" for f in PERSON_FIELDS if f != "full_name")
                try:
                    with conn.transaction():
                        conn.execute(f"update core.person set {sets}, updated_at = now() where id = %s",
                                     (*[vals[f] for f in PERSON_FIELDS if f != "full_name"], pid))
                    idx.add(pid, vals)
                except Exception:  # an id already belongs to someone else: leave both, flag for review
                    conn.execute("update core.person set needs_merge_review = true where id = %s", (pid,))
                    stats["needs_review"] += 1
            stats["matched"][how] = stats["matched"].get(how, 0) + 1
            conn.execute("insert into raw.feed_row (feed_version_id, source_key, payload, person_id) values (%s,%s,%s,%s)",
                         (fv, row.source_key, J(row.model_dump(mode="json")), pid))
            if pid in seen_people:  # listed twice by this source under one ID: keep the stronger row, check the ID
                conn.execute("update core.person set needs_merge_review = true where id = %s", (pid,))
                stats["repeated_in_source"] += 1
                stats["needs_review"] += 1
                continue
            conn.execute(
                """insert into core.pipeline_membership
                       (person_id, source_id, source_key, feed_version_id, source_reason, source_score, attributes)
                   values (%s,%s,%s,%s,%s,%s,%s)
                   on conflict (person_id, source_id) do update set source_key=excluded.source_key,
                       feed_version_id=excluded.feed_version_id, source_reason=excluded.source_reason,
                       source_score=excluded.source_score, attributes=excluded.attributes,
                       last_seen=now(), active=true""",
                (pid, man.source, row.source_key, fv, row.source_reason, row.source_score, J(row.source_attributes)))
            seen_people.add(pid)
        dropped = conn.execute(
            """update core.pipeline_membership set active=false
               where source_id=%s and feed_version_id <> %s and active returning person_id""",
            (man.source, fv)).fetchall()
        stats["dropped_from_source"] = len(dropped)
        stats["feed_version_id"] = fv
        audit(conn, actor, "feed.loaded", "feed_version", fv, source=man.source, **{k: v for k, v in stats.items()
                                                                                    if k != "feed_version_id"})
    return stats
