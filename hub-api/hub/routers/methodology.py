"""Methodology page: rulesets, review queue, proposals, publishing a new version."""
from __future__ import annotations

import logging
import re

import yaml
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import process as procs
from ..auth import User, current_user, require
from ..db import J, all_, audit, one, tx
from ..services import assist, research

router = APIRouter(prefix="/api", tags=["methodology"])
log = logging.getLogger(__name__)


def _pid(process_id: str | None) -> str:
    return process_id or procs.active().id


def _loader(process_id: str):
    """The newest installed version of a process parses its rulesets; YAML is the shared format."""
    cands = [p for p in procs.installed() if p.id == process_id]
    if not cands:
        raise HTTPException(409, f"No installed version of {process_id} can read its rulesets")
    from research_process.registry import _vkey
    return max(cands, key=lambda p: _vkey(p.version)).load_ruleset


def _describe(process_id: str, text: str) -> dict:
    try:
        return _loader(process_id)(text).describe()["rules"]
    except HTTPException:
        return {rid: {"id": rid, **{k: r.get(k) for k in ("tag", "ref", "text")}, "value": r.get("value")}
                for rid, r in (yaml.safe_load(text).get("rules") or {}).items()}


def _notes(process_id: str, text: str) -> list[dict]:
    """The process's one-page method summaries, with this version's figures."""
    from research_process.registry import _vkey
    cands = [p for p in procs.installed() if p.id == process_id and p.method_notes]
    if not cands:
        return []
    p = max(cands, key=lambda p: _vkey(p.version))
    try:
        return p.method_notes(p.load_ruleset(text))
    except Exception:  # noqa: BLE001 — the rules themselves are still listed below it
        log.exception("%s: the method summary could not be written", process_id)
        return []


@router.get("/rulesets")
def rulesets(process_id: str | None = None, user: User = Depends(current_user)):
    pid = _pid(process_id)
    with tx() as conn:
        rows = all_(conn, "select process_id, version, hash, status, notes, approved_by, approved_at, created_at, yaml "
                          "from core.ruleset where process_id=%s order by created_at", (pid,))
        usage = {r["ruleset_version"]: r["n"] for r in all_(conn, "select ruleset_version, count(*) n from "
                                                                   "core.research_run where process_id=%s group by 1",
                                                            (pid,))}
    for r in rows:
        text = r.pop("yaml")
        r["rules"] = _describe(pid, text)
        r["method_notes"] = _notes(pid, text)
        r["runs"] = usage.get(r["version"], 0)
    return rows


@router.get("/review")
def review(status: str | None = None, process_id: str | None = None, user: User = Depends(current_user)):
    pid = _pid(process_id)
    with tx() as conn:
        if status:
            return all_(conn, "select * from core.review_item where process_id=%s and status=%s order by id desc",
                        (pid, status))
        return all_(conn, "select * from core.review_item where process_id=%s "
                          "order by (status in ('open','proposed')) desc, id desc", (pid,))


class Flag(BaseModel):
    rule_id: str
    title: str
    body: str
    kind: str = "rule_flag"
    process_id: str | None = None


@router.post("/review")
def flag(body: Flag, user: User = Depends(require("researcher", "head_dr"))):
    with tx() as conn:
        rid = conn.execute("""insert into core.review_item (process_id, kind, rule_id, title, body, created_by)
                              values (%s,%s,%s,%s,%s,%s) returning id""",
                           (_pid(body.process_id), body.kind, body.rule_id, body.title, body.body,
                            user.email)).fetchone()["id"]
    return {"id": rid}


@router.post("/review/propose/{rule_id}")
def propose(rule_id: str, process_id: str | None = None, user: User = Depends(require("head_dr", "researcher"))):
    try:
        return {"id": assist.propose(_pid(process_id), rule_id, user.email)}
    except ValueError as e:
        raise HTTPException(409, str(e)) from None


class Decide(BaseModel):
    accept: bool
    note: str | None = None


@router.post("/review/{item_id}/decide")
def decide(item_id: int, body: Decide, user: User = Depends(require("head_dr"))):
    with tx() as conn:
        conn.execute("""update core.review_item set status=%s, decided_by=%s, decided_at=now(), decision_note=%s
                        where id=%s""", ("accepted" if body.accept else "rejected", user.email, body.note, item_id))
        audit(conn, user.email, "review.decided", "review_item", item_id, accept=body.accept)
    return {"ok": True}


