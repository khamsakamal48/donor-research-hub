"""Research runs: start, watch, retry, paste, confirm, calculate, approve, explain."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field

from .. import process as procs
from ..auth import User, current_user, require
from ..db import all_, audit, one, tx
from ..services import assist, brief, database_update, extract, lookups, pdf, readable, research, review, workspaces
from ..services.research import Conflict

router = APIRouter(prefix="/api", tags=["research"])
log = logging.getLogger(__name__)
RESEARCHER = require("researcher", "head_dr")
# Data work an agent (Claude via the MCP server) may also do; see auth.py. Everything else stays human-only.
DATA_WORK = require("researcher", "head_dr", "agent")


def _c(fn, *a, **k):
    try:
        return fn(*a, **k)
    except Conflict as e:
        raise HTTPException(409, str(e)) from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


class StartBody(BaseModel):
    hints: dict = {}
    refresh: list[str] | None = None      # None = collect everything; [] = reuse every source from the last run
    routes: list[str] | None = None


class BulkStart(BaseModel):
    person_ids: list[int]


@router.get("/process")
def active_process(user: User = Depends(current_user)):
    """The research process new research uses: stages (the dashboard's columns), sources, fact keys, routes,
    result classes and summary fields."""
    p = procs.active()
    with tx() as conn:
        rs = procs.current_ruleset(conn, p.id)
    return {**p.definition(), "installed": True, "ruleset_version": rs}


@router.get("/processes")
def processes(user: User = Depends(current_user)):
    """Every process version this hub has seen, and whether it is still installed."""
    return procs.all_definitions()


@router.get("/processes/{process_id}/{version}")
def process_version(process_id: str, version: str, user: User = Depends(current_user)):
    d = procs.definition(process_id, version)
    if not d:
        raise HTTPException(404)
    return d


@router.post("/people/{person_id}/research")
def start(person_id: int, body: StartBody, user: User = Depends(DATA_WORK)):
    return {"run_id": _c(research.start_run, person_id, user.email, hints=body.hints, refresh=body.refresh,
                         routes=body.routes)}


@router.post("/research/bulk")
def start_bulk(body: BulkStart, user: User = Depends(DATA_WORK)):
    out = {"started": [], "skipped": []}
    for pid in body.person_ids[:50]:
        try:
            out["started"].append({"person_id": pid, "run_id": research.start_run(pid, user.email)})
        except Conflict as e:
            out["skipped"].append({"person_id": pid, "reason": str(e)})
    return out


@router.get("/runs/{run_id}")
def get_run(run_id: int, user: User = Depends(current_user)):
    with tx() as conn:
        run = one(conn, "select * from core.research_run where id=%s", (run_id,))
        if not run:
            raise HTTPException(404)
        run["person"] = one(conn, "select * from core.person where id=%s", (run["person_id"],))
        run["jobs"] = all_(conn, "select * from core.source_job where run_id=%s order by id", (run_id,))
        run["evidence"] = all_(conn, """select id, source, url, title, fetched_at, content_type, collector, sha256,
                                               length(body) as body_chars, file is not null as has_file, lookup_id
                                        from raw.evidence where run_id=%s order by id""", (run_id,))
        run["facts"] = all_(conn, "select * from facts.fact where run_id=%s order by id", (run_id,))
        run["threads"] = all_(conn, """select t.*, (select json_agg(json_build_object('author', m.author, 'body', m.body,
                                              'at', m.created_at) order by m.id) from core.thread_message m
                                              where m.thread_id = t.id) as messages
                                       from core.node_thread t where t.run_id=%s order by t.id""", (run_id,))
        run["versions"] = all_(conn, """select id, version, status, classification, headline_value, result_hash,
                                               process_id, process_version, ruleset_version
                                        from core.research_run where person_id=%s order by version""", (run["person_id"],))
        run["feedback"] = one(conn, """select count(*) as n, count(*) filter (where status='open') as open
                                       from core.person_feedback where person_id=%s""", (run["person_id"],))
        run["lookups"] = lookups.trail(conn, run_id)
    run["blocked_labels"] = [workspaces.label(x) for x in run["blocked_on"]]
    proc = procs.installed_or_none(run["process_id"], run["process_version"])
    for f in run["facts"]:
        f["summary"] = _summary(proc, f["key"], f["value"])
    source_of = {e["id"]: e["source"] for e in run["evidence"]}
    found = review.checks(proc, run["facts"], source_of, review.earlier(proc, run)) if proc else {}
    for f in run["facts"]:
        f["checks"] = found.get(f["id"], [])
    run["story"] = _story(proc, run)
    run["blanks"] = lookups.blanks(proc, run)
    if not user.can("researcher", "head_dr"):
        lookups.hide_words(run)
    return run


def _story(proc, run) -> list[dict]:
    """The calculation in plain words, for the text beside the picture."""
    if proc is None or proc.explain is None or not run["result"]:
        return []
    try:
        return proc.explain(run["result"], run["facts"])
    except Exception:  # noqa: BLE001 — the picture and its boxes still work without the text
        log.exception("run %s: the step-by-step text could not be written", run["id"])
        return []


def _summary(proc, key, value) -> str | None:
    if proc is None:
        return None
    try:
        return proc.summarize_fact(key, value)
    except Exception:  # noqa: BLE001 — a summary is a convenience; never fail the page for it
        return None


@router.get("/evidence/{evidence_id}")
def evidence(evidence_id: int, user: User = Depends(current_user)):
    with tx() as conn:
        e = one(conn, """select id, person_id, run_id, source, url, title, fetched_at, sha256, content_type, collector, payload, body
                         from raw.evidence where id=%s""", (evidence_id,))
        if not e:
            raise HTTPException(404)
        e["readable"] = readable.get(conn, e)
    e["can_clean_up"] = e["readable"] is None and readable.possible(e)
    return e


@router.post("/evidence/{evidence_id}/readable")
def clean_up(evidence_id: int, user: User = Depends(RESEARCHER)):
    """Make the readable version of a page now, with this researcher's own Claude."""
    extract.CLAUDE_USER.set(user.email)
    try:
        r = readable.prepare(evidence_id)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(409, f"The page could not be cleaned up: {str(e)[:200]}") from None
    if r is None:
        raise HTTPException(404)
    return r


@router.post("/runs/{run_id}/jobs/{source}/retry")
def retry(run_id: int, source: str, user: User = Depends(DATA_WORK)):
    _c(research.retry, run_id, source, user.email)
    return {"ok": True}


@router.post("/runs/{run_id}/resume")
def resume(run_id: int, user: User = Depends(DATA_WORK)):
    _c(research.resume, run_id, user.email)
    return {"ok": True}


@router.post("/runs/{run_id}/take")
def take(run_id: int, user: User = Depends(RESEARCHER)):
    """Use my logins for this research."""
    _c(workspaces.ensure, user.email)
    _c(research.take, run_id, user.email)
    return {"ok": True}


class Paste(BaseModel):
    fields: dict[str, str]


@router.post("/runs/{run_id}/jobs/{source}/manual")
def paste(run_id: int, source: str, body: Paste, user: User = Depends(DATA_WORK)):
    return {"evidence_id": _c(research.manual_paste, run_id, source, body.fields, user.email)}


class Routes(BaseModel):
    routes: list[str]


@router.post("/runs/{run_id}/routes")
def routes(run_id: int, body: Routes, user: User = Depends(RESEARCHER)):
    _c(research.set_routes, run_id, body.routes, user.email)
    return {"ok": True}


class FactDecision(BaseModel):
    status: str
    value: object | None = None
    reason: str | None = None
    reject_kind: str | None = None    # duplicate | wrong | other_person | not_needed


@router.patch("/facts/{fact_id}")
def decide_fact(fact_id: int, body: FactDecision, user: User = Depends(RESEARCHER)):
    return _c(research.decide_fact, fact_id, status=body.status, actor=user.email, value=body.value, reason=body.reason,
              reject_kind=body.reject_kind)


@router.get("/runs/{run_id}/database-update")
def database_update_preview(run_id: int, user: User = Depends(RESEARCHER)):
    """What the database team should change in Salesforce, from this run's decisions."""
    return _c(database_update.preview, run_id)


class SendUpdate(BaseModel):
    keys: list[str]
    note: str | None = None


@router.post("/runs/{run_id}/database-update")
def database_update_send(run_id: int, body: SendUpdate, user: User = Depends(RESEARCHER)):
    return _c(database_update.send, run_id, body.keys, body.note, user.email)


class NewFact(BaseModel):
    key: str
    value: object
    quote: str | None = None
    evidence_id: int | None = None
    note: str | None = None           # why the value is right (agents: where it came from)


@router.post("/runs/{run_id}/facts")
def add_fact(run_id: int, body: NewFact, user: User = Depends(DATA_WORK)):
    return {"fact_id": _c(research.add_fact, run_id, body.key, body.value, user.email, body.quote, body.evidence_id,
                          note=body.note, proposed=user.is_agent)}


class Ask(BaseModel):
    instruction: str | None = Field(None, max_length=1000)      # the researcher's own words: where to look, or what would do instead


@router.post("/runs/{run_id}/facts/{fact_id}/lookup")
def ask_lookup(run_id: int, fact_id: int, body: Ask | None = None, user: User = Depends(RESEARCHER)):
    """Ask Claude to find the missing detail of one fact (the pay of a job), with this person's own Claude."""
    _c(workspaces.ensure, user.email)
    return {"lookup_id": _c(lookups.ask, run_id, fact_id, user.email, body and body.instruction)}


@router.get("/facts/{fact_id}/effect")
def fact_effect(fact_id: int, user: User = Depends(RESEARCHER)):
    """What keeping a suggested fact would do to the result. Saves nothing."""
    return _c(lookups.effect, fact_id)


class Calc(BaseModel):
    ruleset_version: str | None = None


@router.post("/runs/{run_id}/calculate")
def calculate(run_id: int, body: Calc, user: User = Depends(DATA_WORK)):
    return _c(research.calculate, run_id, user.email, body.ruleset_version)


@router.post("/runs/{run_id}/submit")
def submit(run_id: int, user: User = Depends(RESEARCHER)):
    _c(research.submit, run_id, user.email)
    return {"ok": True}


class Decision(BaseModel):
    approve: bool
    note: str | None = None
    classification: str | None = None     # record a different result class than the calculation's (note required)


@router.post("/runs/{run_id}/decision")
def decision(run_id: int, body: Decision, user: User = Depends(require("head_dr"))):
    _c(research.decide, run_id, user.email, body.approve, body.note, body.classification)
    return {"ok": True}


@router.get("/runs/{run_id}/diff/{other_id}")
def diff(run_id: int, other_id: int, user: User = Depends(current_user)):
    """What changed between two versions: facts added / removed / changed, and every node whose value moved."""
    with tx() as conn:
        a = one(conn, "select id, person_id, result from core.research_run where id=%s", (other_id,))
        b = one(conn, "select id, person_id, result from core.research_run where id=%s", (run_id,))
        if not a or not b or a["person_id"] != b["person_id"]:
            raise HTTPException(404)
        fa = all_(conn, "select key, value from facts.fact where run_id=%s and status in ('confirmed','corrected')", (a["id"],))
        fb = all_(conn, "select key, value from facts.fact where run_id=%s and status in ('confirmed','corrected')", (b["id"],))
    import json
    sa = {json.dumps([f["key"], f["value"]], sort_keys=True) for f in fa}
    sb = {json.dumps([f["key"], f["value"]], sort_keys=True) for f in fb}
    na = {n["id"]: n for n in (a["result"] or {}).get("nodes", [])}
    nb = {n["id"]: n for n in (b["result"] or {}).get("nodes", [])}
    nodes = [{"id": i, "label": (nb.get(i) or na.get(i))["label"], "before": (na.get(i) or {}).get("display"),
              "after": (nb.get(i) or {}).get("display")}
             for i in sorted(set(na) | set(nb)) if (na.get(i) or {}).get("value") != (nb.get(i) or {}).get("value")
             or (na.get(i) or {}).get("display") != (nb.get(i) or {}).get("display")]
    return {"facts_added": [json.loads(x) for x in sorted(sb - sa)],
            "facts_removed": [json.loads(x) for x in sorted(sa - sb)],
            "nodes_changed": nodes,
            "before": {k: (a["result"] or {}).get(k) for k in DIFF_KEYS},
            "after": {k: (b["result"] or {}).get(k) for k in DIFF_KEYS}}


DIFF_KEYS = ("headline_value", "classification", "confidence", "ruleset", "process")


@router.get("/runs/{run_id}/brief", response_class=PlainTextResponse)
def get_brief(run_id: int, user: User = Depends(current_user)):
    name, text = _c(brief.render, run_id)
    return PlainTextResponse(text, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/runs/{run_id}/brief.pdf", response_class=Response)
def get_brief_pdf(run_id: int, user: User = Depends(current_user)):
    """The same brief without the activity log, laid out for reading and printing."""
    name, text = _c(brief.render, run_id, with_log=False)
    as_pdf = f"{name.removesuffix('.md')}.pdf"
    return Response(pdf.from_markdown(text.replace(name, as_pdf), as_pdf.removesuffix(".pdf")), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{as_pdf}"'})


# ------------------------------------------------------------------ conversation on nodes

class NewThread(BaseModel):
    node_id: str
    kind: str = "ask"
    body: str


class Msg(BaseModel):
    body: str


@router.post("/runs/{run_id}/threads")
def new_thread(run_id: int, body: NewThread, user: User = Depends(RESEARCHER)):
    if body.kind not in ("ask", "challenge", "rule_wrong"):
        raise HTTPException(422, "kind must be ask, challenge or rule_wrong")
    with tx() as conn:
        tid = conn.execute("insert into core.node_thread (run_id, node_id, kind, created_by) values (%s,%s,%s,%s) "
                           "returning id", (run_id, body.node_id, body.kind, user.email)).fetchone()["id"]
        conn.execute("insert into core.thread_message (thread_id, author, body) values (%s,%s,%s)",
                     (tid, user.email, body.body))
        audit(conn, user.email, f"thread.{body.kind}", "research_run", run_id, node_id=body.node_id)
    try:
        answer = assist.reply(tid, user.email)
    except Exception as e:  # noqa: BLE001 — the question is saved even if Claude is unavailable
        answer = None
        with tx() as conn:
            conn.execute("insert into core.thread_message (thread_id, author, body) values (%s,'system',%s)",
                         (tid, f"Claude could not answer: {str(e)[:300]}"))
    return {"thread_id": tid, "answer": answer}


@router.post("/threads/{thread_id}/messages")
def add_message(thread_id: int, body: Msg, user: User = Depends(RESEARCHER)):
    with tx() as conn:
        conn.execute("insert into core.thread_message (thread_id, author, body) values (%s,%s,%s)",
                     (thread_id, user.email, body.body))
        conn.execute("update core.node_thread set status='open' where id=%s", (thread_id,))
    try:
        return {"answer": assist.reply(thread_id, user.email)}
    except Exception as e:  # noqa: BLE001
        return {"answer": None, "error": str(e)[:300]}


@router.post("/threads/{thread_id}/resolve")
def resolve(thread_id: int, user: User = Depends(RESEARCHER)):
    with tx() as conn:
        conn.execute("update core.node_thread set status='resolved' where id=%s", (thread_id,))
    return {"ok": True}
