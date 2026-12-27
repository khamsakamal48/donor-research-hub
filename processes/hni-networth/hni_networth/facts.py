"""The facts this process extracts and how confirmed facts become the engine's input.
One fact = one reviewable item (a role, a stake, a fund, an FX rate)."""
from __future__ import annotations

import re
from dataclasses import replace
from datetime import date
from typing import Any, Literal

from donor_engine import facts as F
from research_process import FactKey, Field


class Pay(F._M):
    """What one job pays in a year, from a page about the job (or the company's own report), not from the job entry.
    Kept apart from the job so that rejecting a pay figure never removes the job, and accepting one never adds a second."""
    employer: str
    job_start_year: int | None = None       # which job at that employer
    annual_pay: F.Money
    measure: Literal["median", "average", "disclosed"]
    covers: str = ""                        # the title, level and country the page's figure is for
    comp_basis: Literal["disclosed", "era_published", "current_published"] = "current_published"
    first_year: bool = False                # with sign-on pay or first-year stock: more than a normal year
    level_unsure: bool = False              # the figure's level may not be the level of their job
    proxy: bool = False                     # for similar work, not this job: only when a researcher asked for that


MERGE_PAY = """6. Entries belong together when they give pay for the same job: the same employer and the same job_start_year. \
Exactly one entry stands for each job; the others for that job point at it. Never call it unsure because the figures differ.
7. Choose the one that stands in this order: pay the company disclosed for this person; the title, level and country that \
fit the job best (a figure for all levels fits worse than one for their level); a normal year before a first year; a median before an average; the currency the \
job is paid in before a converted one."""
MERGE_JOBS = """6. Two jobs are the same when they are at the same company in the same years, even if one source gives a \
different title: donor databases often hold a wrong or later title. Company names may be misspelled, shortened or carry \
Inc., Ltd or a former name.
7. When the main source splits one company into several positions and another source has a single entry for that company \
covering those years, point that entry at all of those positions.
8. A company and its parent are different employers when the main source lists them separately (YouTube and Google).
9. A job in the main source with an end date has ended, whatever the others say. A side role (board, adjunct, advisor) \
beside a main job is not a contradiction."""


def _has_pay(v: Any) -> bool:
    return bool(v.get("annual_comp") or v.get("esop_realised"))


def _years_meet(kept: dict, other: dict) -> bool:
    """Could these be the same job? Databases are often a year out, so touching years count."""
    return kept["start_year"] <= (other.get("end_year") or 9999) + 1 and other["start_year"] <= (kept.get("end_year") or 9999) + 1 \
        and not (_has_pay(other) and not _has_pay(kept))          # a pay figure must not disappear


def _double(a: dict, b: dict) -> bool:
    """The same employer in the same years. One job ending in the year the next starts is not that."""
    return same_name(a["employer"]) == same_name(b["employer"]) and bool(SIDE_JOB.search(a["title"])) == bool(SIDE_JOB.search(b["title"])) \
        and a["start_year"] < (b.get("end_year") or 9999) and b["start_year"] < (a.get("end_year") or 9999)


