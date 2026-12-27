"""Research requests: a fundraiser's file of alumni to research.

1. upload   → every row is matched to the hub's people and sorted into a group that says, in plain words, what will
               happen to it. Nothing is added or started yet.
2. review   → the uploader picks the right person where only a name was given, chooses whether to re-research
               people with a recent result, or leaves rows out.
3. submit   → people are added to the pipeline under the request's name and research is queued for those who need
               it. People already researched keep their result; research already under way is not started twice.
4. status   → the request shows, live, how many were already researched, already under way, queued by it, and
               ready; each number opens the list with each person's result.

Matching uses IDs only, best first: Salesforce account ID, Alma ID, RE lookup ID, LinkedIn URL. A name on its own
is never matched automatically (many alumni share a name); the uploader chooses. The SPOC (account owner) is kept
and shown, never used to match.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..db import J, all_, audit, one, tx
from . import excel, research
from .research import Conflict

FIELDS = ["full_name", "salesforce_account_id", "alma_id", "re_lookup_id", "linkedin_url", "grad_year", "department",
          "current_company", "account_owner"]
ID_FIELDS = ["salesforce_account_id", "alma_id", "re_lookup_id", "linkedin_url"]
ID_LABEL = {"salesforce_account_id": "Salesforce account ID", "alma_id": "Alma ID", "re_lookup_id": "RE ID",
            "linkedin_url": "LinkedIn"}
HINTS = {
    "full_name": ["full name", "name", "alum"],
    "salesforce_account_id": ["salesforce", "sf account", "sfdc", "account id"],
    "alma_id": ["alma"],
    "re_lookup_id": ["reid", "re id", "re lookup", "lookup id", "constituent"],
    "linkedin_url": ["linkedin"],
    "grad_year": ["batch", "grad year", "graduation", "class of", "year"],
    "department": ["department", "dept", "branch"],
    "current_company": ["company", "organisation", "organization", "employer"],
    "account_owner": ["spoc", "account owner", "owner", "relationship manager"],
}
UNDER_WAY = ("collecting", "blocked", "extracting", "awaiting_confirmation", "returned")
READY = ("calculated", "awaiting_approval", "approved")
STALE_AFTER = timedelta(days=183)
LOCAL = ZoneInfo("Asia/Kolkata")    # dates in notes are read by people in India   # results older than ~6 months are re-researched by default


def _norm(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _clean(v):
    if v is None or (isinstance(v, float) and v != v):
        return None
    s = str(v).strip()
    if s.endswith(".0") and s[:-2].isdigit():   # Excel turns numeric IDs into floats
        s = s[:-2]
    return s or None


# ------------------------------------------------------------------ upload

def preview(data: bytes, filename: str, sheet: str | None = None, header_row: int = 1) -> dict:
    p = excel.preview(data, filename, sheet, header_row)
    guess: dict[str, str] = {}
    taken: set[str] = set()
    # IDs first, so "Salesforce Account ID" is not read as a name or a year
    for field in ["salesforce_account_id", "alma_id", "re_lookup_id", "linkedin_url", "account_owner", "grad_year",
                  "department", "current_company", "full_name"]:
        for c in p["columns"]:
            lc = c.lower()
            if c not in taken and any(w == lc or w in lc for w in HINTS[field]):
                guess[field] = c
                taken.add(c)
                break
    return {"sheets": p["sheets"], "columns": p["columns"], "rows": p["rows"], "suggested_map": guess}


def _rows(data: bytes, filename: str, column_map: dict, sheet: str | None, header_row: int) -> list[dict]:
    df = excel.read_table(data, filename, sheet, header_row)
    missing = [c for c in column_map.values() if c and c not in df.columns]
    if missing:
        raise ValueError(f"Columns not in the file: {', '.join(missing)}")
    out = []
    for i, r in enumerate(df.to_dict("records"), start=1):
        vals = {f: _clean(r.get(column_map[f])) if column_map.get(f) else None for f in FIELDS}
        try:
            vals["grad_year"] = int(float(vals["grad_year"])) if vals["grad_year"] else None
        except ValueError:
            vals["grad_year"] = None
        out.append({"row_no": i, **vals})
    return out


def _latest(conn, person_id: int) -> dict | None:
    return one(conn, """select id, status, classification, headline_value, calculated_at, started_at, started_by
                        from core.research_run where person_id=%s order by version desc limit 1""", (person_id,))


def _when(d) -> str:
    return d.astimezone(LOCAL).strftime("%-d %b %Y") if d else "an unknown date"


def classify_person(conn, person_id: int) -> tuple[str, str, int | None, bool]:
    """(group, note, latest run id, re-research by default) for someone already in the hub."""
    run = _latest(conn, person_id)
    if run is None:
        srcs = [r["label"] for r in all_(conn, """select s.label from core.pipeline_membership m join core.source s
                                                  on s.id=m.source_id where m.person_id=%s and m.active""", (person_id,))]
        where = f"already in the hub (from {', '.join(srcs)})" if srcs else "already known to the hub"
        return ("not_researched", f"This person is {where} but has not been researched. No duplicate is created; "
                "research will be queued.", None, False)
    if run["status"] in UNDER_WAY:
        return ("in_progress", f"Research is already under way (started {_when(run['started_at'])} by "
                f"{run['started_by'].split('@')[0]}). It will not be started twice; you will see its result here.",
                run["id"], False)
    done = run["calculated_at"] or run["started_at"]
    if done and datetime.now(timezone.utc) - done > STALE_AFTER:
        return ("researched_stale", f"Researched on {_when(done)}, more than 6 months ago. It will be researched again "
                "as a new version (untick to keep the old result).", run["id"], True)
    return ("researched_recent", f"Researched on {_when(done)}. The existing result is used, not redone "
            "(tick to research again).", run["id"], False)


def _classify(conn, rows: list[dict]) -> list[dict]:
    by_id = {f: {} for f in ID_FIELDS}
    for p in all_(conn, f"select id, {', '.join(ID_FIELDS)} from core.person"):
        for f in ID_FIELDS:
            if p[f]:
                by_id[f][p[f]] = p["id"]
    names: dict[str, list[dict]] = {}
    for p in all_(conn, "select id, full_name, grad_year from core.person"):
        names.setdefault(_norm(p["full_name"]), []).append(p)

    seen_people: dict[int, int] = {}
    seen_ids: dict[tuple, int] = {}
    out = []
    for r in rows:
        row = {"row_no": r["row_no"], "input": {k: v for k, v in r.items() if k != "row_no" and v is not None},
               "match_how": None, "candidates": [], "person_id": None, "existing_run_id": None, "rerun": False}
        given_ids = [(f, r[f]) for f in ID_FIELDS if r.get(f)]
        if not r.get("full_name") and not given_ids:
            out.append({**row, "grp": "invalid", "note": "No name and no ID on this line; it is left out."})
            continue
        dup_of = next((seen_ids[(f, v)] for f, v in given_ids if (f, v) in seen_ids), None)
        for f, v in given_ids:
            seen_ids.setdefault((f, v), r["row_no"])
        hit = next(((f, by_id[f][v]) for f, v in given_ids if v in by_id[f]), None)
        if hit:
            how, pid = hit
            if pid in seen_people or dup_of:
                out.append({**row, "person_id": pid, "match_how": how, "grp": "duplicate",
                            "note": f"Same person as line {seen_people.get(pid, dup_of)}; counted once."})
                continue
            seen_people[pid] = r["row_no"]
            grp, note, run_id, rerun = classify_person(conn, pid)
            out.append({**row, "person_id": pid, "match_how": how, "grp": grp, "existing_run_id": run_id,
                        "rerun": rerun, "note": f"Matched on {ID_LABEL[how]}. {note}"})
            continue
        if dup_of:
            out.append({**row, "grp": "duplicate", "note": f"Same ID as line {dup_of}; counted once."})
            continue
        cands = names.get(_norm(r.get("full_name")), [])
        if cands:
            same_batch = [c for c in cands if r.get("grad_year") and c["grad_year"] == r["grad_year"]]
            lead = (f"The {', '.join(ID_LABEL[f] for f, _ in given_ids)} given is not on record yet, and "
                    if given_ids else "No ID was given, and ")
            note = (lead + f"{len(cands)} {'person has' if len(cands) == 1 else 'people have'} this name in the hub. "
                    "Choose who this is, or mark them as a new person.")
            out.append({**row, "grp": "pick", "candidates": [c["id"] for c in cands],
                        "person_id": same_batch[0]["id"] if len(same_batch) == 1 else None, "note": note})
            continue
        note = ("Not in the hub yet. They will be added, and research will be queued."
                if given_ids else
                "No ID was given and nobody with this name is in the hub. They will be added as a new person and "
                "research will be queued; add their Salesforce account ID if you have it, to avoid a duplicate later.")
        out.append({**row, "grp": "new", "note": note})
    return out


def create(data: bytes, filename: str, label: str, column_map: dict, sheet: str | None, header_row: int,
           actor: str) -> int:
    if not column_map.get("full_name") and not any(column_map.get(f) for f in ID_FIELDS):
        raise ValueError("Say which column holds the name or an ID")
    rows = _rows(data, filename, column_map, sheet, header_row)
    if not rows:
        raise ValueError("The file has no rows")
    with tx() as conn:
        rid = conn.execute(
            """insert into core.research_request (label, file_name, file_sha256, column_map, created_by)
               values (%s,%s,%s,%s,%s) returning id""",
            (label, filename, hashlib.sha256(data).hexdigest(), J(column_map), actor)).fetchone()["id"]
        for r in _classify(conn, rows):
            conn.execute(
                """insert into core.request_row (request_id, row_no, input, match_how, candidates, person_id, grp, note,
                       existing_run_id, rerun) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (rid, r["row_no"], J(r["input"]), r["match_how"], r["candidates"], r["person_id"], r["grp"], r["note"],
                 r["existing_run_id"], r["rerun"]))
        audit(conn, actor, "request.uploaded", "research_request", rid, rows=len(rows), file=filename)
    return rid


