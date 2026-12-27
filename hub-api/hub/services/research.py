"""Research run lifecycle.

collecting ⇄ blocked → extracting → awaiting_confirmation → calculated → awaiting_approval → approved | returned

Sources are checked in stages: 0 checks that every login works, 1 establishes who the person is, 2 fans out to the
rest. `advance` is the only place that moves a run on. It pauses the run ("blocked") while any source could not be
accessed, so evidence is read once, when all of it is there. "Not found" is an answer and does not pause a run.

A new run for someone already researched reuses the previous run's evidence and confirmed facts for
every source the researcher did not ask to refresh, so the same inputs give the same number."""
from __future__ import annotations

import hashlib
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from research_process import CalcInput, ResearchProcess

from .. import process as procs
from . import workspaces as ws
from ..config import settings
from ..db import J, all_, audit, one, tx

OK = {"done", "empty", "manual", "not_applicable", "switched_off"}
NO_ACCESS = {"needs_login", "needs_human", "failed"}
TERMINAL = OK | NO_ACCESS
OPEN = {"queued", "running"}
AUTO_RETRIES = 2              # a temporary failure is tried again this many times before the run pauses
MAX_STEPS = 60
LEASE = "5 minutes"           # a running job not heard from for this long is taken to have died


log = logging.getLogger("hub.research")
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="extract")


def _bg(fn, *args) -> None:
    """Run slow work (Claude extraction) off the request thread. Tests replace this with a direct call."""
    def run():
        try:
            fn(*args)
        except Exception:  # noqa: BLE001
            log.exception("background task %s failed", getattr(fn, "__name__", fn))
    _pool.submit(run)


BG = _bg


class Conflict(Exception):
    pass


def _proc(run: dict) -> ResearchProcess:
    """The process a run was made under (raises Conflict if that version has been uninstalled)."""
    try:
        return procs.for_run(run)
    except procs.NotInstalled as e:
        raise Conflict(str(e)) from None


def _run(conn, run_id: int, lock: bool = False) -> dict:
    r = one(conn, "select * from core.research_run where id=%s" + (" for update" if lock else ""), (run_id,))
    if not r:
        raise Conflict("No such research run")
    return r


def _sha(*parts) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update((p if isinstance(p, bytes) else str(p).encode()) + b"\x00")
    return h.hexdigest()


# ------------------------------------------------------------------ rulesets

def seed_review(conn, p: ResearchProcess, rs) -> None:
    """A process's open questions start in the Methodology review queue, once each, so they get a ruling."""
    for rid, rule in rs.rules.items():
        if rule.tag in p.rule_tags.open_question and not one(
                conn, "select 1 from core.review_item where process_id=%s and kind='sop_gap' and rule_id=%s",
                (p.id, rid)):
            conn.execute("""insert into core.review_item (process_id, kind, rule_id, title, body, created_by)
                            values (%s, 'sop_gap', %s, %s, %s, 'system')""",
                         (p.id, rid, f"Needs a ruling: {rid}", f"{rule.text}\n\nSource: {rule.ref}"))
    proposed = sorted(rid for rid, r in rs.rules.items() if r.tag in p.rule_tags.proposed)
    title = f"Confirm the proposed rules in v{rs.version} ({len(proposed)})"
    if proposed and not one(conn, "select 1 from core.review_item where process_id=%s and kind='sop_gap' "
                                  "and rule_id is null and title=%s", (p.id, title)):
        conn.execute("""insert into core.review_item (process_id, kind, title, body, created_by)
                        values (%s, 'sop_gap', %s, %s, 'system')""",
                     (p.id, title,
                      "These values are not in the approved methodology; they fill its gaps so the calculation can "
                      "run. Each result that used one shows it. Confirm them, or change them by drafting a new "
                      "version:\n" + "\n".join(f"- {r}: {rs.rules[r].text}" for r in proposed)))


def ruleset_text(process_id: str, version: str) -> str:
    try:
        return procs.ruleset_text(process_id, version)
    except procs.NotInstalled as e:
        raise Conflict(str(e)) from None


# ------------------------------------------------------------------ dispatch to collectors

def dispatch(job_id: int) -> None:
    """Send a queued fixed look-up to collector-web, through n8n when that is configured."""
    with tx() as conn:
        j = one(conn, """select j.*, r.person_id, r.inputs, r.process_id, r.process_version from core.source_job j
                         join core.research_run r on r.id = j.run_id where j.id=%s""", (job_id,))
        p = one(conn, "select * from core.person where id=%s", (j["person_id"],))
    proc = procs.installed_or_none(j["process_id"], j["process_version"])
    src = (proc.source(j["source"]) if proc else None) or procs.source_index().get(j["source"])
    if src is None or src.collector == "onprem" or ws.is_agent(src):
        return                       # the campus connector and the agent container ask for their work
    url = settings.n8n_job_webhook or (settings.collector_web_url and f"{settings.collector_web_url}/collect")
    if not url:
        set_state(job_id, "failed", actor="hub", error="No web collector is configured (N8N_JOB_WEBHOOK or COLLECTOR_WEB_URL)")
        return
    body = {
        "job_id": job_id, "run_id": j["run_id"], "source": src.id, "collector": src.collector,
        "browser_account": src.browser_account, "attempt": j["attempts"],
        "person": {k: p[k] for k in ("id", "full_name", "salesforce_account_id", "re_lookup_id", "linkedin_url",
                                     "grad_year", "department",
                                     "current_title", "current_company", "city", "country")},
        "hints": j["inputs"] or {},
        "callback": {"base": f"{settings.public_url.rstrip('/')}/api/collect/jobs/{job_id}"},
    }
    try:
        r = httpx.post(url, json=body, timeout=20, headers={"X-Hub-Secret": settings.n8n_webhook_secret}
                       if settings.n8n_job_webhook else {"X-Collector-Secret": settings.collector_secret})
        r.raise_for_status()
        exec_id = (r.json() or {}).get("executionId") if r.headers.get("content-type", "").startswith("application/json") else None
        with tx() as conn:
            conn.execute("update core.source_job set n8n_execution_id=%s, updated_at=now() where id=%s",
                         (exec_id, job_id))
    except Exception as e:  # noqa: BLE001
        set_state(job_id, "failed", actor="hub", error=f"Could not reach the web collector: {e}", retryable=True)


