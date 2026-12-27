"""HNI net-worth research process, v1.2 (Lead Donor Research SOP v1.0 + ruleset v1.0).

This package is the whole research process as one block: stages shown on the dashboard, sources, facts,
routes, bands, the rules engine (donor_engine) and the brief. The hub loads it through `PROCESS`; replace or
version it without touching the hub (see process-sdk/research_process/contract.py)."""
from __future__ import annotations

from dataclasses import replace

from donor_engine import Ruleset, compute
from donor_engine.ruleset import RULESET_DIR
from research_process import (CalcInput, ExampleCase, ResearchProcess, ResultClass, Route, RuleTags, Stage,
                              SummaryField)

from . import brief
from .blanks import PAY_LOOKUP
from .explain import explain
from .facts import FACT_KEYS, FIRST_YEAR, assemble, compare, fact_name, summarize
from .method import method_notes
from .record import CRM, updates
from .sources import SOURCES, SOURCES_V1_0, SOURCES_V1_1

# 1.1: Claude checks the sources in a browser, in two stages; Tofler added
# 1.2: Salesforce replaces Raiser's Edge and AlmaBase; Live Alumni is read on its own website
VERSION = "1.2"

STAGES = (
    Stage("person", "Alum", "person", "Who is being researched and why they are in the pipeline"),
    Stage("sources", "Sources checked", "sources",
          "Every source the SOP asks for: checked, nothing found, needs login, or failed (with retry)"),
    Stage("data", "Data found", "facts", "Facts read from each source, each with its quote; a researcher checks those that can change the result"),
    Stage("source_use", "What each source gave", "source_summary",
          "For each source: what was taken from it and which calculation steps used it"),
    Stage("career", "Career earnings", "calc", "Salaried, partner, listed-executive and academic accumulation (SOP §7.2)",
          routes=("salaried", "partner", "listed_exec", "academic")),
    Stage("founder", "Founder equity", "calc", "Founder stakes, types A–D (SOP §7.3)", routes=("founder",)),
    Stage("investor", "Fund carry and investing", "calc", "Carried interest and personal investing (Annexures 1–3)",
          routes=("investor",)),
    Stage("holdings", "Holdings and other assets", "calc", "Listed shareholdings and other financial assets"),
    Stage("combine", "Combining the estimates", "calc",
          "Primary estimate, Hurun override, heuristic bands and the independent cross-check (SOP §8)"),
    Stage("result", "Net worth and band", "result", "Banded figure, band, liquidity, confidence and gift capacity"),
)
GROUP_STAGE = {"sources": "sources", "career": "career", "founder": "founder", "investor": "investor",
               "holdings": "holdings", "heuristics": "combine", "estimate": "combine", "crosscheck": "combine",
               "result": "result", "signals": "result"}

ROUTES = (
    Route("founder", "Founder", "Founder, owner or promoter of a company"),
    Route("investor", "Investor", "Angel, VC, PE or hedge-fund investor (carried interest or personal capital)"),
    Route("listed_exec", "Listed-company executive", "Senior executive of a listed company (disclosed pay)"),
    Route("partner", "Partner", "Partner at a consulting firm or investment bank"),
    Route("salaried", "Salaried", "Salaried professional"),
    Route("academic", "Academic", "Professor or researcher"),
)

RESULT_CLASSES = (
    ResultClass("A", "Band A", "₹216 Cr and above", "top"),
    ResultClass("B", "Band B", "₹100–215 Cr", "high"),
    ResultClass("C", "Band C", "₹36–99 Cr", "mid"),
    ResultClass("CoW", "Corridors of Wealth", "Below ₹36 Cr, on a path to a band", "watch"),
    ResultClass("Unidentified – High Potential", "Unidentified – High Potential",
                "Estimates disagree by more than 3×; not banded until resolved", "watch"),
    ResultClass("Below Band C", "Below Band C", "Below ₹36 Cr with no path to a band", "none"),
)

SUMMARY_FIELDS = (
    SummaryField("net_worth_cr", "Net worth", "crore", primary=True),
    SummaryField("band", "Band", "class"),
    SummaryField("ask_band", "Band to ask on", "class",
                 note="Close to the line between two bands, the lower one is used for the ask."),
    SummaryField("confidence", "Confidence"),
    SummaryField("liquidity", "Liquidity", note="How easily the money can be turned into cash. Paper means most of it is in shares that are hard to sell."),
    SummaryField("capacity_cr", "5-year gift capacity", "crore",
                 note="A share of the net worth, smaller when most of it is on paper. A ceiling, not an amount to ask for."),
)

