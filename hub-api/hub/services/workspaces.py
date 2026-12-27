"""Private workspaces: each researcher's own logins (Claude, LinkedIn, PitchBook ...) in the agent container.

A run uses the workspace of the researcher who runs it, and nobody else's. The hub stores only whether each login
works. Passwords, cookies and Claude sign-ins stay in that person's browser profile inside the container."""
from __future__ import annotations

import hashlib
import hmac
import time
from datetime import datetime, timedelta, timezone

import httpx

from .. import process as procs
from ..config import settings
from ..db import all_, audit, one, tx

CLAUDE = "claude"
FRESH = timedelta(minutes=3)       # a connector or agent silent for longer than this is treated as down
LABEL = {CLAUDE: "Claude", "connector": "the campus database connection", "agent": "the research service",
         "reading": "reading the evidence", "runner": "a researcher's logins"}


def is_agent(src) -> bool:
    return src is not None and src.collector in ("agent", "browser")


def login_sources() -> dict[str, str]:
    """Login service → its label, for the active process."""
    return {s.browser_account: s.label for s in procs.active().sources if is_agent(s) and s.browser_account}


def label(what: str) -> str:
    if what.startswith("check:"):
        return f"{label('source:' + what[6:])} (it wants a human check)"
    if what.startswith("source:"):
        s = procs.source_index().get(what[7:])
        return s.label if s else what[7:]
    return LABEL.get(what) or login_sources().get(what, what)


def can_run(conn, email: str) -> bool:
    u = one(conn, "select roles from core.app_user where email=%s order by last_seen desc nulls last limit 1", (email,))
    return bool(u) and bool({"researcher", "head_dr", "admin"} & set(u["roles"]))


def ensure(email: str) -> int:
    """The person's workspace slot, created on first use."""
    with tx() as conn:
        conn.execute("select pg_advisory_xact_lock(4243)")
        w = one(conn, "select slot from core.workspace where user_email=%s", (email,))
        if w:
            return w["slot"]
        used = {r["slot"] for r in all_(conn, "select slot from core.workspace")}
        slot = next((n for n in range(1, settings.max_workspaces + 1) if n not in used), None)
        if slot is None:
            raise ValueError(f"All {settings.max_workspaces} workspaces are taken. Ask the admin to add more.")
        conn.execute("insert into core.workspace (user_email, slot) values (%s,%s)", (email, slot))
        audit(conn, email, "workspace.created", "workspace", slot)
        return slot


def logins(conn, email: str | None) -> dict[str, dict]:
    return {r["service"]: r for r in all_(conn, "select service, state, detail, last_check from core.workspace_login "
                                                "where user_email=%s", (email,))}


def view(email: str) -> dict:
    with tx() as conn:
        w = one(conn, "select slot from core.workspace where user_email=%s", (email,))
        have = logins(conn, email)
        online = beat_fresh(conn, "agent")
    services = {CLAUDE: "Claude", **login_sources()}
    return {"slot": w["slot"] if w else None, "online": online, "logins": [
        {"service": s, "label": lb, "state": have.get(s, {}).get("state", "unknown"),
         "detail": have.get(s, {}).get("detail"), "last_check": have.get(s, {}).get("last_check")}
        for s, lb in services.items()]}


def set_login(email: str, service: str, state: str, detail: str | None = None) -> None:
    if state not in ("unknown", "ok", "needs_login", "limited"):
        raise ValueError(f"unknown login state {state}")
    with tx() as conn:
        if not one(conn, "select 1 from core.workspace where user_email=%s", (email,)):
            raise ValueError("No such workspace")
        old = logins(conn, email).get(service, {}).get("state")
        conn.execute("""insert into core.workspace_login (user_email, service, state, detail, last_check)
                        values (%s,%s,%s,%s,now()) on conflict (user_email, service) do update
                        set state=excluded.state, detail=excluded.detail, last_check=now()""",
                     (email, service, state, detail))
        if old != state:
            audit(conn, "agent", f"login.{state}", "workspace", email, service=service, detail=detail)


# ------------------------------------------------------------------ is it running?

def beat(conn, name: str) -> None:
    conn.execute("insert into core.heartbeat (name, last_seen) values (%s, now()) "
                 "on conflict (name) do update set last_seen=now()", (name,))


def beat_fresh(conn, name: str) -> bool:
    r = one(conn, "select last_seen from core.heartbeat where name=%s", (name,))
    return bool(r) and r["last_seen"] > datetime.now(timezone.utc) - FRESH


# ------------------------------------------------------------------ the sign-in window

COOKIE = "hub_relogin"
WINDOW_SECONDS = 1800


def sign(slot: int, exp: int) -> str:
    return hmac.new(settings.collector_secret.encode(), f"workspace|{slot}|{exp}".encode(), hashlib.sha256).hexdigest()


def window_cookie(slot: int) -> str:
    exp = int(time.time()) + WINDOW_SECONDS
    return f"{slot}|{exp}|{sign(slot, exp)}"


def ask_agent(path: str, body: dict, timeout: float = 30) -> dict:
    """Call the agent container. Raises RuntimeError with a readable message."""
    if not settings.agent_url or not settings.collector_secret:
        raise RuntimeError("The research service is not set up (AGENT_URL, COLLECTOR_SHARED_SECRET)")
    try:
        r = httpx.post(f"{settings.agent_url}{path}", json=body, timeout=timeout,
                       headers={"X-Collector-Secret": settings.collector_secret})
    except httpx.HTTPError as e:
        raise RuntimeError(f"The research service is not answering ({type(e).__name__})") from None
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = r.text[:300]
        raise RuntimeError(str(detail))
    return r.json()