# ------------------------------------------------------------------ runs

def start_run(person_id: int, actor: str, *, hints: dict | None = None, refresh: list[str] | None = None,
              routes: list[str] | None = None) -> int:
    """Create a research run. `refresh` = sources to collect again (None = everything new; [] = reuse all)."""
    with tx() as conn:
        if not one(conn, "select 1 from core.person where id=%s", (person_id,)):
            raise Conflict("No such person")
        busy = one(conn, "select id from core.research_run where person_id=%s and status in ('collecting','blocked','extracting')",
                   (person_id,))
        if busy:
            raise Conflict(f"Research run {busy['id']} for this person is still collecting")
        parent = one(conn, "select * from core.research_run where person_id=%s order by version desc limit 1",
                     (person_id,))
        version = (parent["version"] + 1) if parent else 1
        if parent:
            from . import lookups
            _run(conn, parent["id"], lock=True)
            lookups.close(conn, parent["id"], version)
        p = procs.active()
        rs_version = procs.current_ruleset(conn, p.id)
        if rs_version is None:
            raise Conflict(f"No ruleset is loaded for {p.ref}")
        if routes is not None and not set(routes) <= p.route_ids():
            raise Conflict(f"Unknown route(s): {sorted(set(routes) - p.route_ids())}")
        routes = routes if routes is not None else [r for r in (parent["routes"] if parent else []) if r in p.route_ids()]
        run_id = conn.execute(
            """insert into core.research_run (person_id, version, parent_run_id, status, process_id, process_version,
                   ruleset_version, routes, inputs, started_by, runner)
               values (%s,%s,%s,'collecting',%s,%s,%s,%s,%s,%s,%s) returning id""",
            (person_id, version, parent["id"] if parent else None, p.id, p.version, rs_version, routes,
             J(hints or (parent["inputs"] if parent else {})), actor,
             actor if ws.can_run(conn, actor) else None)).fetchone()["id"]
        off = {r["source"]: r for r in all_(conn, "select * from core.source_switch")}
        req = set(p.required_sources(routes))
        parent_jobs = {j["source"]: j for j in all_(conn, "select * from core.source_job where run_id=%s",
                                                     (parent["id"],))} if parent else {}
        for s in p.sources:
            pj = parent_jobs.get(s.id)
            if s.id in off:
                conn.execute("""insert into core.source_job (run_id, source, required, state, detail, finished_at)
                                values (%s,%s,%s,'switched_off',%s,now())""",
                             (run_id, s.id, s.id in req, _off_text(off[s.id])))
                continue
            reuse = pj is not None and pj["state"] in OK and (refresh is not None and s.id not in refresh)
            if reuse:
                jid = conn.execute(
                    """insert into core.source_job (run_id, source, required, state, attempts, detail, steps, reused_from_run,
                           started_at, finished_at) values (%s,%s,%s,%s,0,%s,%s,%s,now(),now()) returning id""",
                    (run_id, s.id, s.id in req, pj["state"], pj["detail"], J(pj["steps"]), parent["id"])).fetchone()["id"]
                _copy_snapshot(conn, parent["id"], run_id, s.id, jid)
            else:
                conn.execute("insert into core.source_job (run_id, source, required, state) values (%s,%s,%s,'waiting')",
                             (run_id, s.id, s.id in req))
        audit(conn, actor, "research.started", "research_run", run_id, person_id=person_id, version=version,
              process=p.ref,
              reused=[s for s, j in parent_jobs.items() if refresh is not None and s not in (refresh or [])])
    advance(run_id)
    return run_id


def _off_text(sw: dict) -> str:
    return f"Switched off by {sw['off_by']}: {sw['reason']}. Not checked."


