"""Callbacks from collectors (via n8n) and the pull endpoint for the on-prem connector.
All authenticated with a collector service token, never a user session."""
from __future__ import annotations

import base64
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..auth import collector_service, job_service, lookup_service
from ..db import all_, one, tx
from ..services import agent_jobs, lookups, research, workspaces
from ..services.research import Conflict
from ..process import installed

router = APIRouter(prefix="/api/collect", tags=["collectors"])


class Step(BaseModel):
    kind: Literal["search", "page"]
    text: str = Field("", max_length=400)       # the words searched for, or the page's title
    url: str | None = Field(None, max_length=2000)
    problem: str | None = Field(None, max_length=200)
    saved: bool = False
    at: datetime | None = None


class State(BaseModel):
    state: str
    detail: str | None = None
    error: str | None = None
    execution_id: str | None = None
    collector: str | None = None
    blocked_by: str | None = None      # the login or service that must be fixed first
    salesforce_account_id: str | None = Field(None, pattern=r"^[A-Za-z0-9]{15}([A-Za-z0-9]{3})?$")   # the account matched
    check_url: str | None = None       # needs_human: the page where the site asks for proof of a person
    retryable: bool = True             # a failure that may pass by itself is tried again
    steps: list[Step] | None = None    # what Claude has done so far
    attempt: int | None = None         # which try this is about, as given when the work was claimed

    def done_so_far(self) -> list[dict] | None:
        return None if self.steps is None else [s.model_dump(mode="json") for s in self.steps]


class LookupState(State):
    told: str | None = Field(None, max_length=40000)     # everything Claude was told


class Evidence(BaseModel):
    url: str | None = None
    title: str | None = None
    content_type: str = "text/plain"
    payload: dict | list | None = None
    body: str | None = None
    file_b64: str | None = None
    fetched_at: datetime | None = None
    collector: str


@router.post("/jobs/{job_id}/state")
def job_state(job_id: int, body: State, token: str = Depends(job_service)):
    detail = body.detail
    if body.salesforce_account_id:
        warning = research.remember_salesforce_id(job_id, body.salesforce_account_id, actor=body.collector or "collector")
        detail = ". ".join(x for x in (detail, warning) if x)
    try:
        research.set_state(job_id, body.state, actor=body.collector or "collector", detail=detail,
                           error=body.error, execution_id=body.execution_id, blocked_by=body.blocked_by,
                           retryable=body.retryable, check_url=body.check_url, steps=body.done_so_far(), attempt=body.attempt)
    except Conflict as e:
        raise HTTPException(409, str(e)) from None
    return {"ok": True}


@router.post("/jobs/{job_id}/evidence")
def job_evidence(job_id: int, body: Evidence, token: str = Depends(job_service)):
    try:
        return {"evidence_id": research.add_evidence(job_id, _page(body), actor=body.collector)}
    except Conflict as e:
        raise HTTPException(404, str(e)) from None


def _page(body: Evidence) -> dict:
    ev = body.model_dump()
    if body.file_b64:
        ev["file"] = base64.b64decode(body.file_b64)
    ev.pop("file_b64", None)
    return ev


@router.post("/lookups/{lookup_id}/state")
def lookup_state(lookup_id: int, body: LookupState, token: str = Depends(lookup_service)):
    try:
        lookups.report(lookup_id, body.state, detail=body.detail, error=body.error, told=body.told,
                       steps=body.done_so_far())
    except Conflict as e:
        raise HTTPException(409, str(e)) from None
    return {"ok": True}


@router.post("/lookups/{lookup_id}/evidence")
def lookup_evidence(lookup_id: int, body: Evidence, token: str = Depends(lookup_service)):
    try:
        return {"evidence_id": lookups.add_page(lookup_id, _page(body), actor=body.collector)}
    except Conflict as e:
        raise HTTPException(409, str(e)) from None


@router.post("/connector/claim")
def connector_claim(body: dict, token: str = Depends(collector_service)):
    """The on-prem connector asks for work (outbound from the IITB network). body: {sources: [...], limit: n}.
    Claimed jobs move to 'running'; a job claimed but not finished in 15 minutes is handed out again."""
    asked = set(body.get("sources", []))
    wanted = [(p.id, p.version, s.id) for p in installed() for s in p.sources if s.collector == "onprem" and s.id in asked]
    with tx() as conn:
        workspaces.beat(conn, "connector")
        rows = all_(conn, """
            update core.source_job j set state='running', started_at=now(), updated_at=now()
            where j.id in (select s.id from core.source_job s join core.research_run r on r.id=s.run_id
                           where (r.process_id, r.process_version, s.source) in
                                 (select * from unnest(%s::text[], %s::text[], %s::text[]))
                             and ((s.state='queued' and (s.not_before is null or s.not_before <= now()))
                                  or (s.state='running' and s.updated_at < now() - interval '15 minutes'))
                           order by s.id limit %s for update of s skip locked)
            returning j.id, j.run_id, j.source""", (*[[w[i] for w in wanted] for i in range(3)], int(body.get("limit", 10))))
        out = []
        for r in rows:
            p = one(conn, """select p.id, p.full_name, p.re_lookup_id, p.re_constituent_id, p.linkedin_url, p.grad_year
                             from core.person p join core.research_run x on x.person_id=p.id where x.id=%s""",
                    (r["run_id"],))
            out.append({"job_id": r["id"], "source": r["source"], "person": p})
    return {"jobs": out}


# ------------------------------------------------------------------ the agent container

class AgentClaim(BaseModel):
    capacity: int = 5
    per_user: int = 5
    lookups: bool = False              # an agent that does not know about lookups must not be handed one


@router.post("/agent/claim")
def agent_claim(body: AgentClaim, token: str = Depends(collector_service)):
    """Claude sessions to start now: at most one per site and workspace. Also says which workspaces exist."""
    return agent_jobs.claim(body.capacity, body.per_user, body.lookups)


@router.post("/agent/checked")
def agent_checked(body: dict, token: str = Depends(collector_service)):
    """A researcher has passed a site's human check in their window: what waited for that site goes on."""
    try:
        return {"restarted": research.human_check_passed(body["user_email"], int(body["job_id"]))}
    except (KeyError, ValueError) as e:
        raise HTTPException(422, str(e)) from None


@router.post("/agent/login")
def agent_login(body: dict, token: str = Depends(collector_service)):
    """The agent reports whether a person's login works; research paused on it resumes by itself."""
    try:
        workspaces.set_login(body["user_email"], body["service"], body["state"], body.get("detail"))
    except (KeyError, ValueError) as e:
        raise HTTPException(422, str(e)) from None
    if body["state"] == "ok":
        agent_jobs.resume_for(body["user_email"], body["service"])
    return {"ok": True}
