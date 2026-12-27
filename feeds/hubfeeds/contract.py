"""The pipeline feed contract (schema version 1).

Every source — an upstream project, an offline Excel file — becomes the same two files:

    <dir>/pipeline_feed.parquet   one row per person, the columns in FeedRow
    <dir>/manifest.json           who produced it, as of when, how many rows, and a checksum

The files only carry data to the hub; the hub loads them into Postgres (raw.feed_rows → core.person).
They hold personal data: write them outside OneDrive/git (default ~/.cache/donor-hub/feeds) and
delete them after pushing.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = "1"
DEFAULT_OUT = Path.home() / ".cache" / "donor-hub" / "feeds"


class FeedRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_key: str = Field(description="Stable id of the person inside this source (LA id, RE constituent id, row key)")
    full_name: str
    re_lookup_id: str | None = Field(None, description="Raiser's Edge constituent lookup_id, if linked")
    re_constituent_id: str | None = Field(None, description="Raiser's Edge system id, if linked")
    linkedin_url: str | None = None
    grad_year: int | None = None
    department: str | None = None
    degree: str | None = None
    current_title: str | None = None
    current_company: str | None = None
    city: str | None = None
    country: str | None = None
    source_reason: str = Field(description="Why this source put the person in the pipeline, in plain words")
    source_score: float | None = Field(None, description="The source's own ranking number (higher = stronger), for sorting")
    source_attributes: dict[str, Any] = Field(default_factory=dict, description="Everything else the source knows")

    @field_validator("re_lookup_id", "re_constituent_id", mode="before")
    @classmethod
    def _id(cls, v):
        if v is None or (isinstance(v, float) and math.isnan(v)) or str(v).strip() in ("", "nan", "None"):
            return None
        s = str(v).strip()
        return s[:-2] if s.endswith(".0") else s

    @field_validator("linkedin_url", mode="before")
    @classmethod
    def _url(cls, v):
        if not v or (isinstance(v, float) and math.isnan(v)):
            return None
        s = str(v).strip().rstrip("/")
        if s.startswith("linkedin.com") or s.startswith("www.linkedin.com"):
            s = "https://" + s
        return s.replace("http://", "https://").split("?")[0].lower()


class Manifest(BaseModel):
    schema_version: str = SCHEMA_VERSION
    source: str                 # machine name: prominent_alums, propensity, excel:<template>
    source_label: str           # shown on the dashboard tile
    description: str
    as_of: date                 # when the source's own data was current
    generated_at: datetime
    generator: str              # script or upload that produced the feed
    row_count: int
    sha256: str                 # of pipeline_feed.parquet
    columns: dict[str, str]     # FeedRow column → description
    attribute_columns: list[str] = Field(default_factory=list)


def _clean(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    if isinstance(v, (pd.Timestamp, datetime, date)):
        return v.isoformat()
    if hasattr(v, "item"):  # numpy scalar
        return _clean(v.item())
    return v


def write_feed(rows: list[dict], *, source: str, source_label: str, description: str, as_of: date,
               generator: str, out_dir: Path | None = None) -> Path:
    """Validate rows against FeedRow and write parquet + manifest. Returns the feed directory."""
    valid = []
    seen: set[str] = set()
    for i, r in enumerate(rows):
        r = {k: _clean(v) for k, v in r.items()}
        r["source_attributes"] = {k: _clean(v) for k, v in (r.get("source_attributes") or {}).items()
                                  if _clean(v) is not None}
        row = FeedRow.model_validate(r)
        if row.source_key in seen:
            raise ValueError(f"row {i}: duplicate source_key {row.source_key!r}")
        seen.add(row.source_key)
        valid.append(row.model_dump())
    out = (out_dir or DEFAULT_OUT) / f"{source.replace(':', '_')}_{as_of.isoformat()}"
    out.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(valid)
    df["source_attributes"] = df["source_attributes"].map(lambda d: json.dumps(d, ensure_ascii=False, sort_keys=True))
    pq = out / "pipeline_feed.parquet"
    df.to_parquet(pq, index=False)
    attrs = sorted({k for r in valid for k in r["source_attributes"]})
    man = Manifest(source=source, source_label=source_label, description=description, as_of=as_of,
                   generated_at=datetime.now(timezone.utc), generator=generator, row_count=len(valid),
                   sha256=hashlib.sha256(pq.read_bytes()).hexdigest(),
                   columns={k: (f.description or k) for k, f in FeedRow.model_fields.items()},
                   attribute_columns=attrs)
    (out / "manifest.json").write_text(man.model_dump_json(indent=1))
    return out


def read_feed(feed_dir: Path) -> tuple[Manifest, list[FeedRow]]:
    """Load and verify a feed (checksum, row count, every row against the contract)."""
    man = Manifest.model_validate_json((feed_dir / "manifest.json").read_text())
    pq = feed_dir / "pipeline_feed.parquet"
    if hashlib.sha256(pq.read_bytes()).hexdigest() != man.sha256:
        raise ValueError("pipeline_feed.parquet does not match the manifest checksum")
    df = pd.read_parquet(pq)
    rows = []
    for r in df.to_dict("records"):
        r = {k: _clean(v) for k, v in r.items()}
        r["source_attributes"] = json.loads(r["source_attributes"] or "{}")
        rows.append(FeedRow.model_validate(r))
    if len(rows) != man.row_count:
        raise ValueError(f"manifest says {man.row_count} rows, file has {len(rows)}")
    return man, rows
