"""What the agent container is asked to do: one Claude session per group of sources, in the runner's workspace."""
from __future__ import annotations

from .. import process as procs
from ..config import settings
from ..db import all_, one, tx
from . import lookups, research
from . import workspaces as ws

CLUE_CHARS = 6000


def claim(capacity: int, per_user: int, takes_lookups: bool = False) -> dict:
    sessions, locked_out = [], []
    with tx() as conn:
        conn.execute("select pg_advisory_xact_lock(4244)")
        ws.beat(conn, "agent")
        spaces = {w["user_email"]: w for w in all_(conn, "select user_email, slot from core.workspace order by slot")}
        rows = all_(conn, """select j.id, j.source, j.required, j.state, j.last_error, j.attempts, j.run_id, r.runner, r.person_id,
                                    r.inputs, r.process_id, r.process_version
                             from core.source_job j join core.research_run r on r.id=j.run_id
                             where r.status='collecting' and (j.state='running'
                                   or (j.state='queued' and (j.not_before is null or j.not_before <= now())))
                             order by r.id, j.id""")
        busy: dict[str, set[str]] = {}
        ready: dict[tuple, list] = {}
        for r in rows:
            proc = procs.installed_or_none(r["process_id"], r["process_version"])
            s = proc.source(r["source"]) if proc else None
            if not ws.is_agent(s) or r["runner"] not in spaces:
                continue
            group = s.agent_group or s.id
            if r["state"] == "running":
                busy.setdefault(r["runner"], set()).add(group)
            else:
                ready.setdefault((r["run_id"], group), []).append((r, s))
        if takes_lookups:                  # first: someone is waiting for the answer
            sessions += lookups.claim(conn, spaces, busy, capacity, per_user)
        for (run_id, group), items in ready.items():
            r = items[0][0]
            user = r["runner"]
            mine = busy.setdefault(user, set())
            if len(sessions) >= capacity or len(mine) >= per_user or group in mine:
                continue
            have = ws.logins(conn, user)
            need = [ws.CLAUDE, *{s.browser_account for _, s in items if s.browser_account}]
            missing = next((n for n in need if have.get(n, {}).get("state") != "ok"), None)
            if missing:
                locked_out += [(j["id"], missing) for j, _ in items]
                continue
            ids = [j["id"] for j, _ in items]
            conn.execute("""update core.source_job set state='running', started_at=now(), updated_at=now(), not_before=null, steps='[]'
                            where id = any(%s)""", (ids,))
            mine.add(group)
            sessions.append({
                "run_id": run_id, "group": group, "user_email": user, "slot": spaces[user]["slot"],
                "person": one(conn, """select id, full_name, linkedin_url, grad_year, department, degree, current_title,
                                              current_company, city, country from core.person where id=%s""", (r["person_id"],)),
                "hints": r["inputs"] or {}, "clues": _clues(conn, run_id),
                "jobs": [{"job_id": j["id"], "source": s.id, "label": s.label, "what": s.what, "login": s.browser_account,
                          "always_required": s.always_required, "look_for": list(s.paste_fields),
                          "last_problem": j["last_error"], "attempt": j["attempts"]} for j, s in items]})
    for jid, service in locked_out:
        research.set_state(jid, "needs_login", actor="hub", blocked_by=service, error=f"Sign in to {ws.label(service)} again")
    return {"sessions": sessions, "workspaces": list(spaces.values()), "services": list(ws.login_sources())}


def _clues(conn, run_id: int) -> list[dict]:
    """What stage 1 established about work and identity. Giving history stays in the hub: site checks do not need it."""
    out, left = [], CLUE_CHARS
    for e in all_(conn, """select source, title, body, payload from raw.evidence where run_id=%s
                           and source in ('linkedin','live_alumni') and content_type <> 'application/x-search'
                           order by source='linkedin' desc, id""", (run_id,)):
        text = (e["body"] or (str(e["payload"]) if e["payload"] else ""))[:left]
        if text:
            out.append({"source": e["source"], "title": e["title"], "text": text})
            left -= len(text)
        if left <= 0:
            break
    return out


def resume_for(email: str, service: str) -> None:
    """A login works again: carry on with the research that was waiting for it."""
    with tx() as conn:
        runs = all_(conn, "select id from core.research_run where runner=%s and status='blocked' and %s = any(blocked_on) "
                          "order by id", (email, service))
    for r in runs:
        research.recheck(r["id"])


def configured() -> bool:
    return bool(settings.agent_url)
