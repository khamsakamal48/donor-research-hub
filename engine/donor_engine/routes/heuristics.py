"""SOP §8.2 band heuristics. These give a *typical band* without a figure. They never raise a numeric
band silently: when a heuristic band is above the calculated band, the result flags it for the Head
of Donor Relations; when no figure exists at all, the heuristic band is recommended at Low confidence."""
from __future__ import annotations

from ..context import Ctx
from ..graph import Node, fmt_money, fmt_pct

GROUP = "heuristics"


def heuristics(ctx: Ctx) -> list[tuple[str, str]]:
    """Returns [(band, node_id)]."""
    g, rs, f = ctx.g, ctx.rs, ctx.facts
    out: list[tuple[str, str]] = []

    if "investor" in f.routes and f.investor:
        if f.investor.personal_capacity_later_stage:
            band = rs.v("investor.personal_capacity")
            nid = g.add(Node("heur.personal_capacity", "heuristic", "Personal-capacity later-stage investor", GROUP,
                             unit="band", display=f"Typically Band {band}",
                             working="; ".join(f.investor.personal_capacity_indicators) or "indicators confirmed by researcher",
                             rules=["investor.personal_capacity"], evidence=ctx.refs(f.investor)))
            out.append((band, nid))
        lead = rs.v("investor.fund_leadership")
        for i, fund in enumerate(sorted(f.investor.funds, key=lambda x: (x.vintage_year, x.name)), 1):
            try:
                usd = ctx.to_usd(fund.size)
            except Exception:
                continue
            for band in ("A", "B"):
                t = lead[band]
                if (usd >= t["min_fund_usd"] and fund.irr >= t["min_irr"] and fund.seniority_rank is not None
                        and fund.seniority_rank <= t["max_rank"]):
                    nid = g.add(Node(f"heur.fund_leadership{i}", "heuristic", f"Fund leadership, {fund.name}", GROUP,
                                     unit="band", display=f"Typically Band {band}",
                                     working=f"fund {fmt_money(usd, 'USD')} ≥ {fmt_money(t['min_fund_usd'], 'USD')}, IRR {fmt_pct(fund.irr)} ≥ {fmt_pct(t['min_irr'])}, rank {fund.seniority_rank} ≤ {t['max_rank']}",
                                     rules=["investor.fund_leadership"], evidence=ctx.refs(fund)))
                    out.append((band, nid))
                    break

    if "partner" in f.routes and f.partner and f.partner.firm_class == "mbb":
        t = rs.v("partner.mbb_band_a")
        p = f.partner
        ok = p.tenure_years >= t["tenure_years"] and p.senior_partner_years >= t["senior_partner_years"] and (
            p.on_firm_website or not t["on_website"])
        if ok:
            nid = g.add(Node("heur.mbb_partner", "heuristic", "MBB senior partner", GROUP, unit="band",
                             display="Typically Band A",
                             working=f"{p.tenure_years} yrs tenure, {p.senior_partner_years} yrs senior partner, on firm website",
                             rules=["partner.mbb_band_a"], evidence=ctx.refs(p)))
            out.append(("A", nid))

    if "listed_exec" in f.routes:
        t = rs.v("listed_exec.high_earner")
        current = [r for r in f.roles if r.end_year is None and r.annual_comp is not None and r.comp_basis == "disclosed"]
        for r in current:
            try:
                usd, inr = ctx.to_usd(r.annual_comp), ctx.to_cr(r.annual_comp) * 10_000_000
            except Exception:
                continue
            if usd >= t["min_usd"] or inr >= t["min_inr"]:
                nid = g.add(Node("heur.high_earner", "heuristic", f"High earner, {r.employer}", GROUP, unit="band",
                                 display="Typically Band A",
                                 working=f"disclosed pay {fmt_money(r.annual_comp.amount, r.annual_comp.currency)}/yr ≥ $2M or ₹16 Cr",
                                 rules=["listed_exec.high_earner"], evidence=ctx.refs(r, r.annual_comp)))
                out.append(("A", nid))
                break
    return out