def _numbers(v):
    """The hub shows rule figures as exact text ("0.65"); saved as text, the calculation could not compare them."""
    if isinstance(v, str) and re.fullmatch(r"-?\d+(\.\d+)?", v):
        return float(v) if "." in v else int(v)
    if isinstance(v, list):
        return [_numbers(x) for x in v]
    if isinstance(v, dict):
        return {k: _numbers(x) for k, x in v.items()}
    return v


class Publish(BaseModel):
    process_id: str | None = None
    base_version: str
    new_version: str
    changes: dict[str, object]          # rule_id → new value
    notes: str
    review_items: list[int] = []


@router.post("/rulesets")
def publish(body: Publish, user: User = Depends(require("head_dr"))):
    """Create a new ruleset version from an existing one with some values changed. It starts as draft; approve
    it to make it the default for new calculations."""
    pid = _pid(body.process_id)
    load = _loader(pid)
    with tx() as conn:
        base = one(conn, "select yaml from core.ruleset where process_id=%s and version=%s", (pid, body.base_version))
        if not base:
            raise HTTPException(404, "No such base version")
        if one(conn, "select 1 from core.ruleset where process_id=%s and version=%s", (pid, body.new_version)):
            raise HTTPException(409, "That version already exists")
        doc = yaml.safe_load(base["yaml"])
        for rid, val in body.changes.items():
            if rid not in doc["rules"]:
                raise HTTPException(422, f"No rule {rid}")
            doc["rules"][rid]["value"] = _numbers(val)
        doc.update(version=body.new_version, status="draft", approved_by=None)
        text = f"# Derived from v{body.base_version} by {user.email}: {body.notes}\n" + yaml.safe_dump(doc, sort_keys=False,
                                                                                                    allow_unicode=True)
        try:
            rs = load(text)
        except Exception as e:  # noqa: BLE001 — a value of the wrong shape is caught before it is saved
            raise HTTPException(422, f"The new ruleset does not load: {e}") from None
        conn.execute("""insert into core.ruleset (process_id, version, hash, yaml, status, notes)
                        values (%s,%s,%s,%s,'draft',%s)""", (pid, rs.version, rs.hash, text, body.notes))
        if body.review_items:
            conn.execute("update core.review_item set status='accepted', decided_by=%s, decided_at=now() "
                         "where id = any(%s)", (user.email, body.review_items))
        audit(conn, user.email, "ruleset.created", "ruleset", f"{pid}@{rs.version}", changes=body.changes)
    return {"version": rs.version, "hash": rs.hash}


@router.post("/rulesets/{version}/approve")
def approve(version: str, process_id: str | None = None, user: User = Depends(require("head_dr"))):
    pid = _pid(process_id)
    load = _loader(pid)
    with tx() as conn:
        r = one(conn, "select yaml, status from core.ruleset where process_id=%s and version=%s for update",
                (pid, version))
        if not r:
            raise HTTPException(404)
        doc = yaml.safe_load(r["yaml"])
        doc.update(status="approved", approved_by=user.email)
        text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
        rs = load(text)
        conn.execute("update core.ruleset set status='retired' where process_id=%s and status='approved' "
                     "and version <> %s", (pid, version))
        conn.execute("""update core.ruleset set status='approved', yaml=%s, hash=%s, approved_by=%s, approved_at=now()
                        where process_id=%s and version=%s""", (text, rs.hash, user.email, pid, version))
        audit(conn, user.email, "ruleset.approved", "ruleset", f"{pid}@{version}")
    return {"ok": True, "hash": rs.hash}


@router.get("/runs/{run_id}/preview/{version}")
def preview_under(run_id: int, version: str, user: User = Depends(current_user)):
    """Recompute a run's confirmed facts under another ruleset version of its process, without saving."""
    with tx() as conn:
        run = one(conn, "select * from core.research_run where id=%s", (run_id,))
    if not run:
        raise HTTPException(404)
    try:
        p = research._proc(run)
        return p.calculate(research.calc_input(run, version))
    except research.Conflict as e:
        raise HTTPException(404, str(e)) from None