def _copy_snapshot(conn, parent_run: int, run_id: int, source: str, job_id: int) -> None:
    """Copy a source's evidence and its confirmed facts into the new run (frozen snapshot). Facts that were merged into
    another source's come back undecided: that source may have been collected again, so they are compared again."""
    for ev in all_(conn, "select * from raw.evidence where run_id=%s and source=%s order by id", (parent_run, source)):
        new_id = conn.execute(
            """insert into raw.evidence (person_id, run_id, source_job_id, source, url, title, fetched_at, sha256,
                   content_type, payload, body, file, collector, lookup_id)
               values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id""",
            (ev["person_id"], run_id, job_id, ev["source"], ev["url"], ev["title"], ev["fetched_at"], ev["sha256"],
             ev["content_type"], J(ev["payload"]) if ev["payload"] is not None else None, ev["body"], ev["file"],
             ev["collector"], ev["lookup_id"])).fetchone()["id"]
        conn.execute(
            """insert into facts.fact (run_id, person_id, key, value, evidence_id, quote, quote_verified,
                   validation_error, note, identity, extracted_by, prompt_version, status, original_value, decided_by, reason)
               select %s, person_id, key, value, %s, quote, quote_verified, validation_error, note, identity, extracted_by,
                      prompt_version, case when merged then 'proposed' else status end, original_value,
                      case when merged then null else decided_by end, reason
               from (select *, status='rejected' and decided_by='automatic' as merged from facts.fact) f
               where evidence_id=%s and (status in ('confirmed','corrected','proposed') or merged) order by id""",
            (run_id, new_id, ev["id"]))


def set_state(job_id: int, state: str, *, actor: str, detail: str | None = None, error: str | None = None,
              execution_id: str | None = None, blocked_by: str | None = None, retryable: bool = False,
              check_url: str | None = None, steps: list[dict] | None = None,
              attempt: int | None = None) -> None:
    """Record what happened to a source. `retryable` failures are tried again by themselves AUTO_RETRIES times."""
    if state not in TERMINAL | {"queued", "running"}:
        raise Conflict(f"unknown state {state}")
    if state == "needs_human" and not (check_url or "").startswith(("http://", "https://")):
        state = "failed"             # nothing to show the researcher
    with tx() as conn:
        j = one(conn, """select j.*, r.runner, r.process_id, r.process_version from core.source_job j
                         join core.research_run r on r.id=j.run_id where j.id=%s for update of j""", (job_id,))
        if not j:
            raise Conflict("No such source job")
        if j["state"] in ("waiting", "switched_off") and state != "manual":
            raise Conflict(f"This source is {j['state'].replace('_', ' ')}; it was not asked for")
        if j["state"] == "manual" and actor_is_machine(actor):
            return                       # someone pasted it meanwhile; what they entered stands
        if attempt is not None and attempt != j["attempts"]:
            raise Conflict("This source has been started again since; the earlier try no longer counts")
        if state == "running" and actor_is_machine(actor) and (j["state"] in TERMINAL or j["not_before"]):
            return                       # a sign of life that arrived after the end: the source stays finished
        if steps is not None:
            conn.execute("update core.source_job set steps=%s where id=%s", (J(steps[-MAX_STEPS:]), job_id))
        again = state == "failed" and retryable and j["auto_retries"] < AUTO_RETRIES
        if again:
            conn.execute("""update core.source_job set state='queued', last_error=%s, auto_retries=auto_retries+1,
                                attempts=attempts+1, not_before=now() + make_interval(mins => %s), finished_at=null,
                                updated_at=now() where id=%s""", (error, 1 + 4 * j["auto_retries"], job_id))
        else:
            conn.execute(
                """update core.source_job set state=%s, detail=coalesce(%s, detail), last_error=%s,
                       n8n_execution_id=coalesce(%s, n8n_execution_id), blocked_by=%s, check_url=%s, not_before=null,
                       started_at = case when %s = 'running' and state <> 'running' then now() else started_at end,
                       finished_at = case when %s = any(%s) then now() else null end, updated_at=now()
                   where id=%s""",
                (state, detail, error, execution_id, blocked_by if state in NO_ACCESS else None,
                 check_url if state == "needs_human" else None, state, state,
                 list(TERMINAL), job_id))
        if j["state"] != state or again:
            audit(conn, actor, "job.retry_later" if again else f"job.{state}", "source_job", job_id,
                  run_id=j["run_id"], source=j["source"], error=error, detail=detail)
    if state in TERMINAL and not again:
        advance(j["run_id"])


def remember_salesforce_id(job_id: int, sid: str, *, actor: str) -> str | None:
    """Keep the Salesforce ID a check matched by RE ID, so the next check is direct. Never replaces one on record.
    Returns a warning when another person in the hub already has it."""
    with tx() as conn:
        r = one(conn, """select j.source, p.id, p.salesforce_account_id from core.source_job j
                         join core.research_run r on r.id=j.run_id join core.person p on p.id=r.person_id
                         where j.id=%s for update of p""", (job_id,))
        if not r or r["source"] != "salesforce" or r["salesforce_account_id"]:
            return None
        # Salesforce shows the same ID with 15 or 18 characters; the first 15 decide
        other = one(conn, "select full_name from core.person where left(salesforce_account_id, 15)=left(%s, 15)", (sid,))
        if other:
            return f"Check: {other['full_name']} in the hub already has this Salesforce account; may be a duplicate"
        conn.execute("update core.person set salesforce_account_id=%s where id=%s", (sid, r["id"]))
        audit(conn, actor, "person.salesforce_id", "person", r["id"], salesforce_account_id=sid)
    return None


