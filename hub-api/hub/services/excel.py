"""Offline Excel / CSV research files → feed versions.

First upload of a new kind of file: the researcher maps its columns to feed fields once, and the
mapping is saved as a template. Later uploads of the same layout go straight in."""
from __future__ import annotations

import hashlib
import io
import re
from datetime import date, datetime, timezone

import pandas as pd
from hubfeeds.contract import FeedRow, Manifest

MAPPABLE = ["full_name", "re_lookup_id", "re_constituent_id", "linkedin_url", "grad_year", "department", "degree",
            "current_title", "current_company", "city", "country"]


def slug(name: str) -> str:
    return "excel:" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def read_table(data: bytes, filename: str, sheet: str | None = None, header_row: int = 1) -> pd.DataFrame:
    if filename.lower().endswith(".csv"):
        df = pd.read_csv(io.BytesIO(data), header=header_row - 1)
    else:
        df = pd.read_excel(io.BytesIO(data), sheet_name=sheet or 0, header=header_row - 1)
    df.columns = [str(c).strip() for c in df.columns]
    return df.dropna(how="all")


def preview(data: bytes, filename: str, sheet: str | None = None, header_row: int = 1) -> dict:
    """Headers, sheets and a guessed mapping, for the mapping screen. Sample values are not returned."""
    sheets = [] if filename.lower().endswith(".csv") else pd.ExcelFile(io.BytesIO(data)).sheet_names
    df = read_table(data, filename, sheet, header_row)
    guess = {}
    hints = {"full_name": ["name", "full name", "alum name"], "re_lookup_id": ["lookup", "re id", "constituent id"],
             "linkedin_url": ["linkedin"], "grad_year": ["batch", "grad year", "class of", "year"],
             "department": ["department", "dept"], "current_title": ["title", "designation"],
             "current_company": ["company", "organisation", "organization", "employer"], "city": ["city"],
             "country": ["country"]}
    for field, words in hints.items():
        for c in df.columns:
            if any(w == c.lower() or w in c.lower() for w in words):
                guess.setdefault(field, c)
    return {"sheets": sheets, "columns": list(df.columns), "rows": len(df), "suggested_map": guess}


def to_feed(data: bytes, filename: str, tpl: dict, label: str, uploaded_by: str) -> tuple[Manifest, list[FeedRow]]:
    df = read_table(data, filename, tpl.get("sheet"), tpl.get("header_row", 1))
    cmap: dict[str, str] = tpl["column_map"]
    missing = [c for c in [cmap.get("full_name"), *tpl["key_columns"]] if c and c not in df.columns]
    if missing or not cmap.get("full_name"):
        raise ValueError(f"File does not match the template: missing columns {missing or ['full_name']}")
    rows, seen = [], set()
    mapped_cols = set(cmap.values())
    for i, r in enumerate(df.to_dict("records")):
        def g(col):
            v = r.get(col) if col else None
            return None if v is None or (isinstance(v, float) and v != v) else v
        name = g(cmap["full_name"])
        if not name:
            continue
        key = "|".join(str(g(c)) for c in tpl["key_columns"]) or f"row{i}"
        if key in seen:
            key = f"{key}#{i}"
        seen.add(key)
        vals = {f: g(cmap.get(f)) for f in MAPPABLE}
        gy = vals.get("grad_year")
        try:
            vals["grad_year"] = int(float(gy)) if gy is not None else None
        except ValueError:
            vals["grad_year"] = None
        for f in ("re_lookup_id", "re_constituent_id", "current_title", "current_company", "city", "country",
                  "department", "degree", "full_name"):
            if vals.get(f) is not None:
                vals[f] = str(vals[f])
        reason = "; ".join(f"{c}: {g(c)}" for c in tpl.get("reason_columns", []) if g(c) is not None) or f"Listed in {label}"
        score = g(tpl.get("score_column"))
        try:
            score = float(score) if score is not None else None
        except (TypeError, ValueError):
            score = None
        attrs = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()
                 if k not in mapped_cols and g(k) is not None}
        rows.append(FeedRow.model_validate({**vals, "source_key": key, "source_reason": reason, "source_score": score,
                                            "source_attributes": attrs}))
    sha = hashlib.sha256(data).hexdigest()
    man = Manifest(source=tpl["source_id"], source_label=label, description=tpl.get("description", "Offline research file"),
                   as_of=date.today(), generated_at=datetime.now(timezone.utc),
                   generator=f"upload:{filename} by {uploaded_by}", row_count=len(rows), sha256=sha,
                   columns={k: k for k in FeedRow.model_fields}, attribute_columns=[])
    return man, rows
