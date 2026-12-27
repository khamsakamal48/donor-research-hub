"""Propensity Scoring → pipeline feed.

Reads the latest run from propensity_analytics.analytics.scores and names from re_data
(both read-only), using the Propensity project's own .env. Must run on the IITB network.
Only never-donors in the model's shortlist are sent (top N by rank).

Off the network, build_from_export() makes the same feed from the workbook the project exports for the
fundraising team. Both use the source id "propensity", so a later live refresh replaces the exported data.
"""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pandas as pd

from ..contract import write_feed

DEFAULT_ROOT = Path.home() / "OneDrive" / "AI Workshop" / "Propensity Scoring"
KNOWN = {"constituent_id", "lookup_id", "p_give", "rank", "capacity_tier", "affinity_l1",
         "model_version", "as_of", "computed_at", "horizon_months"}


SOURCE = dict(source="propensity", source_label="Propensity Scoring (never-donors)",
              description="Alumni who have never given, ranked by the model's chance of a first gift, "
                          "with capacity tier, likely cause and who could introduce them.")
EXPORT_CORE = {"Name": "full_name", "RE lookup ID": "re_lookup_id", "Batch": "grad_year", "Degree": "degree",
               "Department": "department", "City": "city", "Country": "country"}
# The fundraising team's own review columns stay in their file.
EXPORT_REVIEW = {"Reviewed by", "Good prospect?", "If not, why", "Contacted on", "Outcome", "Comments"}
EXPORT_CHANCE = "Chance of a first gift in 12 months"


def _env(root: Path) -> dict[str, str]:
    env = {}
    for line in (root / ".env").read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def _connect(env: dict, db: str, user: str, pw: str):
    import psycopg2
    c = psycopg2.connect(host=env["PGHOST"], port=env.get("PGPORT", 5432), dbname=db, user=user, password=pw,
                         connect_timeout=15, application_name="donor_hub_feed")
    c.set_session(readonly=True, autocommit=True)
    return c


def build(root: Path = DEFAULT_ROOT, top_n: int = 2000, out_dir: Path | None = None) -> Path:
    env = _env(root)
    schema = env.get("ANALYTICS_SCHEMA", "analytics")
    with _connect(env, env["ANALYTICS_DB"], env["ANALYTICS_PGUSER"], env["ANALYTICS_PGPASSWORD"]) as c:
        sc = pd.read_sql(f'select * from "{schema}".scores', c)
        try:
            conn = pd.read_sql(f'select * from "{schema}".connections', c)
        except Exception:
            conn = pd.DataFrame()
    sort_col = "rank" if "rank" in sc else ("p_give" if "p_give" in sc else sc.columns[0])
    sc = sc.sort_values(sort_col, ascending=(sort_col == "rank")).head(top_n)
    ids = [int(x) for x in sc["constituent_id"]]
    with _connect(env, env.get("PGDATABASE", "re_data"), env["PGUSER"], env["PGPASSWORD"]) as c:
        names = pd.read_sql("select id as constituent_id, name, address_city, address_country "
                            "from constituent_list where id = any(%(ids)s)", c, params={"ids": ids})
    sc = sc.merge(names, on="constituent_id", how="left")
    intro = {}
    if not conn.empty and "connector_id" in conn:
        for cid, grp in conn.groupby("constituent_id"):
            intro[cid] = grp.sort_values("rank").head(5).drop(columns=["constituent_id"]).to_dict("records") \
                if "rank" in grp else grp.head(5).to_dict("records")

    as_of = pd.to_datetime(sc["as_of"].max()).date() if "as_of" in sc else date.today()
    rows = []
    for r in sc.to_dict("records"):
        p = r.get("p_give")
        bits = []
        if p == p and p is not None:
            bits.append(f"{float(p) * 100:.0f}% chance of a first gift in {int(r.get('horizon_months') or 12)} months")
        if r.get("rank") == r.get("rank") and r.get("rank") is not None:
            bits.append(f"rank {int(r['rank'])}")
        if r.get("capacity_tier"):
            bits.append(f"capacity {r['capacity_tier']}")
        if r.get("affinity_l1"):
            bits.append(f"likely cause: {r['affinity_l1']}")
        attrs = {k: v for k, v in r.items() if k not in {"name", "address_city", "address_country"}}
        attrs["introducers"] = intro.get(r["constituent_id"], [])
        rows.append({
            "source_key": str(r["constituent_id"]), "full_name": r.get("name") or f"RE {r['constituent_id']}",
            "re_constituent_id": r["constituent_id"], "re_lookup_id": r.get("lookup_id"),
            "city": r.get("address_city"), "country": r.get("address_country"),
            "source_reason": "; ".join(bits) or "Propensity shortlist",
            "source_score": float(p) * 100 if p == p and p is not None else None,
            "source_attributes": attrs,
        })
    return write_feed(rows, **SOURCE, as_of=as_of, generator=f"hubfeeds.adapters.propensity ({datetime.now():%Y-%m-%d})",
                      out_dir=out_dir)


def build_from_export(path: Path, as_of: date, out_dir: Path | None = None) -> Path:
    df = pd.read_excel(path, sheet_name="Candidates")
    missing = [c for c in ("Name", "RE lookup ID", EXPORT_CHANCE) if c not in df]
    if missing:
        raise ValueError(f"{path.name} is not a Propensity export: missing columns {missing}")
    rows = []
    for r in df.astype(object).where(df.notna(), None).to_dict("records"):
        if not r["Name"] or r["RE lookup ID"] is None:
            continue
        p = r[EXPORT_CHANCE]
        bits = [f"{float(p) * 100:.0f}% chance of a first gift in 12 months"] if p is not None else []
        bits += [f"{word}{int(r[c]) if c == 'Rank' else r[c]}" for c, word in
                 (("Rank", "rank "), ("Capacity tier", "capacity "), ("Likely cause", "likely cause: "))
                 if r.get(c) is not None]
        row = {new: r.get(old) for old, new in EXPORT_CORE.items()}
        row["grad_year"] = int(row["grad_year"]) if row["grad_year"] is not None else None
        row.update(source_key=f"re:{str(r['RE lookup ID']).removesuffix('.0')}",
                   source_reason="; ".join(bits) or "Propensity shortlist",
                   source_score=float(p) * 100 if p is not None else None,
                   source_attributes={k: v for k, v in r.items() if k not in EXPORT_CORE and k not in EXPORT_REVIEW})
        rows.append(row)
    return write_feed(rows, **SOURCE, as_of=as_of, generator=f"hubfeeds.adapters.propensity export ({path.name})",
                      out_dir=out_dir)
