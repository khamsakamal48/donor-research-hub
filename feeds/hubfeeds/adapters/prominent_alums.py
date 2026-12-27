"""Prominent Alums 2026 → pipeline feed.

Reads the project's published workbook (read-only); nothing in that project changes. Re-run after the
project's own run order (09 → 07 → 02 → 03 → 04 → 05) has refreshed outputs/.
"""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pandas as pd

from ..contract import write_feed

DEFAULT_ROOT = Path.home() / "OneDrive" / "Analytics" / "Alums working in Prominent Companies 2026"
SHEET = "All Included (A-C)"

CORE = {
    "Name": "full_name", "LinkedIn": "linkedin_url", "RE constituent ID (lookup_id)": "re_lookup_id",
    "Grad year": "grad_year", "IITB department": "department", "IITB degree": "degree",
    "Current title": "current_title", "Current company": "current_company", "City": "city", "Country": "country",
}
# Contact details stay in the source; the hub does not need them for research.
DROP = {"Business email", "Business email status", "Personal email"}


def _present(v) -> bool:
    return v is not None and not (isinstance(v, float) and v != v) and str(v).strip() not in ("", "nan")


def build(root: Path = DEFAULT_ROOT, out_dir: Path | None = None) -> Path:
    xlsx = root / "outputs" / "IITB_Prominent_Alums_2026.xlsx"
    df = pd.read_excel(xlsx, sheet_name=SHEET)
    as_of = date.fromtimestamp(xlsx.stat().st_mtime)
    try:
        dj = root / "outputs" / "dashboard_data.json"
        import json
        as_of = date.fromisoformat(json.loads(dj.read_text())["as_of"])
    except Exception:
        pass

    rows = []
    for r in df.to_dict("records"):
        key = next((f"{p}:{str(r[c]).removesuffix('.0')}" for c, p in
                    (("Live Alumni ID", "la"), ("RE constituent ID (lookup_id)", "re"), ("LinkedIn", "li"))
                    if _present(r.get(c))), None)
        if key is None:
            key = f"name:{r.get('Name')}|{r.get('Current company')}"
        bits = [f"Tier {r.get('Tier')}", f"score {r.get('Score (0-100)')}/100"]
        for col, word in (("Category", None), ("Seniority band", None), ("Founder", "founder"), ("Investor", "investor")):
            v = r.get(col)
            if isinstance(v, str) and v and v.lower() not in ("no", "false"):
                bits.append(word or v)
        if isinstance(r.get("Unicorn status (Tracxn)"), str) and r["Unicorn status (Tracxn)"]:
            bits.append(f"{r['Unicorn status (Tracxn)']} (Tracxn)")
        row = {new: r.get(old) for old, new in CORE.items()}
        gy = row.get("grad_year")
        row["grad_year"] = int(gy) if isinstance(gy, (int, float)) and gy == gy else None
        row.update(source_key=key, source_reason=", ".join(str(b) for b in bits),
                   source_score=float(r["Score (0-100)"]) if r.get("Score (0-100)") == r.get("Score (0-100)") else None,
                   source_attributes={k: v for k, v in r.items() if k not in CORE and k not in DROP})
        if not row["full_name"] or str(row["full_name"]) == "nan":
            continue
        rows.append(row)
    return write_feed(rows, source="prominent_alums", source_label="Alums in Prominent Companies 2026",
                      description="IITB alumni working at watchlist companies, tiered A–C by a rule-based score "
                                  "(company tier, seniority, estimated pay, tenure, founder scale, LA rating).",
                      as_of=as_of, generator=f"hubfeeds.adapters.prominent_alums ({datetime.now():%Y-%m-%d})",
                      out_dir=out_dir)
