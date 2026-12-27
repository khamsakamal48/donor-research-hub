"""The one-page summary of the salaried method, shown on the dashboard. The figures are read from the rules version it is
shown for and the example is calculated with those rules, so the page cannot disagree with the calculation."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from donor_engine import compute

from .explain import explain
from .facts import assemble

# Proposed, not used by any calculation: how to turn first-year pay into a normal year's. If it is approved it needs a new
# rules version and engine code; it is kept out of the ruleset until then so that nothing can apply it by accident.
GRANT_YEARS = 4


def normal_year(base: Decimal, first_year_stock: Decimal, first_year_share: Decimal) -> Decimal:
    return base + first_year_stock / first_year_share / GRANT_YEARS


def _pct(x) -> str:
    return f"{Decimal(str(x)) * 100:.0f}%"


def _tiers(tiers, key, fmt) -> str:
    out, low = [], None
    for t in tiers:
        top = t[key]
        band = f"under {fmt(top)}" if low is None else f"over {fmt(low)}" if top is None else f"{fmt(low)} to {fmt(top)}"
        out.append(f"{_pct(t['rate'])} if pay is {band}")
        low = top
    return "; ".join(out)


def _growth(tiers) -> str:
    out, low = [], None
    for t in tiers:
        top = t["under_years"]
        when = f"under {top} years" if low is None else f"{low} years or more" if top is None else f"{low} to {int(top) - 1} years"
        out.append(f"× {float(t['multiplier']):g} for {when}")
        low = top
    return "; ".join(out)


EXAMPLE = [
    {"id": 1, "key": "fx.USD", "value": {"inr_per_unit": "90"}},
    {"id": 2, "key": "roles", "value": {"employer": "Example Inc", "title": "Vice President", "start_year": 2015, "end_year": 2021,
                                        "country": "United States",
                                        "annual_comp": {"amount": "420000", "currency": "USD"}, "comp_basis": "disclosed"}},
]


def _example(rs) -> list[list[str]]:
    res = compute(assemble(person_name="Example", as_of=date(2026, 1, 1), routes=["salaried"], facts=EXAMPLE,
                           source_status={}, required_sources=[]), rs)
    steps = {s["id"]: s for s in explain(res, EXAMPLE)}
    lines = steps["career.role1"]["lines"] + [x for x in steps["career"]["lines"] if x["node"] == "career.grown"]
    return [[x["label"], x["how"], x["value"]] for x in lines]


def _first_year(name, base, stock, extra) -> list[str]:
    n = normal_year(Decimal(base), Decimal(stock), Decimal("0.38"))
    return [name, f"${base + stock + extra:,}", f"${base:,} + ${stock:,} ÷ 38% ÷ {GRANT_YEARS}", f"${n:,.0f}"]


def method_notes(rs) -> list[dict]:
    v = rs.v
    tax, old = v("salaried.tax_factor"), v("salaried.old_role.years")
    approved = rs.status == "approved"
    return [{
        "id": "salaried",
        "title": "How a salaried net worth is estimated",
        "status": f"Approved, rules v{rs.version}" if approved else "Not approved yet",
        "approved": approved,
        "summary": ("The SOP has no method for employees: section 7.3 is a blank placeholder. The hub fills the gap with this "
                    "method, taken from the team's older research notes. "
                    + ("The Head of Donor Relations has approved it." if approved else
                       "Until the Head of Donor Relations approves it, treat every salaried figure as an estimate.")),
        "sections": [
            {"title": "The steps", "text": "For each job, one after the other:", "table": {
                "head": ["Step", "What the hub does"], "rows": [
                    ["1. Pay", "Takes one year's pay before tax: the published median for the job, or the average if there is no "
                               "median. A researcher accepts each figure. Converted to rupees at today's rate."],
                    ["2. Old jobs", f"Multiplies published pay by {float(v('salaried.old_role.factor')):g} if the job ended more than {old} years ago."],
                    ["3. Tax", f"Keeps {_pct(tax['IN'])} in India and {_pct(tax['INTL'])} abroad."],
                    ["4. Savings, India", _tiers(v("salaried.savings_rate.IN"), "upto_inr_cr", lambda x: f"₹{float(x):g} Cr") + "."],
                    ["4. Savings, abroad", _tiers(v("salaried.savings_rate.INTL"), "upto_usd", lambda x: f"${int(x):,}") + "."],
                    ["5. Years", "Multiplies by the years in the job."],
                    ["6. Growth", "Adds up all jobs, then multiplies by career length: " + _growth(v("salaried.growth_multiplier")) + "."],
                ]},
             "after": f"Close to a savings limit (within {_pct(v('salaried.savings_rate.blend_margin'))}), the two rates are blended. "
                      "Jobs with no pay figure are left out, which makes the net worth too low."},
            {"title": "Example", "text": "A made-up vice president in the United States, 2015 to 2021, paid $420,000 a year:",
             "table": {"head": ["", "Working", "Result"], "rows": _example(rs)}},
            {"id": "first-year", "title": "First-year pay: proposed rule", "tag": "Proposed, not used in any calculation yet",
             "text": ("Some published figures cover only the first year. They include sign-on money and extra stock, but the hub "
                      "counts them for every year, so the net worth comes out too high.\n\n"
                      f"**Normal year = base salary + (first-year stock ÷ share of the grant paid in year one ÷ {GRANT_YEARS})**\n\n"
                      f"- The stock is spread evenly over a {GRANT_YEARS}-year grant.\n"
                      "- Sign-on money is left out. If the page gives bonus and sign-on as one figure, both are left out.\n"
                      "- If the page does not say how the stock is paid out, the figure is not used."),
             "table": {"head": ["Google, Levels.fyi", "First-year pay", "Working", "Normal year"], "rows": [
                 _first_year("Level L9", 404769, 1460462, 168000), _first_year("Level L7", 328800, 595000, 103750)]},
             "after": ("Read on 27 December 2026; Google pays out 38% of the stock in year one. The rule leaves out stock granted "
                       "in later years, so it may be a little low.\n\n"
                       "**Until this is decided:** correct the pay to a normal year if a source gives one. Otherwise reject it.")},
            {"title": "What the Head of Donor Relations needs to decide", "text": (
                "1. Is the first-year pay rule right?\n"
                "2. Are the tax, savings and growth figures above right?\n"
                f"3. Is it right to lower pay for jobs that ended more than {old} years ago?\n"
                "4. Can the average be used when there is no median?"),
             "after": "A change to a figure becomes a new rules version, which the Head of Donor Relations approves on the Methodology "
                      "page. The first-year rule also has to be built into the calculation first. Past results keep the rules they used."},
        ],
    }]
