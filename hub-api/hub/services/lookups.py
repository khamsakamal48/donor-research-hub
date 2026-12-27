"""One missing detail, found when a researcher asks for it: the pay of a single job.

The research it belongs to is not touched: not its status, its result or its sources. Claude searches with the asker's own
sign-in, saves the page it used, and the figure is a suggestion like any other. It counts after Keep and Recalculate.
A lookup never starts, or starts again, by itself.

queued → running (the agent searches) → reading (the saved page) → found | none; or failed, with the reason."""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

from research_process import ResearchProcess

from .. import process as procs
from ..config import settings
from ..db import J, all_, audit, one, tx
from . import extract, research
from . import workspaces as ws
from .research import Conflict

log = logging.getLogger("hub.lookups")
MAX_STEPS = 60
OPEN = ("queued", "running", "reading")
CLOSED = ("awaiting_approval", "approved")
EDITABLE = ("awaiting_confirmation", "calculated", "returned")
SENT = "This research was sent for approval before Claude had finished, so nothing was added."
CLAUDE_OUT = {"limited": "Claude's usage limit is reached. Try again when it has reset.",
              "needs_login": "Sign in to Claude under My logins first."}


_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="lookup")   # its own: a long research must not hold up an answer


def _bg(fn, *args) -> None:
    _pool.submit(fn, *args)


BG = _bg                      # tests replace this with a direct call


def _value(v: dict) -> dict:
    return {k: x for k, x in v.items() if x not in (None, "", False, "0", 0)}


def blanks(p: ResearchProcess | None, run: dict) -> list[dict]:
    """What the result had to leave out: why, and what became of the last lookup. Worked out when the page is opened."""
    if p is None or p.lookup is None or not run["result"]:
        return []
    states = {j["source"]: j["state"] for j in run["jobs"]}
    try:
        rows = p.lookup.blanks(run["result"], run["facts"], run["started_at"].year, states.get(p.lookup.source) in ("done", "empty", "manual"))
    except Exception:  # noqa: BLE001 — the result must open without it
        log.exception("run %s: the missing details could not be listed", run["id"])
        return []
    with tx() as conn:
        last = {r["fact_id"]: r for r in trail(conn, run["id"])}
    return [{**r, "lookup": last.get(r["fact_id"])} for r in rows]


def trail(conn, run_id: int) -> list[dict]:
    """Every time Claude was asked in this research, oldest first: by whom, in which words, what it was told and what it did."""
    return all_(conn, """select id, fact_id, state, detail, error, asked_by, instruction, told, steps, result_fact_id, created_at, finished_at
                         from core.lookup where run_id=%s order by id""", (run_id,))


def hide_words(run: dict) -> None:
    """The words searched for and what Claude was told are for those who check the research. Others see how it ended."""
    for x in [*run["lookups"], *(b["lookup"] for b in run["blanks"] if b.get("lookup"))]:
        x.update(told=None, steps=[], instruction=None)
    for j in run["jobs"]:
        j["steps"] = []


def ask(run_id: int, fact_id: int, actor: str, instruction: str | None = None) -> int:
    instruction = (instruction or "").strip() or None
    if not settings.claude_enabled:
        raise Conflict("Claude is switched off in this hub")
    with tx() as conn:
        run = research._run(conn, run_id, lock=True)               # two people pressing at once make one lookup
        if run["status"] not in EDITABLE:
            raise Conflict("Wait until this research has finished collecting")
        p = research._proc(run)
        if not p.lookup:
            raise Conflict("This research was made with a version that cannot do this")
        open_ = one(conn, "select id from core.lookup where fact_id=%s and state = any(%s)", (fact_id, list(OPEN)))
        if open_:
            return open_["id"]
        no = _not_wanted(conn, p, run_id, fact_id)
        if no:
            raise Conflict(no)
        name = one(conn, "select full_name from core.person where id=%s", (run["person_id"],))["full_name"]
        if instruction and " ".join(name.lower().split()) in " ".join(instruction.lower().split()):
            raise Conflict("Leave the person's name out: these words go to Claude and into web searches. The job is enough.")
        lid = conn.execute("insert into core.lookup (run_id, fact_id, asked_by, instruction, state) values (%s,%s,%s,%s,'queued') returning id",
                           (run_id, fact_id, actor, instruction)).fetchone()["id"]
        audit(conn, actor, "lookup.asked", "lookup", lid, run_id=run_id, fact_id=fact_id)
        claude = ws.logins(conn, actor).get(ws.CLAUDE, {}).get("state")
        if not ws.beat_fresh(conn, "agent"):
            _fail(conn, lid, "The research service is offline. Tell the admin, then try again.")
        elif claude != "ok":
            _fail(conn, lid, CLAUDE_OUT.get(claude, CLAUDE_OUT["needs_login"]))
    return lid