def actor_is_machine(actor: str) -> bool:
    return "@" not in actor or actor.startswith(("collector", "agent"))


def add_evidence(job_id: int, ev: dict, *, actor: str) -> int:
    with tx() as conn:
        j = one(conn, """select j.*, r.person_id from core.source_job j join core.research_run r on r.id=j.run_id
                         where j.id=%s""", (job_id,))
        if not j:
            raise Conflict("No such job")
        return save_page(conn, ev, person_id=j["person_id"], run_id=j["run_id"], job_id=job_id, source=j["source"], actor=actor)


def save_page(conn, ev: dict, *, person_id: int, run_id: int, job_id: int | None, source: str, actor: str,
              lookup_id: int | None = None) -> int:
    file, body, payload = ev.get("file"), ev.get("body"), ev.get("payload")
    sha = _sha(source, ev.get("url") or "", body or "", json.dumps(payload, sort_keys=True, default=str), file or b"")
    return conn.execute(
        """insert into raw.evidence (person_id, run_id, source_job_id, source, url, title, fetched_at, sha256,
               content_type, payload, body, file, collector, lookup_id)
           values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id""",
        (person_id, run_id, job_id, source, ev.get("url"), ev.get("title"),
         ev.get("fetched_at") or datetime.now(timezone.utc), sha, ev.get("content_type", "text/plain"),
         J(payload) if payload is not None else None, body, file, ev.get("collector") or actor, lookup_id)).fetchone()["id"]


# ------------------------------------------------------------------ the gate

def advance(run_id: int) -> None:
    """Move a run on if it can: open the next stage, pause it, or start reading. Safe to call at any time."""
    to_send, read, paused = _advance_tx(run_id)
    for jid in to_send:
        dispatch(jid)
    if paused:
        _alert(run_id, paused)
    if read:
        BG(_extract_safely, run_id)


def _advance_tx(run_id: int) -> tuple[list[int], bool, list[str]]:
    with tx() as conn:
        run = _run(conn, run_id, lock=True)
        if run["status"] in ("awaiting_confirmation", "calculated", "returned"):
            # something pasted later: read what arrived since, then ask for confirmation
            from .extract import REPLACED
            late = one(conn, f"""select count(*) n from raw.evidence e where e.run_id=%s and e.lookup_id is null and not {REPLACED}
                                and e.content_type <> 'application/x-search'
                                and not exists (select 1 from facts.fact f where f.evidence_id=e.id)""", (run_id,))["n"]
            if late:
                conn.execute("update core.research_run set status='extracting' where id=%s", (run_id,))
            return [], bool(late), []
        if run["status"] not in ("collecting", "blocked"):
            return [], False, []
        jobs = all_(conn, "select * from core.source_job where run_id=%s order by id", (run_id,))
        if any(j["state"] in OPEN for j in jobs):      # let what is already running finish and save its evidence
            conn.execute("update core.research_run set status='collecting', blocked_on='{}', blocked_reason=null "
                         "where id=%s", (run_id,))
            return [], False, []

        proc = procs.installed_or_none(run["process_id"], run["process_version"])
        src = {s.id: s for s in (proc.sources if proc else procs.source_index().values())}
        waiting = [j for j in jobs if j["state"] == "waiting"]
        on = sorted({j["blocked_by"] or ("check:" if j["state"] == "needs_human" else "source:") + j["source"] for j in jobs if j["state"] in NO_ACCESS}
                    | set(_missing(conn, run, [src.get(j["source"]) for j in waiting],
                                   reading=settings.claude_enabled)))
        if on:
            newly = run["status"] != "blocked" or run["blocked_on"] != on
            conn.execute("update core.research_run set status='blocked', blocked_on=%s, blocked_reason=%s where id=%s",
                         (on, _reason(on), run_id))
            if newly:
                audit(conn, "hub", "research.blocked", "research_run", run_id, on=on)
            return [], False, on if newly else []
        if waiting:
            stage_of = lambda j: getattr(src.get(j["source"]), "stage", 2)      # noqa: E731
            stage = min(stage_of(j) for j in waiting)
            ids = [j["id"] for j in waiting if stage_of(j) == stage]
            conn.execute("update core.source_job set state='queued', updated_at=now() where id = any(%s)", (ids,))
            conn.execute("update core.research_run set status='collecting', stage=%s, blocked_on='{}', "
                         "blocked_reason=null where id=%s", (stage, run_id))
            return ids, False, []
        conn.execute("update core.research_run set status='extracting', blocked_on='{}', blocked_reason=null where id=%s",
                     (run_id,))
        return [], True, []


def _missing(conn, run: dict, sources: list, *, reading: bool) -> list[str]:
    """What the sources still to check need and do not have: checked before any Claude use is spent."""
    out: set[str] = set()
    sources = [s for s in sources if s is not None]
    agent = [s for s in sources if ws.is_agent(s)]
    if any(s.collector == "onprem" for s in sources) and not ws.beat_fresh(conn, "connector"):
        out.add("connector")
    if (agent or (reading and settings.agent_url)) and run["runner"] and not ws.beat_fresh(conn, "agent"):
        out.add("agent")
    if agent or (reading and settings.agent_url):
        if not run["runner"]:
            return sorted(out | {"runner"})
        have = ws.logins(conn, run["runner"])
        need = {ws.CLAUDE} | {s.browser_account for s in agent if s.browser_account}
        out |= {n for n in need if have.get(n, {}).get("state") != "ok"}
    return sorted(out)


