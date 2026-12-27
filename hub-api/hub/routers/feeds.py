"""Pipeline sources: feed pushes from upstream projects and offline Excel uploads."""
from __future__ import annotations

import hashlib
import io
import json
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from hubfeeds.contract import read_feed

from ..auth import User, current_user, feed_service, require
from ..db import J, all_, audit, one, tx
from ..services import excel
from ..services.ingest import load_feed

router = APIRouter(prefix="/api", tags=["feeds"])


@router.post("/feeds")
async def push_feed(manifest: UploadFile = File(...), feed: UploadFile = File(...), caller: str = Depends(feed_service)):
    """Called by hub-push. Verifies the checksum and contract, then loads the feed."""
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "manifest.json").write_bytes(await manifest.read())
        (Path(d) / "pipeline_feed.parquet").write_bytes(await feed.read())
        try:
            man, rows = read_feed(Path(d))
        except Exception as e:
            raise HTTPException(422, f"Feed rejected: {e}") from None
    if man.source.startswith("excel:"):
        raise HTTPException(422, "excel:* sources are uploaded through the dashboard")
    return load_feed(man, rows, actor=caller if caller.startswith("agent:") else f"feed:{man.source}")


@router.get("/sources")
def sources(user: User = Depends(current_user)):
    with tx() as conn:
        return all_(conn, """
            select s.id, s.label, s.description, s.kind,
                   fv.as_of, fv.uploaded_at, fv.generator, fv.row_count,
                   (select count(*) from core.pipeline_membership m where m.source_id = s.id and m.active) as active_people,
                   (select count(*) from raw.feed_version v where v.source_id = s.id) as versions
            from core.source s
            left join lateral (select * from raw.feed_version v where v.source_id = s.id
                               order by uploaded_at desc limit 1) fv on true
            order by s.kind, s.label""")


@router.get("/sources/{source_id}/versions")
def versions(source_id: str, user: User = Depends(current_user)):
    with tx() as conn:
        return all_(conn, """select id, as_of, generated_at, generator, row_count, uploaded_by, uploaded_at
                             from raw.feed_version where source_id=%s order by uploaded_at desc""", (source_id,))


# ------------------------------------------------------------------ Excel

@router.post("/excel/preview")
async def excel_preview(file: UploadFile = File(...), sheet: str | None = Form(None), header_row: int = Form(1),
                        user: User = Depends(require("researcher", "head_dr", "agent"))):
    data = await file.read()
    out = excel.preview(data, file.filename, sheet, header_row)
    with tx() as conn:
        out["templates"] = all_(conn, """select t.id, t.source_id, s.label, t.column_map, t.sheet, t.header_row
                                         from core.excel_template t join core.source s on s.id = t.source_id""")
    cols = set(out["columns"])
    out["matching_templates"] = [t["source_id"] for t in out["templates"]
                                 if set(t["column_map"].values()) <= cols]
    return out


@router.post("/excel/templates")
def save_template(body: dict, user: User = Depends(require("researcher", "head_dr", "agent"))):
    """body: {label, description, sheet, header_row, column_map{field: column}, key_columns[], reason_columns[], score_column}"""
    label = (body.get("label") or "").strip()
    if not label or not body.get("column_map", {}).get("full_name"):
        raise HTTPException(422, "A template needs a label and the column holding the person's name")
    sid = excel.slug(label)
    key_cols = body.get("key_columns") or [body["column_map"]["full_name"]]
    with tx() as conn:
        conn.execute("""insert into core.source (id, label, description, kind) values (%s,%s,%s,'excel')
                        on conflict (id) do update set label=excluded.label, description=excluded.description""",
                     (sid, label, body.get("description", "")))
        conn.execute(
            """insert into core.excel_template (source_id, sheet, header_row, column_map, key_columns, reason_columns,
                   score_column, created_by) values (%s,%s,%s,%s,%s,%s,%s,%s)
               on conflict (source_id) do update set sheet=excluded.sheet, header_row=excluded.header_row,
                   column_map=excluded.column_map, key_columns=excluded.key_columns,
                   reason_columns=excluded.reason_columns, score_column=excluded.score_column""",
            (sid, body.get("sheet"), body.get("header_row", 1), J(body["column_map"]), key_cols,
             body.get("reason_columns", []), body.get("score_column"), user.email))
        audit(conn, user.email, "excel.template", "source", sid, column_map=body["column_map"])
    return {"source_id": sid}


@router.post("/excel/upload")
async def excel_upload(source_id: str = Form(...), file: UploadFile = File(...),
                       user: User = Depends(require("researcher", "head_dr", "agent"))):
    data = await file.read()
    with tx() as conn:
        tpl = one(conn, """select t.*, s.label, s.description from core.excel_template t
                           join core.source s on s.id=t.source_id where t.source_id=%s""", (source_id,))
    if not tpl:
        raise HTTPException(404, "No template for this source; map the columns first")
    try:
        man, rows = excel.to_feed(data, file.filename, dict(tpl), tpl["label"], user.email)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    return load_feed(man, rows, actor=user.email, source_kind="excel")