def _not_wanted(conn, p: ResearchProcess, run_id: int, fact_id: int) -> str | None:
    """Why a figure for this job has no use: checked when it is asked for, and again before it is written."""
    f = one(conn, "select * from facts.fact where id=%s and run_id=%s", (fact_id, run_id))
    if not f or f["key"] != p.lookup.about or f["status"] not in ("confirmed", "corrected"):
        return "Claude can look this up only for a job that is counted in this research"
    if f["value"].get("annual_comp"):
        return "This job already has a pay figure"
    jobs = [x["value"] for x in all_(conn, "select value from facts.fact where run_id=%s and key=%s and status in ('confirmed','corrected')",
                                     (run_id, p.lookup.about))]
    for x in all_(conn, "select value, status from facts.fact where run_id=%s and key=%s and status <> 'rejected' "
                        "and validation_error is null", (run_id, p.lookup.finds)):
        if p.lookup.fit(x["value"], f["value"], jobs):
            return ("There is already a suggested figure for this job. Check it first" if x["status"] == "proposed"
                    else "This job already has a pay figure")
    return None


def _fail(conn, lid: int, why: str) -> None:
    _end(conn, lid, "failed", error=why)


def _end(conn, lid: int, state: str, *, detail: str | None = None, error: str | None = None, fact_id: int | None = None) -> None:
    conn.execute("""update core.lookup set state=%s, detail=coalesce(%s, detail), error=%s, result_fact_id=%s, updated_at=now(),
                        finished_at=now() where id=%s""", (state, detail, error and error[:600], fact_id, lid))
    audit(conn, "hub", f"lookup.{state}", "lookup", lid, detail=detail, error=error)


# ------------------------------------------------------------------ the agent container

def claim(conn, spaces: dict, busy: dict[str, set[str]], capacity: int, per_user: int) -> list[dict]:
    """Lookups to start now. Called under agent_jobs.claim's lock."""
    for r in all_(conn, "select id, asked_by from core.lookup where state='running'"):
        busy.setdefault(r["asked_by"], set()).add(f"lookup-{r['id']}")
    out = []
    for r in all_(conn, """select l.id, l.run_id, l.fact_id, l.asked_by, l.instruction, f.value, r.process_id, r.process_version, r.status from core.lookup l
                           join facts.fact f on f.id=l.fact_id join core.research_run r on r.id=l.run_id
                           where l.state='queued' order by l.id"""):
        mine, who = busy.setdefault(r["asked_by"], set()), r["asked_by"]
        if r["status"] in CLOSED:
            _fail(conn, r["id"], SENT)
            continue
        if who not in spaces or len(out) >= capacity or len(mine) >= per_user:
            continue
        state = ws.logins(conn, who).get(ws.CLAUDE, {}).get("state")
        if state != "ok":
            _fail(conn, r["id"], CLAUDE_OUT.get(state, CLAUDE_OUT["needs_login"]))
            continue
        p = procs.installed_or_none(r["process_id"], r["process_version"])
        if not p or not p.lookup:
            _fail(conn, r["id"], "This research was made with a version that cannot do this.")
            continue
        if not conn.execute("update core.lookup set state='running', updated_at=now() where id=%s and state='queued'", (r["id"],)).rowcount:
            continue                                      # given up a moment ago
        mine.add(f"lookup-{r['id']}")
        s = p.source(p.lookup.source)
        # the job and nothing about the person: a pay page does not need to know who asks
        out.append({"kind": "lookup", "run_id": r["run_id"], "group": f"lookup-{r['id']}", "user_email": who, "slot": spaces[who]["slot"],
                    "job_id": r["id"], "source": s.id, "label": s.label, "job": {k: v for k, v in _value(r["value"]).items()
                                                                                if k in ("employer", "title", "start_year", "end_year", "country")},
                    "instruction": r["instruction"], "tried": _tried(conn, r["fact_id"], r["id"]),
                    "rejected": [{**_value(x["value"]), "reason": x["reason"]} for x in _rejected(conn, p, r["run_id"], r["value"])]})
    return out