FACT_KEYS: tuple[FactKey, ...] = (
    FactKey("roles", F.Role, "list", "Jobs", "A job: employer, title, years, country, annual pay",
            {"employer": "Acme", "title": "VP Engineering", "country": "United States", "start_year": 2015,
             "end_year": None, "annual_comp": {"amount": 420000, "currency": "USD"}, "comp_basis": "current_published"},
            merge=MERGE_JOBS, main_sources=("linkedin",), needs_check=_has_pay, can_cover=_years_meet, clashes=_double,
            merge_name="employer"),
    FactKey("pay", Pay, "list", "Pay for a job",
            "What a job pays in a year, from a pay-benchmark page or a company report. Says which job it is for",
            {"employer": "Acme", "job_start_year": 2015, "annual_pay": {"amount": 420000, "currency": "USD"},
             "measure": "median", "covers": "VP Engineering, United States", "comp_basis": "current_published"},
            merge=MERGE_PAY, clashes=lambda a, b: same_name(a["employer"]) == same_name(b["employer"])
            and a.get("job_start_year") == b.get("job_start_year")),
    FactKey("founder_stakes", F.FounderStake, "list", "Founder stakes",
            "A company the person founded: type A–D, stake, valuation",
            {"company": "Acme", "type": "C", "stake_pct": 0.1, "valuation": {"amount": 50000000, "currency": "USD"},
             "valuation_date": "2025-01-01", "tenure_years": 5}),
    FactKey("investor.funds", F.Fund, "list", "Funds",
            "A fund the person carries in: size, IRR, vintage, seniority rank",
            {"name": "Example Fund II", "size": {"amount": 200000000, "currency": "USD"}, "irr": 0.2,
             "vintage_year": 2018, "seniority_rank": 1}),
    FactKey("investor", F.Investor, "one", "Investor indicators", "Personal-capacity investing indicators (Annexure 1)",
            {"personal_capacity_later_stage": False, "personal_capacity_indicators": []}),
    FactKey("partner", F.Partner, "one", "Partnership",
            "Consulting / IB partnership: firm class, tenure, senior-partner years",
            {"firm_class": "mbb", "tenure_years": 10, "senior_partner_years": 3, "on_firm_website": True}),
    FactKey("listed_holdings", F.Holding, "list", "Listed shareholdings", "Listed shares held in the person's name",
            {"company": "Acme Ltd", "shares": 10000, "price": {"amount": 1500, "currency": "INR"}, "promoter": False}),
    FactKey("other_assets", F.OtherAsset, "list", "Other financial assets",
            "Other financial assets: realised exits, disclosed holdings",
            {"label": "Realised exit proceeds", "value": {"amount": 50000000, "currency": "INR"}, "liquidity": "LIQUID"}),
    FactKey("hurun", F.Hurun, "one", "Hurun list", "A Hurun list entry",
            {"list_name": "Hurun India Rich List", "year": 2025, "net_worth": {"amount": 10000000000, "currency": "INR"}}),
    FactKey("cross_checks", F.CrossCheck, "list", "Cross-checks",
            "An independent second estimate: disclosure, shareholding, portfolio",
            {"method": "disclosure", "label": "Declared assets", "value": {"amount": 500000000, "currency": "INR"}}),
    FactKey("asset_signals", F.AssetSignal, "list", "Property and other assets",
            "Property and other non-banded asset signals",
            {"label": "Flat in Mumbai", "value": {"amount": 80000000, "currency": "INR"}}),
    FactKey("hni_signals", str, "list", "HNI signals", "A qualitative HNI signal with no figure", "Angel investor in 12 startups"),
    FactKey("red_flags", str, "list", "Red flags", "An SOP red flag", "Promoter shares pledged"),
    FactKey("trajectory_to_band", bool, "one", "Trajectory", "On a path to a band (Corridors of Wealth)", True),
    FactKey("fx", F.FxRate, "dict", "Exchange rates", "Today's FX rate: key fx.USD, fx.GBP, ...",
            {"inr_per_unit": "84"}, example_key="fx.USD", trusted_sources=("fx_rates",)),
    # profile facts: shown in the brief, not used by the calculation
    FactKey("profile", dict, "list", "Profile (for the brief)",
            "Profile information for the brief: education, IITB relationship, philanthropy, media",
            {"section": "education", "text": "B.Tech, Mechanical Engineering, IIT Bombay 1998"},
            used_in_calculation=False, needs_review=False),
)
# ------------------------------------------------------------------ the forms researchers correct facts with

