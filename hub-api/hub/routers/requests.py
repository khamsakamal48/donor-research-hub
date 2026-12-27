"""Research requests: upload a list, see what will happen to each person, submit, then follow its status."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from ..auth import User, current_user, require
from ..db import one, tx
from ..services import requests as svc
from ..services.research import Conflict

router = APIRouter(prefix="/api", tags=["requests"])
REQUESTERS = require("researcher", "head_dr", "fundraiser")


def _c(fn, *a, **k):
    try:
        return fn(*a, **k)
    except Conflict as e:
        raise HTTPException(409, str(e)) from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


def _owner_or_researcher(request_id: int, user: User) -> None:
    with tx() as conn:
        r = one(conn, "select created_by from core.research_request where id=%s", (request_id,))
    if not r:
        raise HTTPException(404)
    if r["created_by"] != user.email and not user.can("researcher", "head_dr"):
        raise HTTPException(403, "Only the person who uploaded this list, or a researcher, can change it")


@router.post("/requests/preview")
async def preview(file: UploadFile = File(...), sheet: str | None = Form(None), header_row: int = Form(1),
                  user: User = Depends(REQUESTERS)):
    data = await file.read()
    try:
        return svc.preview(data, file.filename, sheet, header_row)
    except Exception as e:  # noqa: BLE001 — an unreadable file is the uploader's to fix
        raise HTTPException(422, f"Could not read this file: {e}") from None


@router.post("/requests")
async def create(file: UploadFile = File(...), label: str = Form(...), column_map: str = Form(...),
                 sheet: str | None = Form(None), header_row: int = Form(1), user: User = Depends(REQUESTERS)):
    if not label.strip():
        raise HTTPException(422, "Give the list a name")
    try:
        cmap = {k: v for k, v in json.loads(column_map).items() if v}
    except (json.JSONDecodeError, AttributeError):
        raise HTTPException(422, "column_map must be a JSON object") from None
    unknown = set(cmap) - set(svc.FIELDS)
    if unknown:
        raise HTTPException(422, f"Unknown fields: {sorted(unknown)}")
    data = await file.read()
    return {"id": _c(svc.create, data, file.filename, label.strip(), cmap, sheet, header_row, user.email)}


@router.get("/requests")
def list_requests(mine: bool = False, user: User = Depends(current_user)):
    return svc.list_requests(user.email if mine else None)


@router.get("/requests/{request_id}")
def get_request(request_id: int, user: User = Depends(current_user)):
    out = _c(svc.status, request_id)
    out["can_edit"] = out["request"]["created_by"] == user.email or user.can("researcher", "head_dr")
    return out


class RowChange(BaseModel):
    person_id: int | None = None
    as_new: bool = False
    rerun: bool | None = None
    skip: bool | None = None


@router.patch("/requests/{request_id}/rows/{row_id}")
def change_row(request_id: int, row_id: int, body: RowChange, user: User = Depends(REQUESTERS)):
    _owner_or_researcher(request_id, user)
    _c(svc.update_row, request_id, row_id, actor=user.email, person_id=body.person_id, as_new=body.as_new,
       rerun=body.rerun, skip=body.skip)
    return {"ok": True}


@router.post("/requests/{request_id}/submit")
def submit(request_id: int, user: User = Depends(REQUESTERS)):
    _owner_or_researcher(request_id, user)
    return {"summary": _c(svc.submit, request_id, user.email)}


@router.post("/requests/{request_id}/cancel")
def cancel(request_id: int, user: User = Depends(REQUESTERS)):
    _owner_or_researcher(request_id, user)
    _c(svc.cancel, request_id, user.email)
    return {"ok": True}
