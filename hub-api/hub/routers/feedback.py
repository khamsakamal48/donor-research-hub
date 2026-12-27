"""Leadership feedback on an alum's result (CEO, VPs, vertical heads).

Research results go to leadership directly; there is no approval step. What they say about a person is recorded
here against that person and the research version they saw, so it is never lost. Anyone signed in may record
it (leadership themselves, or a researcher relaying it from the weekly review). Claude (agents) may read it, not
write it. Marking an item addressed records who acted on it and how.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..auth import User, current_user, require
from ..db import all_, audit, one, tx

router = APIRouter(prefix="/api", tags=["feedback"])
PEOPLE = require("researcher", "head_dr", "viewer")
ROLES = ("ceo", "vp", "vertical_head", "other")
KINDS = ("agree", "too_high", "too_low", "missing_info", "comment")

COLUMNS = """id, person_id, run_id, given_by, given_by_role, kind, body, status, entered_by, created_at,
             addressed_by, addressed_at, addressed_note"""


class NewFeedback(BaseModel):
    given_by: str = Field(min_length=1, max_length=200)
    given_by_role: str
    kind: str = "comment"
    body: str = Field(min_length=1, max_length=8000)
    run_id: int | None = None


class Addressed(BaseModel):
    note: str | None = None


@router.get("/people/{person_id}/feedback")
def list_feedback(person_id: int, user: User = Depends(current_user)):
    with tx() as conn:
        return all_(conn, f"select {COLUMNS} from core.person_feedback where person_id=%s order by created_at desc",
                    (person_id,))


@router.get("/feedback")
def all_feedback(status: str | None = None, user: User = Depends(current_user)):
    """Every feedback item, newest first, with the person's name (what Claude reads when the process changes)."""
    where, params = [], []
    if status:
        where.append("f.status = %s")
        params.append(status)
    with tx() as conn:
        return all_(conn, f"""select f.*, p.full_name from core.person_feedback f join core.person p on p.id=f.person_id
                              {'where ' + ' and '.join(where) if where else ''} order by f.created_at desc limit 500""",
                    tuple(params))


@router.post("/people/{person_id}/feedback")
def add_feedback(person_id: int, body: NewFeedback, user: User = Depends(PEOPLE)):
    if body.given_by_role not in ROLES:
        raise HTTPException(422, f"given_by_role must be one of {', '.join(ROLES)}")
    if body.kind not in KINDS:
        raise HTTPException(422, f"kind must be one of {', '.join(KINDS)}")
    with tx() as conn:
        if not one(conn, "select 1 from core.person where id=%s", (person_id,)):
            raise HTTPException(404, "No such person")
        run_id = body.run_id
        if run_id is not None and not one(conn, "select 1 from core.research_run where id=%s and person_id=%s",
                                          (run_id, person_id)):
            raise HTTPException(422, "That research version is not this person's")
        if run_id is None:
            latest = one(conn, "select id from core.research_run where person_id=%s order by version desc limit 1",
                         (person_id,))
            run_id = latest["id"] if latest else None
        fid = conn.execute(
            """insert into core.person_feedback (person_id, run_id, given_by, given_by_role, kind, body, entered_by)
               values (%s,%s,%s,%s,%s,%s,%s) returning id""",
            (person_id, run_id, body.given_by.strip(), body.given_by_role, body.kind, body.body.strip(),
             user.email)).fetchone()["id"]
        audit(conn, user.email, "feedback.added", "person", person_id, feedback_id=fid, role=body.given_by_role)
    return {"id": fid}


@router.post("/feedback/{feedback_id}/addressed")
def mark_addressed(feedback_id: int, body: Addressed, user: User = Depends(require("researcher", "head_dr"))):
    with tx() as conn:
        f = one(conn, "select person_id from core.person_feedback where id=%s", (feedback_id,))
        if not f:
            raise HTTPException(404)
        conn.execute("""update core.person_feedback set status='addressed', addressed_by=%s, addressed_at=now(),
                        addressed_note=%s where id=%s""", (user.email, body.note, feedback_id))
        audit(conn, user.email, "feedback.addressed", "person", f["person_id"], feedback_id=feedback_id)
    return {"ok": True}