_LIQ = (("LIQUID", "Liquid (cash, listed shares)"), ("SEMI", "Partly liquid"), ("PAPER", "On paper only"))
_FORMS: dict[str, tuple[Field, ...]] = {
    "roles": (
        Field("employer", "Employer", required=True), Field("title", "Job title", required=True),
        Field("start_year", "Start year", "year", required=True),
        Field("end_year", "End year", "year", "Leave empty if they still work there"),
        Field("country", "Country", required=True),
        Field("annual_comp", "Yearly pay", "money", "Total pay for a year, if known"),
        Field("comp_basis", "Where the pay figure comes from", "choice", options=(
            ("current_published", "Published pay for this job today"), ("era_published", "Published pay from that time"),
            ("disclosed", "Disclosed by the company")), more=True),
        Field("gap_years", "Years not working within this job", "number", "Sabbaticals or breaks", more=True),
        Field("esop_realised", "Money made from company shares", "money", more=True),
        Field("base_only", "The pay is base salary only", "yes_no", more=True),
        Field("partner_class", "Partner level", "choice", options=(
            ("mbb_senior", "Senior partner, McKinsey / BCG / Bain"), ("big4_senior", "Senior partner, Big Four"),
            ("ib_md", "Managing director, investment bank")), more=True)),
    "pay": (
        Field("employer", "Employer", required=True),
        Field("job_start_year", "Year that job started", "year", "Shows which job at this employer the pay is for"),
        Field("annual_pay", "Yearly pay", "money", "Total for a year: salary, bonus and shares", required=True),
        Field("measure", "Kind of figure", "choice", "Use a median if there is one", required=True, options=(
            ("median", "Median pay for this job"), ("average", "Average pay for this job"),
            ("disclosed", "What this person was actually paid"))),
        Field("covers", "What the figure covers", help="Title, level and country, and where you found it"),
        Field("comp_basis", "When the figure is from", "choice", options=(
            ("current_published", "Published today"), ("era_published", "Published when they held the job"),
            ("disclosed", "Disclosed by the company")), more=True),
        Field("first_year", "First-year pay, with sign-on money or extra stock", "yes_no", more=True),
        Field("level_unsure", "The level may not match their job", "yes_no", more=True),
        Field("proxy", "For similar work, not this job", "yes_no", "Such as the median of the sector in those years", more=True)),
    "founder_stakes": (
        Field("company", "Company", required=True),
        Field("type", "Kind of company", "choice", required=True, options=(
            ("A", "Listed company"), ("B", "Unicorn"), ("C", "Early or growing company"), ("D", "Sold or exited"))),
        Field("stake_pct", "Share owned", "percent"),
        Field("valuation", "Company valuation", "money"), Field("valuation_date", "Valuation date", "date"),
        Field("shares_held", "Shares held", "number", "Listed companies"),
        Field("share_price", "Share price", "money", "Listed companies"),
        Field("pledged_shares", "Shares pledged", "number", more=True),
        Field("acquisition_amount", "Sold for", "money", "If the company was sold"),
        Field("acquired_year", "Year sold", "year"),
        Field("incorporated_year", "Year started", "year", more=True),
        Field("tenure_years", "Years with the company", "number", more=True),
        Field("left_company", "Has left the company", "yes_no", more=True),
        Field("n_cofounders", "Number of founders", "whole", more=True),
        Field("vested_fraction", "Part of the stake already vested", "percent", more=True),
        Field("up_to_series_d", "Funding is at Series D or earlier", "yes_no", more=True),
        Field("liquidity_event", "Has had an IPO, sale or secondary", "yes_no", more=True),
        Field("heavy_liquidation_preference", "Investors are paid first (heavy preference)", "yes_no", more=True),
        Field("valuation_rose_after_acquisition", "Value rose after the sale", "yes_no", more=True)),
    "investor.funds": (
        Field("name", "Fund", required=True), Field("size", "Fund size", "money", required=True),
        Field("irr", "Yearly return (IRR)", "percent", required=True),
        Field("vintage_year", "Year the fund started", "year", required=True),
        Field("seniority_rank", "Position in the fund's team", "whole", "1 is the most senior"),
        Field("carry_realised", "Profit share already paid out", "yes_no", more=True)),
    "investor": (
        Field("personal_capacity_later_stage", "Invests their own money in later-stage companies", "yes_no"),
        Field("personal_capacity_indicators", "Signs of personal investing", "lines", "One per line")),
    "partner": (
        Field("firm_class", "Kind of firm", "choice", required=True, options=(
            ("mbb", "McKinsey / BCG / Bain"), ("big4", "Big Four"), ("ib", "Investment bank"), ("other", "Other"))),
        Field("tenure_years", "Years as partner", "number", required=True),
        Field("senior_partner_years", "Years as senior partner", "number"),
        Field("on_firm_website", "Listed on the firm's website", "yes_no")),
    "listed_holdings": (
        Field("company", "Company", required=True), Field("shares", "Number of shares", "number", required=True),
        Field("price", "Share price", "money", required=True), Field("promoter", "Is a promoter", "yes_no")),
    "other_assets": (
        Field("label", "What it is", required=True), Field("value", "Value", "money", required=True),
        Field("liquidity", "How easily it can be sold", "choice", required=True, options=_LIQ)),
    "hurun": (
        Field("list_name", "List", required=True), Field("year", "Year", "year", required=True),
        Field("net_worth", "Net worth on the list", "money", required=True)),
    "cross_checks": (
        Field("method", "Kind of estimate", "choice", required=True, options=(
            ("disclosure", "Declared by the person"), ("shareholding", "From shareholdings"),
            ("portfolio", "From their portfolio"), ("age_income", "From age and income"))),
        Field("label", "What it is", required=True), Field("value", "Value", "money"),
        Field("age", "Age", "whole", more=True), Field("annual_income", "Yearly income", "money", more=True),
        Field("promoter", "Is a promoter", "yes_no", more=True)),
    "asset_signals": (Field("label", "What it is", required=True), Field("value", "Value", "money")),
    "hni_signals": (Field("", "Signal", "long", required=True),),
    "red_flags": (Field("", "Red flag", "long", required=True),),
    "trajectory_to_band": (Field("", "On a path to a band", "yes_no"),),
    "fx": (Field("inr_per_unit", "Rupees for one unit of the currency", "number", required=True),),
    "profile": (
        Field("section", "Section", "choice", required=True, options=(
            ("professional", "Professional"), ("education", "Education"), ("iitb_relationship", "IIT Bombay relationship"),
            ("philanthropy", "Philanthropy"), ("media", "Media"), ("company", "Company"))),
        Field("text", "Details", "long", required=True)),
}
FACT_KEYS = tuple(replace(k, fields=_FORMS[k.key]) for k in FACT_KEYS)
KIND = {k.key: k.kind for k in FACT_KEYS}


