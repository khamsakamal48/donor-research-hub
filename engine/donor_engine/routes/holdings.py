"""Listed shareholdings and other confirmed financial assets. Financial wealth, so banded — unlike
immovable property, which only appears as an asset signal (SOP §7.1)."""
from __future__ import annotations

from decimal import Decimal

from ..context import Ctx, MissingInput
from ..graph import Node, fmt_cr

GROUP = "holdings"


def holdings(ctx: Ctx) -> str | None:
    g = ctx.g
    parts: list[str] = []
    for i, h in enumerate(ctx.facts.listed_holdings, 1):
        try:
            price = ctx.to_cr(h.price)
        except MissingInput as e:
            ctx.missing.append(e.what)
            continue
        v = h.shares * price
        g.add(Node(f"holdings.listed{i}", "calc", f"Listed shares, {h.company}", GROUP, value=v,
                   formula="shares × price", working=f"{h.shares:,} × {ctx.money_working(h.price)} = {fmt_cr(v)}",
                   evidence=ctx.refs(h, h.price) + ctx.fx_ref(h.price.currency), liquidity="LIQUID",
                   notes=["Holdings under 1% are not disclosed in India, so this is a floor (methodology Route 5)."]))
        parts.append(f"holdings.listed{i}")
    for i, a in enumerate(ctx.facts.other_assets, 1):
        try:
            v = ctx.to_cr(a.value)
        except MissingInput as e:
            ctx.missing.append(e.what)
            continue
        g.add(Node(f"holdings.other{i}", "input", a.label, GROUP, value=v, working=f"{ctx.money_working(a.value)} = {fmt_cr(v)}",
                   evidence=ctx.refs(a, a.value) + ctx.fx_ref(a.value.currency), liquidity=a.liquidity))
        parts.append(f"holdings.other{i}")
    if not parts:
        return None
    total = sum((g.value(p) for p in parts), Decimal(0))
    g.add(Node("holdings.component", "result", "Listed holdings and other financial assets", GROUP, value=total,
               formula="Σ holdings", working=" + ".join(fmt_cr(g.value(p)) for p in parts) + f" = {fmt_cr(total)}",
               inputs=parts))
    return "holdings.component"