def _reason(on: list[str]) -> str:
    return "Paused before any analysis: could not access " + ", ".join(ws.label(x) for x in on) + "."


def _alert(run_id: int, on: list[str]) -> None:
    """Tell the team (Teams, through n8n). Names no alum."""
    if not settings.alert_webhook or not _alert_once(run_id, on):
        return
    text = f"Research {run_id} is paused. Needs attention: {', '.join(ws.label(x) for x in on)}."
    try:
        httpx.post(settings.alert_webhook, timeout=10, headers={"X-Hub-Secret": settings.n8n_webhook_secret},
                   json={"text": text, "url": f"{settings.public_url.rstrip('/')}/research/{run_id}", "on": on})
    except httpx.HTTPError as e:
        log.warning("alert not delivered: %s", e)


_alerted: dict[tuple, float] = {}


def _alert_once(run_id: int, on: list[str]) -> bool:
    """False if the same alert went out in the last half hour (a cause that keeps coming back)."""
    key, now = (run_id, *on), time.monotonic()
    if now - _alerted.get(key, -1e9) < 1800:
        return False
    _alerted[key] = now
    return True


def block(run_id: int, on: str, detail: str) -> None:
    """Pause while reading: Claude signed out, hit its limit, or could not read some of the evidence."""
    with tx() as conn:
        conn.execute("update core.research_run set status='blocked', blocked_on=%s, blocked_reason=%s where id=%s",
                     ([on], f"Paused before the facts were complete: {detail}"[:1000], run_id))
        audit(conn, "hub", "research.blocked", "research_run", run_id, on=[on], detail=detail[:500])
    _alert(run_id, [on])


def recheck(run_id: int) -> None:
    """Resume a paused run whose cause has gone (signed in again, connector back). Repeats only what failed."""
    with tx() as conn:
        run = _run(conn, run_id, lock=True)
        if run["status"] != "blocked":
            return
        have = ws.logins(conn, run["runner"])
        up = {n for n in ("connector", "agent") if ws.beat_fresh(conn, n)} | \
             {s for s, v in have.items() if v["state"] == "ok"}
        conn.execute("""update core.source_job set state='queued', attempts=attempts+1, last_error=null, blocked_by=null,
                            finished_at=null, updated_at=now()
                        where run_id=%s and state in ('needs_login','failed') and blocked_by = any(%s)""",
                     (run_id, list(up)))
    advance(run_id)


def sweep() -> None:
    """Every half minute: notice what has died, send retries that are due, and resume what can go on."""
    with tx() as conn:
        dead = all_(conn, f"""select id from core.source_job where state='running'
                              and updated_at < now() - interval '{LEASE}'""")
        queued = all_(conn, """select j.id, j.source, j.not_before, j.updated_at < now() - interval '3 minutes' as old,
                                      r.process_id, r.process_version from core.source_job j
                               join core.research_run r on r.id=j.run_id
                               where j.state='queued' and r.status='collecting'""")
        conn_up, agent_up = ws.beat_fresh(conn, "connector"), ws.beat_fresh(conn, "agent")
        paused = all_(conn, """select id from core.research_run where status='blocked'
                               and not (blocked_on <@ array['reading']) order by id""")
        due = {r["id"] for r in all_(conn, """update core.source_job set not_before=null, updated_at=now()
                                              where state='queued' and not_before <= now() returning id""")}
    for j in dead:
        set_state(j["id"], "failed", actor="hub", error="The check stopped answering", retryable=True)
    for j in queued:
        proc = procs.installed_or_none(j["process_id"], j["process_version"])
        s = (proc.source(j["source"]) if proc else None) or procs.source_index().get(j["source"])
        if s is None:
            continue
        kind = "connector" if s.collector == "onprem" else "agent" if ws.is_agent(s) else "web"
        if kind == "web":
            if j["id"] in due:
                dispatch(j["id"])
            elif j["old"] and j["not_before"] is None:
                set_state(j["id"], "failed", actor="hub", error="The web collector did not start this check", retryable=True)
        elif j["old"] and not (conn_up if kind == "connector" else agent_up):
            set_state(j["id"], "failed", actor="hub", error=f"Waiting for {ws.label(kind)}, which is offline", blocked_by=kind)
    for r in paused:
        recheck(r["id"])
    from . import lookups
    lookups.sweep(agent_up)


def take(run_id: int, actor: str) -> None:
    """Run this research with the actor's own logins (lists sent by fundraisers start without anyone's)."""
    with tx() as conn:
        run = _run(conn, run_id, lock=True)
        if run["status"] not in ("collecting", "blocked"):
            raise Conflict("Only research that is still collecting can change hands")
        if one(conn, "select 1 from core.source_job where run_id=%s and state='running'", (run_id,)):
            raise Conflict("A source is being checked right now; try again when it has finished")
        conn.execute("update core.research_run set runner=%s where id=%s", (actor, run_id))
        audit(conn, actor, "research.taken", "research_run", run_id, before=run["runner"])
    recheck(run_id)
    advance(run_id)