def base_key(key: str) -> str:
    return "fx" if key.startswith("fx.") else key


def _with_ref(v: Any, ref: str) -> Any:
    """The fact row is the reference: graph nodes cite it, and through it the evidence and source. A `ref` inside
    the value (from extraction or a paste) would break that link, so it is replaced."""
    if isinstance(v, dict):
        return {**v, "ref": ref}
    return v


def assemble(*, person_name: str, as_of: date, routes: list[str], facts: list[dict],
             source_status: dict[str, str], required_sources: list[str]) -> F.Facts:
    """Build the engine input from confirmed/corrected fact rows (dicts with id, key, value).
    Rows are ordered by id so the same facts always assemble the same way."""
    doc: dict[str, Any] = {"as_of": as_of, "person_name": person_name, "routes": routes,
                           "source_status": source_status, "required_sources": required_sources}
    funds: list = []
    pays: list[dict] = []
    for f in sorted(facts, key=lambda r: r["id"]):
        key, ref = f["key"], f"fact:{f['id']}"
        bk = base_key(key)
        if bk == "profile" or bk not in KIND:
            continue
        v = _with_ref(f["value"], ref)
        if bk == "pay":
            pays.append(v)
        elif bk == "fx":
            doc.setdefault("fx", {})[key.split(".", 1)[1].upper()] = v
        elif bk == "investor.funds":
            funds.append(v)
        elif bk == "investor" and isinstance(v, dict):
            doc["investor"] = {**v, "funds": []}
        elif KIND[bk] == "list":
            doc.setdefault(bk, []).append(v)
        else:
            doc[bk] = v
    if funds or "investor" in doc:
        inv = dict(doc.get("investor") or {})
        inv["funds"] = funds
        doc["investor"] = inv
    roles = doc.get("roles") or []
    for i, r in enumerate(roles):
        if r.get("annual_comp") is None and (p := pay_for(r, roles, pays)):
            roles[i] = {**r, "annual_comp": {**p["annual_pay"], "ref": p["ref"]}, "comp_basis": p["comp_basis"]}
    return F.Facts.model_validate(doc)


FIRST_YEAR = "This is first-year pay: it includes sign-on money or extra stock that later years do not have."


def pay_for(role: dict, roles: list[dict], pays: list[dict]) -> dict | None:
    """The accepted pay figure for a job. The newest one counts if a researcher let two stand."""
    name = same_name(role["employer"])
    mine = [p for p in pays if same_name(p["employer"]) == name]
    exact = [p for p in mine if p.get("job_start_year") == role["start_year"]]
    if exact:
        return exact[-1]
    # their only job there: a start year that is missing or was corrected since does not matter
    return mine[-1] if mine and sum(same_name(r["employer"]) == name for r in roles) == 1 else None