# ------------------------------------------------------------------ review

def update_row(request_id: int, row_id: int, *, actor: str, person_id: int | None = None, as_new: bool = False,
               rerun: bool | None = None, skip: bool | None = None) -> None:
    with tx() as conn:
        req = one(conn, "select status from core.research_request where id=%s", (request_id,))
        if not req:
            raise ValueError("No such request")
        if req["status"] != "draft":
            raise Conflict("This request has been submitted; it can no longer be changed")
        row = one(conn, "select * from core.request_row where id=%s and request_id=%s", (row_id, request_id))
        if not row:
            raise ValueError("No such row")
        sets: dict = {}
        if as_new:
            sets.update(person_id=None, grp="new", existing_run_id=None, rerun=False,
                        note="Marked as a new person. They will be added, and research will be queued.")
        elif person_id is not None:
            if row["grp"] not in ("pick",) and not row["candidates"]:
                raise Conflict("Only lines matched by name can be pointed at another person")
            if person_id not in row["candidates"]:
                raise ValueError("Choose one of the people listed for this line")
            other = one(conn, """select row_no from core.request_row where request_id=%s and person_id=%s and id<>%s
                                 and grp not in ('duplicate','invalid') and not skip""", (request_id, person_id, row_id))
            if other:
                raise Conflict(f"Line {other['row_no']} is already this person")
            grp, note, run_id, default_rerun = classify_person(conn, person_id)
            sets.update(person_id=person_id, grp=grp, existing_run_id=run_id, rerun=default_rerun,
                        note=f"Chosen by {actor.split('@')[0]}. {note}")
        if rerun is not None:
            sets["rerun"] = rerun
        if skip is not None:
            sets["skip"] = skip
        if sets:
            conn.execute(f"update core.request_row set {', '.join(f'{k}=%s' for k in sets)} where id=%s",
                         (*sets.values(), row_id))


