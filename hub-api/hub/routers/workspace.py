"""My logins: each researcher signs in to Claude and the research sites once, in a private browser on the server.

The sign-in window is a remote screen of that browser. Only its owner can open it: the hub, which has checked who
they are, sets a signed cookie for that one workspace, and the agent container checks it on every connection."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from ..auth import User, current_user, require
from ..config import settings
from ..db import all_, audit, tx
from ..services import research
from ..services import workspaces as ws

router = APIRouter(prefix="/api", tags=["workspace"])
RESEARCHER = require("researcher", "head_dr")


def _agent(path: str, body: dict, timeout: float = 60) -> dict:
    try:
        return ws.ask_agent(path, body, timeout)
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from None


def _slot(user: User) -> int:
    try:
        return ws.ensure(user.email)
    except ValueError as e:
        raise HTTPException(409, str(e)) from None


@router.get("/workspace")
def mine(user: User = Depends(RESEARCHER)):
    return ws.view(user.email)


class Open(BaseModel):
    service: str


@router.post("/workspace/open")
def open_window(body: Open, response: Response, user: User = Depends(RESEARCHER)):
    """Open one service's sign-in page in my browser, and let me see that browser for half an hour."""
    if body.service != ws.CLAUDE and body.service not in ws.login_sources():
        raise HTTPException(404, "No such login")
    slot = _slot(user)
    _agent("/open", {"slot": slot, "user_email": user.email, "service": body.service})
    with tx() as conn:
        audit(conn, user.email, "workspace.opened", "workspace", slot, service=body.service)
    return _window(response, slot)


@router.post("/runs/{run_id}/jobs/{source}/human-check")
def open_check(run_id: int, source: str, response: Response, user: User = Depends(RESEARCHER)):
    """Open the page where a site asked for proof of a person, in the browser this research uses. Once the person has
    passed it, the agent says so and the source is checked again by itself."""
    try:
        j = research.human_check(run_id, source, user.email)
    except research.Conflict as e:
        raise HTTPException(409, str(e)) from None
    slot = _slot(user)
    _agent("/human-check", {"slot": slot, "user_email": user.email, "job_id": j["id"], "url": j["check_url"]})
    return _window(response, slot)


def _window(response: Response, slot: int) -> dict:
    """Let this person see their own browser for half an hour."""
    response.set_cookie(ws.COOKIE, ws.window_cookie(slot), max_age=ws.WINDOW_SECONDS, httponly=True,
                        secure=settings.public_url.startswith("https"), samesite="strict", path="/relogin/")
    return {"url": f"{settings.agent_public_url}/relogin/{slot}/vnc.html?autoconnect=1&reconnect=1&reconnect_delay=1000&resize=scale"
                   f"&path=relogin/{slot}/websockify"}


@router.post("/workspace/check")
def check(user: User = Depends(RESEARCHER)):
    """Check all my logins now."""
    slot = _slot(user)
    _agent("/check", {"slot": slot, "user_email": user.email}, timeout=240)
    return ws.view(user.email)


@router.get("/workspaces")
def everyone(user: User = Depends(require("admin"))):
    """Whose logins need attention. States only: an admin cannot open someone else's window."""
    with tx() as conn:
        return all_(conn, """select w.user_email, w.slot, coalesce(json_object_agg(l.service, l.state)
                                    filter (where l.service is not null), '{}') as logins
                             from core.workspace w left join core.workspace_login l using (user_email)
                             group by w.user_email, w.slot order by w.slot""")


class Switch(BaseModel):
    off: bool
    reason: str = ""


@router.get("/source-switches")
def switches(user: User = Depends(current_user)):
    with tx() as conn:
        return all_(conn, "select * from core.source_switch order by source")


@router.post("/source-switches/{source}")
def switch(source: str, body: Switch, user: User = Depends(require("admin"))):
    try:
        research.switch_source(source, body.off, body.reason, user.email)
    except research.Conflict as e:
        raise HTTPException(409, str(e)) from None
    return {"ok": True}