# ------------------------------------------------------------------ duplicates and contradictions

_COMPANY_SUFFIX = re.compile(r"\b(inc|incorporated|ltd|limited|pvt|private|llc|llp|corp|corporation|co|company|plc)\b")
SIDE_JOB = re.compile(r"\b(adjunct|visiting|board|advis[eo]r|advisory|mentor|volunteer|trustee|part[- ]time)\b", re.I)
_NAME = {"founder_stakes": "company", "investor.funds": "name", "listed_holdings": "company", "other_assets": "label",
         "asset_signals": "label"}


def same_name(s: Any) -> str:
    return " ".join(_COMPANY_SUFFIX.sub(" ", re.sub(r"[^\w]+", " ", str(s or "").lower())).split())


def _roles_to_check(roles: list[dict]) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for r in roles:
        v = r["value"]
        start, end = v["start_year"], v.get("end_year")
        for o in roles:
            w = o["value"]
            if o is r or same_name(w["employer"]) != same_name(v["employer"]):
                continue
            ws, we = w["start_year"], w.get("end_year")
            if not (ws == start or (ws < (end or 9999) and start < (we or 9999))):
                continue
            ended = "" if we == end else f" ({o['source']} says {f'it ended in {we}' if we else 'it is still current'})"
            if ws == start or same_name(w["title"]) == same_name(v["title"]):
                msg = f"The same job also came from {o['source']}{ended}. Keep only one, or it is counted twice."
            else:
                msg = f"Overlaps with {w['title']} at the same employer, from {o['source']}{ended}."
            if msg not in out.setdefault(r["id"], []):
                out[r["id"]].append(msg)
        if end is None and not SIDE_JOB.search(v["title"]):
            later = sorted(((o["value"]["start_year"], o["value"]["employer"]) for o in roles
                            if o["value"]["start_year"] > start and not SIDE_JOB.search(o["value"]["title"])
                            and same_name(o["value"]["employer"]) != same_name(v["employer"])))
            if later:
                out.setdefault(r["id"], []).append(
                    f"Has no end year, but a later job started in {later[0][0]} at {later[0][1]}. If this job has "
                    f"ended, correct it or reject it; otherwise it counts as current.")
    return out


def compare(rows: list[dict]) -> dict[int, list[str]]:
    """What a researcher should look at before these facts are counted: {fact id: [sentence]}."""
    jobs = [r for r in rows if r["key"] == "roles"]
    out = _roles_to_check(jobs)
    pays = [r for r in rows if r["key"] == "pay"]
    for r in pays:
        v, say = r["value"], out.setdefault(r["id"], [])
        if v["measure"] != "disclosed":
            say.append(f"A stand-in: the {v['measure']} for {v.get('covers') or 'similar work'}, not for this job. "
                       "It counts only if you keep it." if v.get("proxy") else
                       f"An estimate: the {v['measure']} published for this job, not what they were actually paid. "
                       "It counts only if you keep it.")
        if v.get("first_year"):
            say.append(FIRST_YEAR + " Correct it to a normal year's pay if you can, or the net worth will be too high.")
        if v.get("level_unsure"):
            say.append("The level may not match their job. Click this fact to read why before you keep it.")
        if not any(pay_for(j["value"], [x["value"] for x in jobs], [v]) for j in jobs):
            say.append("Matches no job on the list, so it would not count. Correct the employer or start year.")
        if any(o is not r and same_name(o["value"]["employer"]) == same_name(v["employer"])
               and o["value"].get("job_start_year") == v.get("job_start_year") for o in pays):
            say.append("There is another pay figure for this job. Keep only one.")
    for r in rows:
        field = _NAME.get(r["key"])
        name = field and same_name(r["value"].get(field))
        for o in rows if name else ():
            if o is not r and o["key"] == r["key"] and same_name(o["value"].get(field)) == name:
                out.setdefault(r["id"], []).append(
                    f"Also came from {o['source']}. Keep only one, or it is counted twice.")
    return out


def fact_name(key: str, v: Any) -> str | None:
    """What a fact is about, so a decision made in earlier research can be recognised."""
    if key == "roles":
        return f"{same_name(v.get('employer'))}|{same_name(v.get('title'))}"
    if key == "pay":
        return f"{same_name(v.get('employer'))}|{v.get('job_start_year')}"
    if key == "profile":
        return same_name(v.get("text"))
    if key in _NAME:
        return same_name(v.get(_NAME[key]))
    return None