# ------------------------------------------------------------------ submit

def submit(request_id: int, actor: str) -> dict:
    to_start: list[tuple[int, int]] = []      # (row id, person id)
    with tx() as conn:
        req = one(conn, "select * from core.research_request where id=%s for update", (request_id,))
        if not req:
            raise ValueError("No such request")
        if req["status"] != "draft":
            raise Conflict("Already submitted")
        rows = all_(conn, "select * from core.request_row where request_id=%s order by row_no", (request_id,))
        open_picks = [r["row_no"] for r in rows if r["grp"] == "pick" and not r["skip"]]
        if open_picks:
            raise Conflict(f"Choose who is meant on line(s) {', '.join(map(str, open_picks[:10]))}, mark them as new, "
                           "or leave them out")
        sid = f"request:{request_id}"
        conn.execute("insert into core.source (id, label, description, kind) values (%s,%s,%s,'excel')",
                     (sid, req["label"], f"Research request from {actor} ({req['file_name']})"))
        fv = conn.execute(
            """insert into raw.feed_version (source_id, as_of, generated_at, generator, row_count, sha256, manifest,
                   uploaded_by) values (%s, current_date, now(), %s, %s, %s, %s, %s) returning id""",
            (sid, f"request:{req['file_name']}", len(rows), req["file_sha256"], J({"request_id": request_id}),
             actor)).fetchone()["id"]
        for r in rows:
            if r["skip"] or r["grp"] in ("invalid", "duplicate"):
                conn.execute("update core.request_row set outcome='skipped' where id=%s", (r["id"],))
                continue
            inp = r["input"]
            pid = r["person_id"]
            if pid is None:
                pid = _insert_person(conn, inp)
            else:
                # fill gaps only; the owner (SPOC) follows the latest list
                conn.execute(f"""update core.person set {', '.join(f'{f} = coalesce({f}, %s)' for f in ID_FIELDS)},
                                     account_owner = coalesce(%s, account_owner), updated_at = now() where id=%s""",
                             (*[inp.get(f) for f in ID_FIELDS], inp.get("account_owner"), pid))
            conn.execute(
                """insert into core.pipeline_membership (person_id, source_id, source_key, feed_version_id, source_reason,
                       attributes) values (%s,%s,%s,%s,%s,%s)""",
                (pid, sid, f"row{r['row_no']}", fv, f"Requested in {req['label']} by {actor.split('@')[0]}",
                 J({"request_id": request_id, "row_no": r["row_no"]})))
            conn.execute("update core.request_row set person_id=%s where id=%s", (pid, r["id"]))
            if r["grp"] in ("new", "not_researched") or r["rerun"]:
                to_start.append((r["id"], pid))
            elif r["grp"] == "in_progress":
                conn.execute("update core.request_row set outcome='linked_in_progress', run_id=existing_run_id where id=%s",
                             (r["id"],))
            else:
                conn.execute("update core.request_row set outcome='existing_result', run_id=existing_run_id where id=%s",
                             (r["id"],))
        conn.execute("update core.research_request set status='submitted', submitted_at=now(), source_id=%s where id=%s",
                     (sid, request_id))
        audit(conn, actor, "request.submitted", "research_request", request_id, to_research=len(to_start))

    for row_id, pid in to_start:
        try:
            run_id = research.start_run(pid, actor)
            outcome, note = "queued", None
        except Conflict as e:  # started elsewhere in the meantime
            with tx() as conn:
                busy = one(conn, "select id from core.research_run where person_id=%s order by version desc limit 1", (pid,))
            run_id, outcome, note = (busy["id"] if busy else None), "linked_in_progress", str(e)
        except Exception as e:  # noqa: BLE001 — one failure must not stop the rest of the list
            run_id, outcome, note = None, "failed", str(e)[:300]
        with tx() as conn:
            conn.execute("update core.request_row set outcome=%s, run_id=%s, outcome_note=%s where id=%s",
                         (outcome, run_id, note, row_id))
    return status(request_id)["summary"]


