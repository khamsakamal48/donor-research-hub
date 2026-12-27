"""The research sources: who collects each one, when it is required, and the fields a researcher
pastes when the collector cannot reach it. Mirrors donor-research/references/data-sources.md."""
from __future__ import annotations

from dataclasses import replace

from research_process import Source

# As checked by process v1.0 (kept so research made under it can still be recalculated).
SOURCES_V1_0: tuple[Source, ...] = (
    Source("raisers_edge", "Raiser's Edge", "onprem",
           "IITB relationship: batch, hostel, department, lifetime giving, causes, pledges, events, awards, same-batch donors",
           always_required=True, lane="internal",
           paste_fields=("RE ID", "Batch / Hostel / Dept", "Lifetime giving (INR)", "Latest giving year", "Causes",
                         "Pledge amount", "Opportunity status", "IITB awards", "Events attended (2023+)",
                         "Past discussions", "Same hostel/batch donors", "City / State / Country")),
    Source("live_alumni", "Live Alumni", "onprem",
           "Current role, career history, LiveAlumni rating and flags (CEO at large co, board, founder, PE/VC)",
           always_required=True, lane="internal",
           paste_fields=("Rating (and prior rating)", "Flags", "Current title / company", "Career history")),
    Source("almabase", "AlmaBase", "onprem", "Portal registration, events, chapter, mentor status", lane="internal"),
    Source("linkedin", "LinkedIn / Sales Navigator", "browser",
           "Identity check, employers, titles, tenure dates, location, education, board roles",
           always_required=True, browser_account="linkedin", lane="subscription",
           paste_fields=("Profile URL", "Current title / company / since", "Previous roles with dates", "Education",
                         "Location")),
    Source("pitchbook", "PitchBook", "browser",
           "Company valuation and date, funding rounds, investors, fund size / vintage / IRR, Fund Team seniority",
           required_for=frozenset({"founder", "investor"}), browser_account="pitchbook", lane="subscription",
           paste_fields=("Latest valuation + date", "Funding stage", "Total raised", "Founder/exec stake",
                         "Fund size / vintage / IRR", "Fund Team rank", "Valuation trend")),
    Source("tracxn", "Tracxn", "browser", "Startup profile, funding history, cap-table hints (India-focused)",
           required_for=frozenset({"founder"}), browser_account="tracxn", lane="subscription",
           paste_fields=("Profile summary", "Funding history", "Latest valuation + date")),
    Source("hurun", "Hurun lists", "web", "Published net worth (Global, India, Philanthropy lists)",
           always_required=True, lane="free"),
    Source("news", "Google / news", "web", "Interviews, funding, exits, awards, philanthropy, board seats",
           always_required=True, lane="free"),
    Source("sec_edgar", "SEC EDGAR", "web", "10-K / DEF 14A pay, Form 4 insider holdings",
           required_for=frozenset({"listed_exec"}), lane="free"),
    Source("india_filings", "Indian annual reports", "web", "Rule 5(2) remuneration statement, §197(12) ratio",
           required_for=frozenset({"listed_exec", "salaried"}), lane="free"),
    Source("shareholdings", "Trendlyne / screener", "web", "Listed shareholdings held in the person's name",
           required_for=frozenset({"founder", "listed_exec"}), lane="free"),
    Source("comp_benchmarks", "Levels.fyi / AmbitionBox / Glassdoor", "web",
           "Pay ranges by title, employer, country (median used)",
           required_for=frozenset({"salaried", "partner", "academic"}), lane="free"),
    Source("firm_website", "Firm website team pages", "web", "Partner seniority, board membership",
           required_for=frozenset({"partner"}), lane="free"),
    Source("myneta", "MyNeta affidavits", "web", "Declared assets of election candidates", lane="signals"),
    Source("property", "Zapkey property records", "web", "Property registrations (asset signal, never banded)",
           lane="signals"),
    Source("fx_rates", "FX rates (RBI reference)", "web", "Today's INR rate for USD / GBP / EUR / SGD",
           always_required=True, lane="free"),
)

# v1.1: Claude drives the browser. Stage 1 establishes who the person is and where they work; stage 2 fans out
# from that. Free web sources share two sessions, so a run costs fewer Claude tokens.
_V1_1 = {
    "raisers_edge": {"stage": 1}, "live_alumni": {"stage": 1}, "almabase": {"stage": 1},
    "linkedin": {"stage": 1, "collector": "agent"},
    "pitchbook": {"collector": "agent"}, "tracxn": {"collector": "agent"},
    **{s: {"collector": "agent", "agent_group": "web_person"}
       for s in ("news", "hurun", "firm_website", "myneta", "property")},
    **{s: {"collector": "agent", "agent_group": "web_company"}
       for s in ("india_filings", "shareholdings", "comp_benchmarks")},
}
_TOFLER = Source("tofler", "Tofler", "agent", "Indian company financials, directors, shareholding and charges",
                 required_for=frozenset({"founder"}), browser_account="tofler", lane="subscription",
                 paste_fields=("Company and CIN", "Revenue / profit / net worth and year", "Directors", "Shareholding"))


# v1.2: Raiser's Edge has been replaced by Salesforce, which also took in AlmaBase. Live Alumni is read on its website.
_SALESFORCE = Source(
    "salesforce", "Salesforce", "web",
    "IITB relationship: education, hostel, location, employment, giving by cause, pledges, opportunities, conversations, "
    "awards, events, chapter roles, same-batch donors",
    always_required=True, lane="internal", stage=1,
    paste_fields=("Salesforce account ID", "RE ID", "Batch / Hostel / Dept", "Employment history",
                  "Lifetime giving (INR)", "Latest gift", "Causes", "Pledges and what is outstanding",
                  "Open opportunities (stage, amount, next step)", "Notes and past discussions", "IITB awards",
                  "Events registered for", "Account owner (SPOC)", "Same hostel/batch donors", "City / State / Country"))
_LIVE_ALUMNI = Source(
    "live_alumni", "Live Alumni", "agent",
    "Current role, career history, Live Alumni rating and flags (CEO at large co, board, founder, PE/VC)",
    always_required=True, browser_account="live_alumni", lane="subscription", stage=1,
    paste_fields=("Rating (and prior rating)", "Flags", "Current title / company / since", "Career history",
                  "Company size and industry", "Modelled salary range (not actual pay)", "Location"))


def _v1_1() -> tuple[Source, ...]:
    out: list[Source] = []
    for s in SOURCES_V1_0:
        out.append(replace(s, **_V1_1.get(s.id, {})))
        if s.id == "tracxn":
            out.append(_TOFLER)
    return tuple(out)


SOURCES_V1_1 = _v1_1()
_TOLD = {"comp_benchmarks": {"told_about": "roles", "what": "What their jobs pay: the main ones of the last 15 years, "
                                                              "by title, level and country (median, or average if there is none)"},
         "india_filings": {"told_about": "roles"}}
SOURCES: tuple[Source, ...] = (_SALESFORCE, _LIVE_ALUMNI, *(replace(s, **_TOLD.get(s.id, {})) for s in SOURCES_V1_1
                                                            if s.id not in ("raisers_edge", "live_alumni", "almabase")))
BY_ID = {s.id: s for s in (*SOURCES_V1_1, *SOURCES)}      # every source ever used, for the briefs of older research