def _tried(conn, fact_id: int, lid: int) -> list[str]:
    """Searches and pages of earlier lookups for the same job, so that asking again looks somewhere else."""
    out = [x["text"] if x["kind"] == "search" else x["url"] for r in all_(
        conn, "select steps from core.lookup where fact_id=%s and id<%s and state in ('found','none') order by id", (fact_id, lid)) for x in r["steps"]]
    return list(dict.fromkeys(x for x in out if x))[-20:]


def _rejected(conn, p: ResearchProcess, run_id: int, about: dict) -> list[dict]:
    """Figures a researcher threw out for the same thing."""
    return [x for x in all_(conn, """select value, original_value, reason from facts.fact where run_id=%s and key=%s and status='rejected'
                                     and validation_error is null and decided_by is not null and decided_by <> 'automatic' order by id""",
                            (run_id, p.lookup.finds)) if p.lookup.fit(x["value"], about)]


def _run_of(conn, lid: int) -> dict:
    """The research, locked, so that it cannot be sent for approval in between. Always locked before the lookup."""
    r = one(conn, "select run_id from core.lookup where id=%s", (lid,))
    if not r:
        raise Conflict("No such lookup")
    return research._run(conn, r["run_id"], lock=True)


def _live(conn, lid: int) -> dict:
    r = one(conn, "select * from core.lookup where id=%s for update", (lid,))
    if not r:
        raise Conflict("No such lookup")
    if r["state"] != "running":
        raise Conflict("This lookup has already ended")
    return r


def add_page(lid: int, ev: dict, *, actor: str) -> int:
    with tx() as conn:
        run = _run_of(conn, lid)
        _live(conn, lid)
        if run["status"] in CLOSED:
            raise Conflict(SENT)
        source = research._proc(run).lookup.source
        j = one(conn, "select id from core.source_job where run_id=%s and source=%s", (run["id"], source))
        conn.execute("update core.lookup set updated_at=now() where id=%s", (lid,))
        return research.save_page(conn, ev, person_id=run["person_id"], run_id=run["id"], job_id=j and j["id"], source=source,
                                  actor=actor, lookup_id=lid)


def report(lid: int, state: str, *, detail: str | None = None, error: str | None = None, told: str | None = None,
           steps: list[dict] | None = None) -> None:
    """What the agent says, in the words it uses for sources."""
    with tx() as conn:
        _live(conn, lid)
        conn.execute("update core.lookup set updated_at=now(), told=coalesce(%s, told), steps=coalesce(%s, steps) where id=%s",
                     (told, None if steps is None else J(steps[:MAX_STEPS]), lid))
        if state == "running":
            pass
        elif state in ("empty", "not_applicable"):
            _end(conn, lid, "none", detail=detail or "Nothing published was found.")
        elif state == "done":
            conn.execute("update core.lookup set state='reading', detail=%s, updated_at=now() where id=%s", (detail, lid))
        elif state == "needs_human":
            _fail(conn, lid, "The pay site asked for proof of a person, which Claude does not pass. Try again later, or add the pay yourself.")
        elif state in ("needs_login", "failed"):
            _fail(conn, lid, error or "The search did not finish.")
        else:
            raise Conflict(f"unknown state {state}")
    if state == "done":
        BG(_read_safely, lid)


# ------------------------------------------------------------------ reading what it saved

def _read_safely(lid: int) -> None:
    try:
        _read(lid)
    except extract.ClaudeUnavailable as e:
        why = CLAUDE_OUT.get(e.kind) or str(e)
    except Exception as e:  # noqa: BLE001 — never leave it hanging
        log.exception("lookup %s could not be read", lid)
        why = f"The saved page could not be read ({str(e)[:200]})."
    else:
        return
    with tx() as conn:
        _fail(conn, lid, why)


