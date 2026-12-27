"""Route 3: investor (angel / VC / PE / hedge). SOP Annexures 1–3."""
from __future__ import annotations

from decimal import Decimal

from ..context import Ctx
from ..graph import Node, fmt_cr, fmt_money, fmt_pct

GROUP = "investor"


def investor(ctx: Ctx) -> str | None:
    g, rs = ctx.g, ctx.rs
    inv = ctx.facts.investor
    if inv is None or not inv.funds:
        if inv is None or not inv.personal_capacity_later_stage:
            ctx.missing.append("fund economics (size, IRR, vintage) for investor route")
            g.add(Node("investor.missing", "missing", "No fund economics confirmed", GROUP, unit="text",
                       display="Investor route selected but no fund size / IRR confirmed"))
        return None

    hurdle = rs.v("investor.hurdle")
    share = rs.v("investor.carry_share")
    realised_after = rs.v("investor.carry_realised_after_years")
    chosen: list[str] = []
    for i, f in enumerate(sorted(inv.funds, key=lambda f: (f.vintage_year, f.name)), 1):
        nid = f"investor.fund{i}"
        ev = ctx.refs(f, f.size) + ctx.fx_ref(f.size.currency)
        size_cr = ctx.to_cr(f.size)
        g.add(Node(f"{nid}.size", "input", f"{f.name} (vintage {f.vintage_year})", GROUP, value=size_cr,
                   display=f"{fmt_money(f.size.amount, f.size.currency)}, IRR {fmt_pct(f.irr)}",
                   working=f"{ctx.money_working(f.size)} = {fmt_cr(size_cr)}", evidence=ev))
        fee = size_cr * rs.v("investor.management_fee")
        g.add(Node(f"{nid}.fee", "info", "Management fees (context only)", GROUP, value=fee,
                   formula="2% × fund value", working=f"{fmt_cr(size_cr)} × 2% = {fmt_cr(fee)}",
                   inputs=[f"{nid}.size"], rules=["investor.management_fee"],
                   notes=["Fund-level fee income; not added to the partner's net worth."]))
        excess = max(f.irr - hurdle, Decimal(0))
        pool = size_cr * excess
        g.add(Node(f"{nid}.carry_pool", "calc", "Carry pool", GROUP, value=pool,
                   formula="(IRR − 8%) × fund value",
                   working=f"({fmt_pct(f.irr)} − {fmt_pct(hurdle)}) × {fmt_cr(size_cr)} = {fmt_cr(pool)}",
                   inputs=[f"{nid}.size"], rules=["investor.hurdle"]))
        a = pool
        b = pool * share
        g.add(Node(f"{nid}.reading_example", "calc", "Reading 1: SOP worked example (whole pool)", GROUP, value=a,
                   formula="carry pool, no 20% step", working=f"{fmt_cr(a)}",
                   inputs=[f"{nid}.carry_pool"], rules=["investor.carry_reading"]))
        g.add(Node(f"{nid}.reading_formula", "calc", "Reading 2: SOP formula (20% of carry)", GROUP, value=b,
                   formula="carry pool × 20%", working=f"{fmt_cr(pool)} × {fmt_pct(share)} = {fmt_cr(b)}",
                   inputs=[f"{nid}.carry_pool"], rules=["investor.carry_share", "investor.carry_reading"]))
        pick = min(a, b) if rs.v("investor.carry_reading")["for_band"] == "conservative" else max(a, b)
        if f.carry_realised is not None:
            realised, why = f.carry_realised, "confirmed"
        else:
            realised = ctx.year - f.vintage_year >= realised_after
            why = f"vintage {ctx.year - f.vintage_year} yrs old"
        g.add(Node(f"{nid}.carry", "calc", f"Carry banded, {f.name}", GROUP, value=pick,
                   formula="conservative of the two readings (SOP-GAP, pending Head of DR)",
                   working=f"min({fmt_cr(a)}, {fmt_cr(b)}) = {fmt_cr(pick)}; {'paid out' if realised else 'unrealised'} ({why})",
                   inputs=[f"{nid}.reading_example", f"{nid}.reading_formula"],
                   rules=["investor.carry_reading", "investor.carry_realised_after_years"],
                   liquidity="SEMI" if realised else "PAPER"))
        ctx.flag("sop_gap", f"{f.name}: SOP Annexure 3 gives {fmt_cr(a)} (worked example) vs {fmt_cr(b)} (stated 20% formula). Banded on the lower until the Head of Donor Relations rules.", f"{nid}.carry")
        chosen.append(f"{nid}.carry")

    total = sum((g.value(c) for c in chosen), Decimal(0))
    g.add(Node("investor.component", "result", "Investor carry (floor across funds)", GROUP, value=total,
               formula="Σ carry across fund vintages", working=" + ".join(fmt_cr(g.value(c)) for c in chosen) + f" = {fmt_cr(total)}",
               inputs=chosen, notes=["Carry from the funds confirmed so far is a floor, not the partner's whole wealth (methodology Route 3)."]))
    return "investor.component"