def switch_source(source: str, off: bool, reason: str, actor: str) -> None:
    """Admin only: stop checking a source for everyone, or start again. Recorded on every result it affects."""
    if off and not reason.strip():
        raise Conflict("Say why this source is being switched off")
    if source not in procs.source_index():
        raise Conflict("No such source")
    with tx() as conn:
        audit(conn, actor, "source.off" if off else "source.on", "source", source, reason=reason)
        if not off:
            conn.execute("delete from core.source_switch where source=%s", (source,))
            return
        sw = one(conn, """insert into core.source_switch (source, reason, off_by) values (%s,%s,%s)
                          on conflict (source) do update set reason=excluded.reason, off_by=excluded.off_by, off_at=now()
                          returning *""", (source, reason.strip(), actor))
        runs = [r["run_id"] for r in all_(conn, """
            update core.source_job j set state='switched_off', detail=%s, blocked_by=null, finished_at=now(), updated_at=now()
            from core.research_run r where r.id=j.run_id and j.source=%s and r.status in ('collecting','blocked')
              and j.state in ('waiting','queued','needs_login','needs_human','failed') returning j.run_id""", (_off_text(sw), source))]
    for rid in runs:
        advance(rid)


def _extract_safely(run_id: int) -> None:
    from .extract import extract_run
    try:
        extract_run(run_id)
    except Exception as e:  # noqa: BLE001 — never leave the run stuck in 'extracting'
        log.exception("extraction failed for run %s", run_id)
        block(run_id, "reading", f"Claude could not read the evidence ({str(e)[:300]})")


def retry(run_id: int, source: str, actor: str) -> None:
    with tx() as conn:
        j = one(conn, "select * from core.source_job where run_id=%s and source=%s", (run_id, source))
        if not j:
            raise Conflict("No such source job")
        if j["state"] in ("queued", "running", "waiting"):
            raise Conflict("Already under way")
        if j["state"] == "switched_off" and one(conn, "select 1 from core.source_switch where source=%s", (source,)):
            raise Conflict("This source is switched off by the admin")
        r = _run(conn, run_id, lock=True)
        if r["status"] in ("approved",):
            raise Conflict("This run is approved; start a new version to re-research")
        if r["status"] == "extracting":
            raise Conflict("Claude is reading the evidence; try again when it has finished")
        # 'waiting' rather than 'queued': its login is checked again before anything is spent on it
        conn.execute("""update core.source_job set state='waiting', attempts=attempts+1, auto_retries=0, last_error=null,
                        blocked_by=null, not_before=null, reused_from_run=null, finished_at=null, updated_at=now()
                        where id=%s""", (j["id"],))
        conn.execute("update core.research_run set status='collecting' where id=%s", (run_id,))
        audit(conn, actor, "job.retry", "source_job", j["id"], run_id=run_id, source=source)
    advance(run_id)


def resume(run_id: int, actor: str) -> None:
    """Try everything that paused this run again."""
    with tx() as conn:
        run = _run(conn, run_id, lock=True)
        if run["status"] != "blocked":
            raise Conflict("This research is not paused")
        conn.execute("""update core.source_job set state='waiting', attempts=attempts+1, auto_retries=0, last_error=null,
                            blocked_by=null, not_before=null, finished_at=null, updated_at=now()
                        where run_id=%s and state in ('needs_login','needs_human','failed')""", (run_id,))
        audit(conn, actor, "research.resumed", "research_run", run_id)
    advance(run_id)


def human_check(run_id: int, source: str, actor: str) -> dict:
    """The check a researcher is about to pass. Only in the browser the research runs in: that is where it counts."""
    with tx() as conn:
        run = _run(conn, run_id)
        j = one(conn, "select id, check_url from core.source_job where run_id=%s and source=%s and state='needs_human'",
                (run_id, source))
        if not j:
            raise Conflict("This source is not waiting for a human check")
        if run["runner"] != actor:
            raise Conflict(f"This research uses the browser of {run['runner']}. Take it over first, or ask them to pass the check")
        audit(conn, actor, "check.opened", "source_job", j["id"], run_id=run_id, source=source)
        return j


def human_check_passed(email: str, job_id: int) -> list[int]:
    """The site let the person in. Sites forget this within minutes, so everything of theirs that waits for the same
    site goes on at once. Returns the sources that were restarted."""
    with tx() as conn:
        waiting = all_(conn, """select j.id, j.run_id, j.source, j.check_url from core.source_job j
                                join core.research_run r on r.id=j.run_id
                                where r.runner=%s and j.state='needs_human' order by j.id for update of j""", (email,))
        host = next((urlsplit(j["check_url"]).hostname for j in waiting if j["id"] == job_id), None)
        same = [j for j in waiting if host and urlsplit(j["check_url"]).hostname == host]
        for j in same:
            conn.execute("""update core.source_job set state='queued', attempts=attempts+1, blocked_by=null, check_url=null,
                                last_error=%s, not_before=null, finished_at=null, updated_at=now() where id=%s""",
                         (f"The site asked for a human check at {j['check_url']}. A person has now passed it: open that page again.",
                          j["id"]))
            audit(conn, email, "check.passed", "source_job", j["id"], run_id=j["run_id"], source=j["source"], site=host)
    for rid in dict.fromkeys(j["run_id"] for j in same):
        advance(rid)
    return [j["id"] for j in same]