def _read(lid: int) -> None:
    with tx() as conn:
        r = one(conn, "update core.lookup set updated_at=now() where id=%s and state='reading' returning *", (lid,))
        if not r:
            return                                        # given up while it waited: do not spend Claude on it
        run = research._run(conn, r["run_id"])
        p = research._proc(run)
        about = one(conn, "select value from facts.fact where id=%s", (r["fact_id"],))["value"]
        person = one(conn, "select * from core.person where id=%s", (run["person_id"],))
        pages = all_(conn, "select * from raw.evidence where lookup_id=%s and run_id=%s and not (content_type = any(%s)) order by id",
                     (lid, run["id"], list(extract.NOT_READ)))
        rejected = _rejected(conn, p, run["id"], about)
    extract.CLAUDE_USER.set(r["asked_by"])
    told = extract._told_text(p.fact_key(p.lookup.about), [about])
    if r["instruction"]:
        told += "\n\n" + p.lookup.reading(r["instruction"])
    found, again = [], False
    for ev in pages:
        with tx() as conn:
            conn.execute("update core.lookup set updated_at=now() where id=%s", (lid,))
        with tx() as conn:
            outputs, pv = extract.read_page(conn, ev, person, p, "", told)
        for out in outputs:
            if out["identity_match"] not in ("confirmed", "probable"):       # about another company
                continue
            for pf, raw in extract._values(p, out["facts"]):
                if pf["key"] != p.lookup.finds:
                    continue
                try:
                    v = p.lookup.fit(p.validate_fact(pf["key"], raw), about)
                except ValueError:
                    continue
                if v and p.lookup.stand_in(v) and not r["instruction"]:       # nobody asked for the pay of something similar
                    continue
                if v and any(p.lookup.same(v, x["original_value"] or x["value"]) for x in rejected):
                    again = True
                elif v:
                    found.append((v, pf, ev, out, pv))
    with tx() as conn:
        status = _run_of(conn, lid)["status"]
        now = one(conn, "select state from core.lookup where id=%s for update", (lid,))
        if now["state"] != "reading":
            return
        if status in CLOSED:
            _fail(conn, lid, SENT)
            return
        no = _not_wanted(conn, p, run["id"], r["fact_id"])
        if no:
            _end(conn, lid, "none", detail=f"Not added: while Claude looked, this job changed. {no}.")
            return
        if not found:
            _end(conn, lid, "none", detail="Claude found only the figure that was already rejected." if again else
                 "Claude saved a page, but it gives no median or average for this job.")
            return
        v, pf, ev, out, pv = min(found, key=lambda x: p.lookup.better(x[0]))
        fid = extract.write_fact(conn, ev, person["id"], run["id"], pf, v, out, pv)
        _end(conn, lid, "found", fact_id=fid)


def close(conn, run_id: int, version: int) -> None:
    """A new version starts: what Claude would still find for the old one would never reach it."""
    for r in all_(conn, "select id from core.lookup where run_id=%s and state = any(%s) for update", (run_id, list(OPEN))):
        _fail(conn, r["id"], f"Version {version} of this research was started. Ask again there.")


def sweep(agent_up: bool) -> None:
    """Give up on what has died. Nothing is tried again by itself: the researcher decides."""
    with tx() as conn:
        for r in all_(conn, """select id, state from core.lookup where (state='running' and updated_at < now() - interval '15 minutes')
                               or (state='reading' and updated_at < now() - interval '30 minutes')
                               or (state='queued' and updated_at < now() - interval '1 hour')
                               or (state='queued' and not %s and updated_at < now() - interval '3 minutes') for update""", (agent_up,)):
            _fail(conn, r["id"], "The research service did not start this. Tell the admin, then try again." if r["state"] == "queued"
                  else "The search stopped before it finished. Try again.")


# ------------------------------------------------------------------ before the researcher decides

def effect(fact_id: int) -> dict:
    """The result now, and as it would be after Keep and Recalculate. Nothing is saved."""
    with tx() as conn:
        f = one(conn, "select run_id, status, validation_error from facts.fact where id=%s", (fact_id,))
        run = f and research._run(conn, f["run_id"])
    if not f or f["status"] != "proposed" or f["validation_error"] or not run["result"]:
        raise Conflict("There is nothing to compare for this fact")
    p = research._proc(run)
    now, after = (p.calculate(research.calc_input(run, also=x)) for x in (None, fact_id))
    was = run["result"]
    return {"before": {"value": was["headline_value"], "classification": was["classification"]},
            "after": {"value": after["headline_value"], "classification": after["classification"]},
            "why": p.lookup.why_moved(now, after) if p.lookup else None,
            # other decisions made since the last calculation move the figure too
            "other_changes": now["result_hash"] != was["result_hash"]}