def _insert_person(conn, inp: dict) -> int:
    cols = ["full_name", *ID_FIELDS, "grad_year", "department", "current_company", "account_owner"]
    vals = [inp.get("full_name") or f"(no name; {next(inp[f] for f in ID_FIELDS if inp.get(f))})", *[inp.get(c) for c in cols[1:]]]
    row = conn.execute(f"""insert into core.person ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))})
                           on conflict do nothing returning id""", vals).fetchone()
    if row:
        return row["id"]
    # an ID collided with someone added since the upload: use them
    for f in ID_FIELDS:
        if inp.get(f):
            hit = one(conn, f"select id from core.person where {f}=%s", (inp[f],))
            if hit:
                return hit["id"]
    raise Conflict("Could not add this person")


# ------------------------------------------------------------------ status

BUCKETS = {
    # draft: what will happen
    "new": "New to the hub, will be queued",
    "not_researched": "In the hub, never researched, will be queued",
    "in_progress": "Research already under way",
    "researched_recent": "Already researched (recent)",
    "researched_stale": "Researched over 6 months ago",
    "pick": "Need you to choose who is meant",
    "duplicate": "Listed twice",
    "invalid": "No name or ID",
    # submitted: where things stand now
    "already_researched": "Already researched",
    "under_way_elsewhere": "Already under way",
    "queued": "Queued by this request, being researched",
    "ready": "Researched for this request, result ready",
    "skipped": "Left out",
    "failed": "Could not start",
}


