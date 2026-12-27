"""Jobs without pay: why each one is blank, what Claude may suggest for it, and what counting it does to the total."""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from research_process import Lookup

from .facts import SIDE_JOB, pay_for, same_name

SEARCHED_YEARS = 15        # the pay search covers the main jobs of this many years (collectors/agent/prompts.py)
_ORDER = {"disclosed": 0, "median": 1, "average": 2}


def blanks(result: dict, facts: list[dict], year: int, searched: bool) -> list[dict]:
    """Each job the calculation left out, with the reason in plain words. facts: {id, key, value, status, decided_by}."""
    pays = [f for f in facts if f["key"] == "pay" and not f.get("validation_error")]
    roles = [f["value"] for f in facts if f["key"] == "roles" and f["status"] in ("confirmed", "corrected")]
    rates = {f["key"].split(".", 1)[1].upper() for f in facts if f["key"].startswith("fx.") and f["status"] in ("confirmed", "corrected")}
    optional = " Optional." if result.get("net_worth_cr") is not None else ""       # with no pay at all, one is needed
    out = []
    for j in result.get("jobs_without_pay") or []:
        mine = [f for f in pays if fit(f["value"], j, roles)]
        kept = [f["value"] for f in pays if f["status"] in ("confirmed", "corrected")]
        waiting = [f for f in mine if f["status"] == "proposed"]
        thrown = [f for f in mine if f["status"] == "rejected" and f["decided_by"] not in (None, "automatic")]
        row = {**j, "needs": "pay", "suggested_fact_id": waiting[-1]["id"] if waiting else None}
        counted = pay_for({"employer": j["employer"], "start_year": j["start_year"]}, roles, kept)
        currency = counted and counted["annual_pay"]["currency"].upper()
        if counted and currency != "INR" and currency not in rates:
            row |= {"needs": "rate", "currency": currency, "why": f"Its pay is in {currency}, and there is no exchange rate for {currency} here, so it is not "
                                            f"counted. Add a rate for {currency} under Facts, or correct the pay to rupees."}
        elif counted:
            row |= {"needs": "recalculate", "why": "Pay added. Press Recalculate to count it."}
        elif waiting:
            row["why"] = "Claude suggests a figure."
        elif thrown:
            row["why"] = "The figure Claude found was rejected."
        elif SIDE_JOB.search(j["title"] or ""):
            row["why"] = "Teaching or advisory role, so it was not searched." + optional
        elif j["end_year"] and year - j["end_year"] > SEARCHED_YEARS:
            row["why"] = f"Ended more than {SEARCHED_YEARS} years ago, so it was not searched." + optional
        elif searched:
            row["why"] = "The research searched for it and found no published figure." + optional
        else:
            row["why"] = "Pay was not searched in this research." + optional
        out.append(row)
    return out


def fit(found: Any, job: Any, jobs: list[dict] | None = None) -> dict | None:
    """The pay figure if it is for this very job; None if it is for another, or if they had several there and it does not say which."""
    if not isinstance(found, dict) or same_name(found.get("employer")) != same_name(job["employer"]):
        return None
    if found.get("job_start_year") not in (None, job["start_year"]):
        return None
    if jobs and found.get("job_start_year") is None and sum(same_name(r["employer"]) == same_name(job["employer"]) for r in jobs) > 1:
        return None
    return {**found, "job_start_year": job["start_year"]}


def better(v: dict) -> tuple:
    return (bool(v.get("proxy")), _ORDER.get(v.get("measure"), 9), bool(v.get("first_year")), bool(v.get("level_unsure")))


def same(a: dict, b: dict) -> bool:
    x, y = a["annual_pay"], b["annual_pay"]
    return Decimal(str(x["amount"])) == Decimal(str(y["amount"])) and x["currency"] == y["currency"]


def _growth(result: dict) -> tuple[Decimal, str, str] | None:
    """(savings, multiplier, years) of the growth step."""
    n = {x["id"]: x for x in result.get("nodes", [])}
    if "career.grown" not in n:
        return None
    m = re.search(r"× ([\d.]+) \(([\d.]+)-year career\)", n["career.grown"]["working"] or "")
    return (Decimal(str(n["career.savings"]["value"])), *(x.removesuffix(".0") for x in m.groups())) if m else None


def why_moved(before: dict, after: dict) -> str | None:
    a, b = _growth(before), _growth(after)
    if not a or not b or Decimal(a[1]) == Decimal(b[1]):
        return None
    extra = b[0] * (Decimal(b[1]) - Decimal(a[1]))
    return (f"₹{extra:,.2f} Cr of the change comes from the growth step, not from this job's pay: the counted career goes from {a[2]} to "
            f"{b[2]} years, and for a longer career the method multiplies all savings by {b[1]} instead of {a[1]}.")


def reading(instruction: str) -> str:
    return ("The researcher asked for this figure, in their own words. It goes before the guidance on pay-benchmark pages:\n"
            f"<instruction>\n{instruction}\n</instruction>\n"
            "If they asked for the pay of similar work (a sector, a similar company, an average for the title or for those years), the page "
            "need not name the job's company. When it gives the median or average they asked for, identity_match is confirmed, and you "
            "propose one `pay` fact with this job's employer and start year, proxy true, and in `covers` what the figure is really for: the kind "
            "of work, the country and the year. comp_basis is era_published when the figure is from about the years of the job. The figure must "
            "stand on the page: never work one out. When the page is about the job's own company, proxy is false.")


PAY_LOOKUP = Lookup(about="roles", finds="pay", source="comp_benchmarks", blanks=blanks, fit=fit, better=better, same=same,
                    why_moved=why_moved,
                    stand_in=lambda v: bool(v.get("proxy")), reading=reading)
