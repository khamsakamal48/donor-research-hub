"""Tell the database team what research found wrong or missing in the donor database (Salesforce).

The research process works out the list from the researcher's decisions (ResearchProcess.record_updates). A researcher
reads it and presses send; collector-web hands it to one fixed n8n workflow, which emails the database team and so opens
a ticket. Nothing here writes to Salesforce, and nothing is sent without a person pressing the button."""
from __future__ import annotations

import hashlib
import json

import httpx

from .. import process as procs
from ..config import settings
from ..db import J, all_, audit, one, tx
from .research import Conflict

NOT_YET = ("collecting", "extracting", "blocked")


def _key(item: dict) -> str:
    return hashlib.sha256(json.dumps([item["kind"], item["subject"], item["changes"]], sort_keys=True).encode()).hexdigest()[:16]


def _items(conn, run: dict) -> list[dict]:
    p = procs.installed_or_none(run["process_id"], run["process_version"])
    if not p or not p.record_updates or not p.source(p.record_source):      # older research had no Salesforce record
        return []
    facts = all_(conn, """select f.*, e.source, e.url from facts.fact f left join raw.evidence e on e.id=f.evidence_id
                          where f.run_id=%s order by f.id""", (run["id"],))
    for f in facts:
        src = p.source(f["source"]) if f["source"] else None
        f["source_label"] = src.label if src else (f["source"] or "Researcher")
    rec = one(conn, """select payload from raw.evidence where run_id=%s and source=%s and payload is not null
                       order by id desc limit 1""", (run["id"], p.record_source))
    items = p.record_updates(facts, rec["payload"] if rec else None)
    sent = {}
    for u in all_(conn, """select items, sent_by, finished_at from core.database_update
                           where person_id=%s and status='sent' order by id""", (run["person_id"],)):
        for i in u["items"]:
            sent[i["key"]] = {"at": u["finished_at"], "by": u["sent_by"]}
    for i in items:
        i["key"] = _key(i)
        i["sent"] = sent.get(i["key"])
    return items


def _state(conn, run_id: int, *, lock: bool = False) -> tuple[dict, str | None, list[dict]]:
    run = one(conn, "select * from core.research_run where id=%s" + (" for update" if lock else ""), (run_id,))
    if not run:
        raise Conflict("No such research run")
    left = one(conn, "select count(*) n from facts.fact where run_id=%s and status='proposed'", (run_id,))["n"]
    wait = None
    if run["status"] in NOT_YET:
        wait = "The research is still running"
    elif left:
        wait = f"Check the last {f'{left} facts' if left > 1 else 'fact'} first, so the database team gets one complete request"
    return run, wait, _items(conn, run)


def preview(run_id: int) -> dict:
    with tx() as conn:
        _, wait, items = _state(conn, run_id)
        history = all_(conn, """select id, status, error, sent_by, created_at, finished_at, jsonb_array_length(items) as n
                                from core.database_update where run_id=%s order by id desc""", (run_id,))
    return {"items": items, "wait": wait, "to": settings.database_team, "history": history}


def send(run_id: int, keys: list[str], note: str | None, actor: str) -> dict:
    with tx() as conn:
        run, wait, items = _state(conn, run_id, lock=True)
        if wait:
            raise Conflict(wait)
        chosen = [i for i in items if i["key"] in set(keys)]
        if not chosen or len(chosen) != len(set(keys)):
            raise Conflict("The list has changed since you opened it. Close it and open it again")
        if one(conn, """select 1 from core.database_update where run_id=%s and status='sending'
                        and created_at > now() - interval '3 minutes'""", (run_id,)):
            raise Conflict("This is already being sent")
        person = one(conn, "select * from core.person where id=%s", (run["person_id"],))
        clean = [{k: i[k] for k in ("key", "kind", "subject", "changes", "source", "url", "reason")} for i in chosen]
        uid = conn.execute("""insert into core.database_update (run_id, person_id, items, note, status, sent_by)
                              values (%s,%s,%s,%s,'sending',%s) returning id""",
                           (run_id, person["id"], J(clean), note or None, actor)).fetchone()["id"]
    error = _hand_over({"person": {"name": person["full_name"], "salesforce_account_id": person["salesforce_account_id"] or "",
                                   "re_id": person["re_lookup_id"] or "", "batch": str(person["grad_year"] or "")},
                        "requested_by": actor, "note": note or "", "items": clean})
    with tx() as conn:
        conn.execute("update core.database_update set status=%s, error=%s, finished_at=now() where id=%s",
                     ("failed" if error else "sent", error, uid))
        audit(conn, actor, "database_update.failed" if error else "database_update.sent", "research_run", run_id,
              update_id=uid, items=len(clean), error=error)
    if error:
        raise Conflict(error)
    return {"sent": len(clean), "to": settings.database_team}


def _hand_over(body: dict) -> str | None:
    """None when n8n confirmed the email, else what went wrong, in plain words."""
    if not settings.collector_web_url:
        return "Sending is not set up on this server (COLLECTOR_WEB_URL)"
    try:
        r = httpx.post(f"{settings.collector_web_url}/database-update", json=body, timeout=75,
                       headers={"X-Collector-Secret": settings.collector_secret})
    except httpx.TimeoutException:
        return "No answer in time. The email may still have gone: check with the database team before sending again"
    except httpx.HTTPError as e:
        return f"Could not reach the sender ({type(e).__name__}). Nothing was sent; try again"
    if r.status_code == 200:
        return None
    try:
        return str(r.json()["detail"])
    except (ValueError, KeyError, TypeError):
        return f"The sender answered HTTP {r.status_code}. Try again"