EXTRACTION_GUIDANCE_V1_1 = """\
- Money: `amount` in absolute units of the stated currency (₹2.5 crore → 25000000 INR; $1.2M → 1200000 USD), \
`currency` as an ISO code. Percentages as fractions (12% → 0.12). Years as integers.
- If the evidence gives a range, propose the range's median only when the evidence itself is a pay-benchmark page, \
and say so in the note.
- Immovable property (flats, land, houses) is an asset_signals fact, never other_assets.
- Use the `profile` key for information the brief needs but the calculation does not: education, IITB \
relationship (giving, events, awards), philanthropy, board seats, media. Its value is \
{"section": "<professional|education|iitb_relationship|philanthropy|media|company>", "text": "..."}."""
EXTRACTION_GUIDANCE = EXTRACTION_GUIDANCE_V1_1 + """
- Salesforce: a note dated "date unknown" was moved from the old system. Say that its date is unknown and never call \
it recent. "Registered" for an event does not mean attended. A net worth typed in by staff is not a fact: leave it out. \
Repeat anything under `to_check` in the note of the facts it touches.
- Live Alumni's salary range is modelled, not actual pay: say so in the note if you use it.
- Jobs: propose every job that has a start year as `roles`, past ones too, each position at a company on its own. Only a \
job with no year at all goes under `profile`. If the page does not name the country, use the country of the jobs next to \
it or of the person, and say so in the note: this is the one gap you may fill. Board, trustee and volunteer posts at \
non-profits, and alumni association posts, go under `profile`, never `roles`, unless the page states their pay.
- A pay-benchmark page (Levels.fyi, Glassdoor, AmbitionBox) describes a job, not a person, so it never names the alum: \
identity_match is confirmed when its company fits one of the jobs that stand for them, otherwise unclear. Propose only `pay` \
from it, one fact for each of those jobs it gives a figure for, with that job's employer and start year. Take the total yearly \
pay for the level and country that fit the job best. Use the median; if the page has none for that level, its average, and set \
`measure` to match. If it only gives a range, propose nothing. In `covers` name the title, level and country of the figure, and \
in the note say how sure the match of level is; set level_unsure to true when the page's level or kind of role (such as an engineer \
level for a director) may not be theirs. Take a normal year's pay before first-year pay, and set first_year to true when the \
figure includes sign-on pay or first-year stock. comp_basis is current_published unless the page is about those years.
- A company report that states what this person was paid (such as Rule 5(2)) also gives `pay`, with measure and comp_basis \
disclosed. Never repeat a job under `roles` only to add its pay."""

ROUTE_GUIDANCE = ("First match wins, but a person who genuinely holds two roles gets both, which are summed "
                  "(SOP §15.2).")


def _ruleset_files() -> list[str]:
    return [f.read_text() for f in sorted(RULESET_DIR.glob("v*.yaml"))]


def calculate(ci: CalcInput) -> dict:
    f = assemble(person_name=ci.person_name, as_of=ci.as_of, routes=ci.routes, facts=ci.facts,
                 source_status=ci.source_status, required_sources=ci.required_sources)
    res = compute(f, Ruleset.from_text(ci.ruleset_text))
    for n in res["nodes"]:
        n["stage"] = GROUP_STAGE.get(n["group"], "combine")
    # the contract's generic names, alongside the engine's own
    res["classification"] = res["band"]
    res["headline_value"] = res["net_worth_cr"]
    res["headline_unit"] = "crore"
    # which graph node explains each summary field (the dashboard opens it when the figure is clicked)
    ids = {n["id"]: n for n in res["nodes"]}
    band = ids.get("result.band")
    figure = band["inputs"][0] if band and band["inputs"] and res["net_worth_cr"] is not None else None
    _pay_notes(res, ci.facts)
    res["explains"] = {k: v for k, v in {
        "net_worth_cr": figure, "band": "result.band", "ask_band": "result.band", "confidence": "result.confidence",
        "liquidity": "result.liquidity", "capacity_cr": "result.capacity"}.items() if v in ids}
    return res