def manual_paste(run_id: int, source: str, fields: dict, actor: str) -> int:
    with tx() as conn:
        j = one(conn, "select * from core.source_job where run_id=%s and source=%s", (run_id, source))
        if not j:
            raise Conflict("No such source job")
        run = _run(conn, run_id)
        if run["status"] == "approved":
            raise Conflict("This run is approved; start a new version")
    src = _proc(run).source(source)
    body = "\n".join(f"{k}: {v}" for k, v in fields.items() if str(v).strip())
    eid = add_evidence(j["id"], {"title": f"{src.label if src else source} — pasted by researcher", "content_type": "text/plain",
                                 "payload": fields, "body": body, "collector": f"researcher:{actor}"}, actor=actor)
    set_state(j["id"], "manual", actor=actor, detail="Fields pasted by researcher")  # also triggers extraction
    return eid


def set_routes(run_id: int, routes: list[str], actor: str) -> None:
    with tx() as conn:
        run = _run(conn, run_id, lock=True)
        p = _proc(run)
        if not set(routes) <= p.route_ids():
            raise Conflict(f"Unknown route(s): {sorted(set(routes) - p.route_ids())}")
        conn.execute("update core.research_run set routes=%s where id=%s", (routes, run_id))
        req = set(p.required_sources(routes))
        for j in all_(conn, "select id, source, required, state from core.source_job where run_id=%s", (run_id,)):
            need = j["source"] in req
            if need != j["required"]:
                conn.execute("update core.source_job set required=%s where id=%s", (need, j["id"]))
            if need and not j["required"] and j["state"] == "not_applicable":     # this route needs it after all
                conn.execute("update core.source_job set state='waiting', updated_at=now() where id=%s", (j["id"],))
                conn.execute("update core.research_run set status='collecting' where id=%s", (run_id,))
        audit(conn, actor, "research.routes", "research_run", run_id, routes=routes)
    advance(run_id)


# ------------------------------------------------------------------ facts