def _bucket(r: dict, submitted: bool) -> str:
    if not submitted:
        return "skipped" if r["skip"] else r["grp"]
    o = r["outcome"]
    if o == "skipped":
        return "skipped"
    if o == "existing_result":
        return "already_researched"
    if o == "linked_in_progress":
        return "under_way_elsewhere"
    if o == "queued":
        return "ready" if r["run_status"] in READY else "queued"
    return "failed"


def status(request_id: int) -> dict:
    with tx() as conn:
        req = one(conn, "select * from core.research_request where id=%s", (request_id,))
        if not req:
            raise ValueError("No such request")
        rows = all_(conn, """
            select q.*, p.full_name as person_name, p.grad_year as person_grad_year, p.current_company as person_company,
                   p.account_owner as person_owner,
                   lr.id as latest_run_id, lr.status as run_status, lr.result->>'incomplete' as incomplete, lr.classification, lr.headline_value, lr.confidence,
                   coalesce(lr.calculated_at, lr.started_at) as run_at, lr.process_id, lr.process_version
            from core.request_row q
            left join core.person p on p.id = q.person_id
            left join lateral (select * from core.research_run r where r.person_id = q.person_id
                               order by version desc limit 1) lr on true
            where q.request_id=%s order by q.row_no""", (request_id,))
        cand_ids = sorted({c for r in rows for c in r["candidates"]})
        cands = {c["id"]: c for c in all_(conn, """
            select p.id, p.full_name, p.grad_year, p.department, p.current_company, p.city, p.salesforce_account_id,
                   p.alma_id, p.re_lookup_id, p.account_owner,
                   (select r.classification from core.research_run r where r.person_id=p.id order by version desc limit 1)
                       as classification
            from core.person p where p.id = any(%s)""", (cand_ids,))}
    submitted = req["status"] == "submitted"
    summary: dict[str, int] = {}
    for r in rows:
        r["bucket"] = _bucket(r, submitted)
        r["candidate_people"] = [cands[c] for c in r["candidates"] if c in cands]
        summary[r["bucket"]] = summary.get(r["bucket"], 0) + 1
    return {"request": req, "rows": rows, "summary": summary, "labels": BUCKETS}


def list_requests(created_by: str | None = None) -> list[dict]:
    with tx() as conn:
        reqs = all_(conn, f"""select id, label, file_name, status, created_by, created_at, submitted_at,
                                     (select count(*) from core.request_row q where q.request_id=r.id) as rows
                              from core.research_request r where status <> 'cancelled'
                              {'and created_by=%s' if created_by else ''} order by created_at desc limit 200""",
                    (created_by,) if created_by else None)
    out = []
    for r in reqs:
        out.append({**r, "summary": status(r["id"])["summary"]})
    return out


def cancel(request_id: int, actor: str) -> None:
    with tx() as conn:
        n = conn.execute("update core.research_request set status='cancelled' where id=%s and status='draft'",
                         (request_id,)).rowcount
        if not n:
            raise Conflict("Only a request that has not been submitted can be cancelled")
        audit(conn, actor, "request.cancelled", "research_request", request_id)
