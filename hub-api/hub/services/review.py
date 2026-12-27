"""Which facts a researcher has to check.

A fact is accepted automatically only when all of this holds; anything else waits for the researcher:
- Claude read it from a page the hub collected (not something an agent added or a person pasted in);
- its quote was found word for word, and its value fits the format;
- the process says it cannot change the result (FactKey.needs_review is off) and the page is surely about this alum,
  or it is a published value from a source the process trusts for it (FactKey.trusted_sources, such as RBI rates),
  or it comes from where the person describes it themselves (FactKey.main_sources: jobs on LinkedIn), has nothing in it
  that always needs a check (a pay figure), and comparing the sources left no doubt (merge.py);
- no other value for the same single-valued key disagrees with it;
- no researcher corrected or threw out the same thing in earlier research on this person.

Accepted facts stay visible, and a researcher can still correct or reject them."""
from __future__ import annotations

import json
import logging

from research_process import ResearchProcess

from .. import process as procs
from ..db import all_, audit, one, tx

AUTOMATIC = "automatic"
log = logging.getLogger("hub.review")


def _disagreeing(p: ResearchProcess, facts: list[dict]) -> set[int]:
    """Facts for a key that can hold only one value, when the values found differ."""
    by_key: dict[str, list[dict]] = {}
    for f in facts:
        fk = p.fact_key(f["key"])
        if f["status"] != "rejected" and fk and fk.kind != "list":
            by_key.setdefault(f["key"].lower(), []).append(f)
    return {f["id"] for fs in by_key.values() if len({json.dumps(f["value"], sort_keys=True) for f in fs}) > 1
            for f in fs}


def earlier(p: ResearchProcess, run: dict, conn=None) -> dict[int, str]:
    """Facts a researcher already corrected or threw out in earlier research on this person: Salesforce, or another
    source, still says the old thing. {fact id: what was decided last time}"""
    if conn is None:
        with tx() as c:
            return earlier(p, run, c)
    if not p.fact_name:
        return {}
    q = """select f.id, f.key, f.value, f.original_value, f.status, f.reason, f.decided_by, f.updated_at, e.source
           from facts.fact f join raw.evidence e on e.id=f.evidence_id
           join core.research_run r on r.id=f.run_id where f.validation_error is null and """
    past: dict[tuple, dict] = {}
    for f in all_(conn, q + """r.person_id=%s and r.version < %s and f.decided_by <> 'automatic' and (f.status='corrected'
                  or (f.status='rejected' and f.reject_kind in ('wrong','other_person'))) order by f.id""",
                  (run["person_id"], run["version"])):
        name = p.fact_name(f["key"], f["original_value"] or f["value"])
        if name:
            past[f["key"], f["source"], name] = f
    out = {}
    for f in all_(conn, q + "r.id=%s and f.status in ('proposed','confirmed') order by f.id", (run["id"],)) if past else ():
        o = past.get((f["key"], f["source"], p.fact_name(f["key"], f["value"])))
        if not o or (o["status"] == "corrected" and p.summarize_fact(f["key"], f["value"])
                     == p.summarize_fact(f["key"], o["value"])):
            continue
        did = f"corrected this to: {p.summarize_fact(o['key'], o['value'])}" if o["status"] == "corrected" else "rejected this"
        out[f["id"]] = (f"In earlier research ({o['updated_at']:%-d %b %Y}) {o['decided_by']} {did}."
                        + (f" Reason: {o['reason']}" if o["reason"] else ""))
    return out


def _automatic(p: ResearchProcess, f: dict) -> bool:
    fk = p.fact_key(f["key"])
    if fk is None or not f["extracted_by"].startswith("claude:") or not f["quote_verified"] or f["validation_error"]:
        return False
    if not f["source"] or (f["collector"] or "").startswith("researcher:"):
        return False
    if f["source"] in fk.trusted_sources:
        return True
    if f["identity"] != "confirmed":
        return False
    return not fk.needs_review or (f["source"] in fk.main_sources and not f["merge_note"]
                                   and not (fk.needs_check and fk.needs_check(f["value"])))


def accept(conn, run_id: int, p: ResearchProcess) -> int:
    """Accept what needs no researcher. Only ever touches facts nobody has decided on."""
    facts = all_(conn, """select f.*, e.source, e.collector from facts.fact f
                          left join raw.evidence e on e.id=f.evidence_id where f.run_id=%s order by f.id""", (run_id,))
    run = one(conn, "select id, person_id, version from core.research_run where id=%s", (run_id,))
    differ = _disagreeing(p, facts) | earlier(p, run, conn).keys()
    ids = [f["id"] for f in facts if f["status"] == "proposed" and f["id"] not in differ and _automatic(p, f)]
    if ids:
        conn.execute("update facts.fact set status='confirmed', decided_by=%s, updated_at=now() "
                     "where id = any(%s) and status='proposed'", (AUTOMATIC, ids))
        audit(conn, "hub", "facts.accepted_automatically", "research_run", run_id, facts=ids)
    return len(ids)


def accept_waiting() -> None:
    """At start-up: apply the same rule to research that was already waiting for a researcher."""
    with tx() as conn:
        runs = all_(conn, "select * from core.research_run where status='awaiting_confirmation' order by id")
    for run in runs:
        try:
            p = procs.for_run(run)
        except procs.NotInstalled:
            continue
        with tx() as conn:
            accept(conn, run["id"], p)


def checks(p: ResearchProcess, facts: list[dict], source_of: dict[int, str],
           before: dict[int, str] | None = None) -> dict[int, list[str]]:
    """What the researcher should look at, per fact id, in plain words."""
    live = [f for f in facts if f["status"] != "rejected"]
    out: dict[int, list[str]] = {i: [msg] for i, msg in (before or {}).items()}
    for i in _disagreeing(p, live):
        out.setdefault(i, []).append("Different values were found for this. Keep one and reject the others.")
    for f in live:
        if f["status"] == "proposed" and f.get("identity") not in (None, "confirmed") \
                and source_of.get(f["evidence_id"]) not in getattr(p.fact_key(f["key"]), "trusted_sources", ()):
            out.setdefault(f["id"], []).append("This page may be about someone else. Check that it is the same person.")
    for f in live:
        if f["status"] == "proposed" and f.get("merge_note"):
            out.setdefault(f["id"], []).append(f["merge_note"])
    if p.compare_facts:
        def label(f):
            s = source_of.get(f["evidence_id"])
            return (p.source(s).label if p.source(s) else s) if s else "a researcher's entry"
        try:
            found = p.compare_facts([{"id": f["id"], "key": f["key"], "value": f["value"], "source": label(f)}
                                     for f in live if not f["validation_error"]])
        except Exception:  # noqa: BLE001 — a hint must never stop the page from opening
            log.exception("comparing facts failed")
            found = {}
        for i, msgs in found.items():
            out.setdefault(i, []).extend(msgs)
    return out