def decide_fact(fact_id: int, *, status: str, actor: str, value=None, reason: str | None = None,
                reject_kind: str | None = None) -> dict:
    if reject_kind not in (None, "duplicate", "wrong", "other_person", "not_needed"):
        raise Conflict("Unknown reason for rejecting")
    if status not in ("confirmed", "corrected", "rejected"):
        raise Conflict("status must be confirmed, corrected or rejected")
    with tx() as conn:
        f = one(conn, """select f.*, e.body, e.source from facts.fact f left join raw.evidence e on e.id=f.evidence_id
                         where f.id=%s for update of f""", (fact_id,))
        if not f:
            raise Conflict("No such fact")
        run = _editable(conn, f["run_id"])
        if status == "corrected":
            if value is None or not reason:
                raise Conflict("A correction needs the right value and a reason")
            v = _proc(run).validate_fact(f["key"], value)
            conn.execute("""update facts.fact set value=%s, original_value=coalesce(original_value, value),
                            status='corrected', reject_kind=null, validation_error=null, decided_by=%s, reason=%s, updated_at=now()
                            where id=%s""", (J(v), actor, reason, fact_id))
            if f["extracted_by"].startswith("claude:"):
                excerpt = (f["quote"] or (f["body"] or "")[:500])
                conn.execute("""insert into core.correction_example (process_id, fact_id, source, key,
                                evidence_excerpt, wrong_value, right_value, reason, created_by)
                                values (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                             (run["process_id"], fact_id, f["source"] or "unknown", f["key"], excerpt, J(f["value"]),
                              J(v), reason, actor))
        elif status == "confirmed":
            if f["validation_error"]:
                raise Conflict(f"Fix the value first: {f['validation_error']}")
            conn.execute("update facts.fact set status='confirmed', reject_kind=null, decided_by=%s, reason=%s, updated_at=now() "
                         "where id=%s", (actor, reason, fact_id))
        else:
            conn.execute("update facts.fact set status='rejected', reject_kind=%s, decided_by=%s, reason=%s, "
                         "updated_at=now() where id=%s", (reject_kind, actor, reason, fact_id))
        audit(conn, actor, f"fact.{status}", "fact", fact_id, run_id=f["run_id"], key=f["key"], reason=reason)
        return one(conn, "select * from facts.fact where id=%s", (fact_id,))


def add_fact(run_id: int, key: str, value, actor: str, quote: str | None = None, evidence_id: int | None = None,
             *, note: str | None = None, proposed: bool = False) -> int:
    """A researcher's fact is confirmed as entered. An agent's fact is *proposed*: a person confirms it, so
    nothing an agent adds reaches the calculation unseen."""
    with tx() as conn:
        run = _editable(conn, run_id)
        v = _proc(run).validate_fact(key, value)
        if evidence_id is not None and not one(conn, "select 1 from raw.evidence where id=%s and run_id=%s",
                                               (evidence_id, run_id)):
            raise Conflict("That evidence belongs to a different research run")
        by = actor if actor.startswith("agent:") else f"researcher:{actor}"
        fid = conn.execute(
            """insert into facts.fact (run_id, person_id, key, value, evidence_id, quote, note, extracted_by, status,
                   decided_by) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id""",
            (run_id, run["person_id"], key, J(v), evidence_id, quote, note, by,
             "proposed" if proposed else "confirmed", None if proposed else actor)).fetchone()["id"]
        audit(conn, actor, "fact.proposed" if proposed else "fact.added", "fact", fid, run_id=run_id, key=key)
    return fid


def _editable(conn, run_id: int) -> dict:
    r = _run(conn, run_id)
    if r["status"] in ("approved", "awaiting_approval"):
        raise Conflict("This run is with the Head of Donor Relations or approved; start a new version to change facts")
    return r


# ------------------------------------------------------------------ calculate and decide

def calc_input(run: dict, ruleset_version: str | None = None, also: int | None = None) -> CalcInput:
    """Gather a run's confirmed facts and source states into the process's calculation input. `also`: a fact that is
    counted as if a researcher had kept it."""
    with tx() as conn:
        person = one(conn, "select full_name from core.person where id=%s", (run["person_id"],))
        facts = all_(conn, "select id, key, value from facts.fact where run_id=%s and (status in ('confirmed','corrected') or id=%s) order by id",
                     (run["id"], also))
        jobs = all_(conn, "select source, state, required from core.source_job where run_id=%s", (run["id"],))
    return CalcInput(person_name=person["full_name"], as_of=run["started_at"].date(), routes=list(run["routes"]),
                     facts=facts, source_status={j["source"]: j["state"] for j in jobs},
                     required_sources=sorted(j["source"] for j in jobs if j["required"]),
                     ruleset_text=ruleset_text(run["process_id"], ruleset_version or run["ruleset_version"]))


def calculate(run_id: int, actor: str, ruleset_version: str | None = None) -> dict:
    with tx() as conn:
        run = _run(conn, run_id)
        if run["status"] in ("collecting", "extracting"):
            raise Conflict("Still collecting; calculate once every source has finished or been retried")
        if run["status"] == "blocked":
            raise Conflict(f"{run['blocked_reason']} Fix that first; the calculation needs every source")
        if run["status"] == "approved":
            raise Conflict("Approved runs are frozen")
        n_facts = one(conn, "select count(*) n from facts.fact where run_id=%s and status in ('confirmed','corrected') "
                            "and decided_by is distinct from 'automatic'", (run_id,))["n"]
        pending = one(conn, "select count(*) n from facts.fact where run_id=%s and status='proposed'", (run_id,))["n"]
    if not run["routes"] and not n_facts:
        raise Conflict("Confirm the route(s) and at least one fact before calculating")
    p = _proc(run)
    version = ruleset_version or run["ruleset_version"]
    result = p.calculate(calc_input(run, version))
    result["unconfirmed_facts"] = pending
    result["process"] = {"id": p.id, "version": p.version}
    with tx() as conn:
        conn.execute(
            """update core.research_run set status=%s, calculated_at=now(), ruleset_version=%s,
                   facts_hash=%s, result_hash=%s, result=%s, headline_value=%s, classification=%s, confidence=%s
               where id=%s""",
            # without a figure it is not a result to share: it stays with the researcher, with what is missing
            ("awaiting_confirmation" if result.get("incomplete") else "calculated",
             version, result["facts_hash"], result["result_hash"], J(result), result["headline_value"],
             result["classification"], result["confidence"], run_id))
        audit(conn, actor, "research.calculated", "research_run", run_id, process=p.ref, ruleset=version,
              result_hash=result["result_hash"], classification=result["classification"],
              headline_value=result["headline_value"])
    return result


def submit(run_id: int, actor: str) -> None:
    with tx() as conn:
        r = one(conn, "select status from core.research_run where id=%s for update", (run_id,))
        if r["status"] != "calculated":
            raise Conflict("Calculate first")
        conn.execute("update core.research_run set status='awaiting_approval' where id=%s", (run_id,))
        audit(conn, actor, "research.submitted", "research_run", run_id)


def decide(run_id: int, actor: str, approve: bool, note: str | None, classification: str | None = None) -> None:
    with tx() as conn:
        r = _run(conn, run_id, lock=True)
        if r["status"] != "awaiting_approval":
            raise Conflict("Not awaiting approval")
        if approve:
            band = classification
            if band:
                d = procs.definition(r["process_id"], r["process_version"]) or {}
                if band not in {c["id"] for c in d.get("result_classes", [])}:
                    raise Conflict(f"Unknown result class {band!r}")
            if band and band != r["classification"] and not note:
                raise Conflict("Say why when recording a different result from the calculation's")
            conn.execute("""update core.research_run set status='approved', decided_by=%s, decided_at=now(),
                            decision_note=%s, classification=coalesce(%s, classification) where id=%s""",
                         (actor, note, band, run_id))
        else:
            if not note:
                raise Conflict("Say what needs re-research when returning a run")
            conn.execute("""update core.research_run set status='returned', decided_by=%s, decided_at=now(),
                            decision_note=%s where id=%s""", (actor, note, run_id))
        audit(conn, actor, "research.approved" if approve else "research.returned", "research_run", run_id,
              note=note, override=classification if classification and classification != r["classification"] else None)