# ------------------------------------------------------------------ one-line summaries (tables, Banding tab)

def _money(m: Any) -> str:
    if not isinstance(m, dict) or m.get("amount") in (None, ""):
        return ""
    try:
        a = float(m["amount"])
    except (TypeError, ValueError):
        return str(m["amount"])
    cur = m.get("currency") or "INR"
    if cur == "INR":
        return f"₹{a / 1e7:,.2f} Cr" if a >= 1e6 else f"₹{a:,.0f}"
    sym = {"USD": "$", "GBP": "£", "EUR": "€"}.get(cur, cur + " ")
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= div:
            return f"{sym}{a / div:,.3g}{suf}"
    return f"{sym}{a:,.0f}"


def _pct(x: Any) -> str:
    try:
        return f"{float(x) * 100:.3g}%"
    except (TypeError, ValueError):
        return ""


def summarize(key: str, v: Any) -> str:
    bk = base_key(key)
    if not isinstance(v, dict):
        if bk == "trajectory_to_band":
            return "On a path to a band" if v else "No path to a band"
        return str(v)
    j = lambda *xs: " · ".join(x for x in xs if x)  # noqa: E731
    if bk == "roles":
        yrs = f"{v.get('start_year', '?')}–{v.get('end_year') or 'now'}"
        return j(f"{v.get('title', '')} at {v.get('employer', '')}", yrs, v.get("country"),
                 _money(v.get("annual_comp")) and _money(v.get("annual_comp")) + " a year")
    if bk == "pay":
        kind = {"disclosed": "disclosed pay"}.get(v.get("measure"), f"{v.get('measure')} for {'similar work' if v.get('proxy') else 'this job'}")
        return j(f"{v.get('employer', '')}{f', job from {y}' if (y := v.get('job_start_year')) else ''}",
                 f"{_money(v.get('annual_pay'))} a year ({kind})", v.get("covers"))
    if bk == "founder_stakes":
        return j(f"{v.get('company', '')} (type {v.get('type', '?')})", v.get("stake_pct") and _pct(v["stake_pct"]) + " stake",
                 _money(v.get("valuation")) and "valued " + _money(v.get("valuation")),
                 _money(v.get("acquisition_amount")) and "acquired for " + _money(v.get("acquisition_amount")))
    if bk == "investor.funds":
        return j(v.get("name", ""), _money(v.get("size")), v.get("irr") is not None and "IRR " + _pct(v["irr"]),
                 v.get("vintage_year") and f"vintage {v['vintage_year']}",
                 v.get("seniority_rank") and f"rank {v['seniority_rank']}")
    if bk == "investor":
        ind = v.get("personal_capacity_indicators") or []
        return j("Invests in personal capacity" if v.get("personal_capacity_later_stage") else "", ", ".join(ind)) \
            or "No personal-capacity indicators"
    if bk == "partner":
        return j(f"{str(v.get('firm_class', '')).upper()} partner", f"{v.get('tenure_years', '?')} yrs",
                 v.get("senior_partner_years") and f"{v['senior_partner_years']} yrs senior")
    if bk == "listed_holdings":
        return j(v.get("company", ""), f"{v.get('shares', '?')} shares", _money(v.get("price")) and "at " + _money(v.get("price")),
                 "promoter" if v.get("promoter") else "")
    if bk in ("other_assets", "asset_signals"):
        return j(v.get("label", ""), _money(v.get("value")), v.get("liquidity", "").lower())
    if bk == "hurun":
        return j(f"{v.get('list_name', '')} {v.get('year', '')}", _money(v.get("net_worth")))
    if bk == "cross_checks":
        return j(f"{v.get('method', '')}: {v.get('label', '')}", _money(v.get("value")))
    if bk == "fx":
        return f"₹{v.get('inr_per_unit')} per {key.split('.', 1)[-1].upper() if '.' in key else 'unit'}"
    if bk == "profile":
        return j(str(v.get("section", "")).replace("_", " ").capitalize(), v.get("text", ""))
    return ", ".join(f"{k}: {x}" for k, x in v.items() if k != "ref" and x not in (None, "", [], {}))