def _pay_notes(res: dict, facts: list[dict]) -> None:
    """Say in plain words what the salary model could not count, and how firm its figure is."""
    by_ref = {f"fact:{f['id']}": f for f in facts}
    left_out = []
    for n in res["nodes"]:
        used = [by_ref[e] for e in n["evidence"] if e in by_ref]
        if n["id"].startswith("career.role") and n["kind"] == "missing":
            left_out += [{"fact_id": f["id"], **{k: f["value"].get(k) for k in
                          ("employer", "title", "start_year", "end_year", "country")}} for f in used if f["key"] == "roles"]
        for f in used:
            if f["key"] == "pay" and f["value"]["measure"] != "disclosed":
                n["notes"] = [*n["notes"], f"Estimate: the {f['value']['measure']} published for {f['value'].get('covers') or 'similar work'}, standing in for this job's pay."
                              if f["value"].get("proxy") else f"Estimate: the {f['value']['measure']} published for this job, not their actual pay."]
                if f["value"].get("first_year"):
                    n["notes"] = [*n["notes"], FIRST_YEAR]
    high = [f["value"]["employer"] for f in facts if f["key"] == "pay" and f["value"].get("first_year")
            and any(f"fact:{f['id']}" in n["evidence"] for n in res["nodes"])]
    if high:
        res["flags"].append({"severity": "gap", "node": None, "text":
                             f"The pay used for {', '.join(high)} is first-year pay, with sign-on money or extra stock, but is "
                             "counted for every year there. The net worth is probably too high."})
    left_out.sort(key=lambda r: (-(r["end_year"] or 9999), -r["start_year"]))
    res["jobs_without_pay"] = left_out
    none = res["band"] == "Insufficient data"
    if left_out:            # one line instead of one warning per job
        names = ", ".join(dict.fromkeys(r["employer"] for r in left_out))
        one = len(left_out) == 1
        res["flags"] = [f for f in res["flags"] if not str(f["node"] or "").startswith("career.role")
                        and not (none and f["text"].startswith("No figure"))]
        res["flags"].append({"severity": "gap", "node": None, "about": "pay", "text":
                             f"No pay figure for {'1 job' if one else f'{len(left_out)} jobs'} ({names}), so "
                             + ("there is no net worth yet. If no pay can be found, SOP §7.3 says to ask the Batch Leader." if none
                                else f"{'it is' if one else 'they are'} left out and the net worth is too low.")})
    res["incomplete"] = ("Pay needed" if left_out else "More data needed") if none else None
    rules = [r for r in res["proposed_rules_used"] if r.startswith(("salaried.", "partner."))]
    res["headline_note"] = ("Estimate, method not approved" if rules and res["net_worth_cr"] is not None
                            and res["basis"] == "primary" and res["ruleset"]["status"] != "approved" else None)


def _example(name, routes, facts, expect=None):
    return ExampleCase(name, tuple(routes), tuple(facts), expect)


EXAMPLES = (
    _example("salaried US VP", ["salaried"], [
        ("fx.USD", {"inr_per_unit": "84"}),
        ("roles", {"employer": "Acme", "title": "VP", "start_year": 2015, "end_year": 2021, "country": "United States",
                   "annual_comp": {"amount": "420000", "currency": "USD"}}),
        ("profile", {"section": "education", "text": "B.Tech 2008"}),
    ], "Below Band C"),
    _example("unicorn founder", ["founder"], [
        ("fx.USD", {"inr_per_unit": "84"}),
        ("founder_stakes", {"company": "Unicorn", "type": "B", "stake_pct": "0.12",
                            "valuation": {"amount": "1500000000", "currency": "USD"}, "valuation_date": "2026-06-01"}),
    ], "A"),
    _example("fund partner", ["investor"], [
        ("fx.USD", {"inr_per_unit": "84"}),
        ("investor.funds", {"name": "Fund II", "size": {"amount": "200000000", "currency": "USD"}, "irr": "0.26",
                            "vintage_year": 2012, "seniority_rank": 1}),
        ("investor", {"personal_capacity_later_stage": False}),
    ]),
    _example("pay from a benchmark page", ["salaried"], [
        ("fx.USD", {"inr_per_unit": "84"}),
        ("roles", {"employer": "Acme Inc", "title": "VP", "start_year": 2015, "end_year": 2021, "country": "United States"}),
        ("pay", {"employer": "Acme", "job_start_year": 2015, "annual_pay": {"amount": "420000", "currency": "USD"},
                 "measure": "average", "covers": "VP, United States"}),
    ], "Below Band C"),
)

PROCESS = ResearchProcess(
    id="hni-networth", version=VERSION, label="HNI net-worth research",
    description="Lead Donor Research SOP v1.0: identify the alum, check every required source, estimate liquid "
                "net worth by route, cross-check, and recommend a band for the Head of Donor Relations.",
    stages=STAGES, sources=SOURCES, fact_keys=FACT_KEYS, routes=ROUTES, result_classes=RESULT_CLASSES,
    summary_fields=SUMMARY_FIELDS,
    rule_tags=RuleTags(approved=("SOP",), proposed=("PROPOSED",), open_question=("SOP-GAP",)),
    extraction_guidance=EXTRACTION_GUIDANCE, route_guidance=ROUTE_GUIDANCE,
    calculate=calculate, load_ruleset=Ruleset.from_text, ruleset_files=_ruleset_files,
    render_brief=brief.render, summarize_fact=summarize, examples=EXAMPLES, compare_facts=compare, fact_name=fact_name,
    record_source=CRM, record_updates=updates, explain=explain, method_notes=method_notes,
    lookup=PAY_LOOKUP,
)

# Research made under older versions stays viewable and recalculable. The calculation is the same in all of them.
PROCESS_V1_1 = replace(PROCESS, version="1.1", sources=SOURCES_V1_1, extraction_guidance=EXTRACTION_GUIDANCE_V1_1)
PROCESS_V1_0 = replace(PROCESS_V1_1, version="1.0", sources=SOURCES_V1_0)
PROCESSES = (PROCESS, PROCESS_V1_1, PROCESS_V1_0)
