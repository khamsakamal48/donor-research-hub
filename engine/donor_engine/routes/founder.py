"""Route 2: founder / owner / promoter. Types A–D per SOP §7.3."""
from __future__ import annotations

from decimal import Decimal

from ..context import Ctx, MissingInput
from ..facts import FounderStake
from ..graph import Node, fmt_cr, fmt_money, fmt_pct

GROUP = "founder"


def _months_between(a, b) -> int:
    return (b.year - a.year) * 12 + (b.month - a.month)


def _stake(ctx: Ctx, s: FounderStake, nid: str) -> tuple[Decimal, str, list[str]]:
    """Ownership fraction, with the SOP default used when the cap table is unknown."""
    if s.stake_pct is not None:
        return s.stake_pct, f"confirmed stake {fmt_pct(s.stake_pct)}", []
    if s.type == "B":
        d = ctx.rs.v("founder.unicorn_default_stake")
        ctx.flag("gap", f"{s.company}: stake unknown — SOP unicorn default {fmt_pct(d)} used.", nid)
        return d, f"stake unknown → unicorn co-founder default {fmt_pct(d)}", ["founder.unicorn_default_stake"]
    if s.type in ("C", "D") and s.n_cofounders:
        pool = ctx.rs.v("founder.growth_pool")["pool"] if s.type == "C" else Decimal(1)
        if s.type == "C":
            usd = ctx.to_usd(s.valuation) if s.valuation else Decimal(0)
            if usd < ctx.rs.v("founder.growth_pool")["min_valuation_usd"] or s.up_to_series_d is False:
                raise MissingInput(f"{s.company}: founder stake (valuation under $200M or past Series D, so the 40% pool rule does not apply)")
        st = pool / s.n_cofounders
        ctx.flag("gap", f"{s.company}: equity split unclear — equal split of {fmt_pct(pool)} across {s.n_cofounders} co-founders assumed.", nid)
        rules = ["founder.equal_split"] + (["founder.growth_pool"] if s.type == "C" else [])
        return st, f"{fmt_pct(pool)} pool ÷ {s.n_cofounders} co-founders = {fmt_pct(st)}", rules
    raise MissingInput(f"{s.company}: founder stake % (or number of co-founders)")


def _one(ctx: Ctx, s: FounderStake, i: int) -> str | None:
    g, rs = ctx.g, ctx.rs
    nid = f"founder.stake{i}"
    label = f"{s.company} (Type {s.type})"
    ev = ctx.refs(s, s.valuation, s.share_price, s.acquisition_amount)

    min_t = rs.v("founder.min_tenure_years")
    if s.left_company and s.tenure_years is not None and s.tenure_years < min_t:
        g.add(Node(f"{nid}.value", "calc", label, GROUP, value=Decimal(0),
                   formula="left before minimum tenure → sweat equity not encashable",
                   working=f"tenure {s.tenure_years} yrs < {min_t} yrs → ₹0", rules=["founder.min_tenure_years"],
                   evidence=ev, liquidity="PAPER"))
        return f"{nid}.value"

    if s.type == "A":
        if s.shares_held is None or s.share_price is None:
            raise MissingInput(f"{s.company}: shares held and share price")
        price_cr = ctx.to_cr(s.share_price)
        free = s.shares_held - s.pledged_shares
        v = free * price_cr
        g.add(Node(f"{nid}.value", "calc", label, GROUP, value=v,
                   formula="(shares held − pledged shares) × share price",
                   working=f"({s.shares_held:,} − {s.pledged_shares:,}) × {ctx.money_working(s.share_price)} = {fmt_cr(v)}",
                   rules=["founder.pledge_red_flag"], evidence=ev + ctx.fx_ref(s.share_price.currency), liquidity="LIQUID"))
        if s.shares_held and s.pledged_shares / s.shares_held > rs.v("founder.pledge_red_flag"):
            ctx.flag("red_flag", f"{s.company}: {fmt_pct(s.pledged_shares / s.shares_held)} of promoter holding is pledged.", f"{nid}.value")
        return f"{nid}.value"

    if s.type == "D":
        if s.acquisition_amount is None:
            yrs = (s.acquired_year or 0) - (s.incorporated_year or 0)
            if s.incorporated_year and s.acquired_year and yrs <= rs.v("founder.acquihire_years"):
                g.add(Node(f"{nid}.value", "calc", label, GROUP, value=Decimal(0),
                           formula="undisclosed acquisition ≤ 2 years after incorporation → likely acqui-hire",
                           working=f"acquired {yrs} yrs after founding, amount undisclosed → ₹0",
                           rules=["founder.acquihire_years"], evidence=ev, liquidity="LIQUID"))
                ctx.flag("red_flag", f"{s.company}: likely acqui-hire or distress sale.", f"{nid}.value")
                return f"{nid}.value"
            raise MissingInput(f"{s.company}: acquisition amount")
        stake, how, rules = _stake(ctx, s, nid)
        amt = ctx.to_cr(s.acquisition_amount)
        v = amt * stake
        g.add(Node(f"{nid}.value", "calc", label, GROUP, value=v, formula="acquisition amount × stake",
                   working=f"{ctx.money_working(s.acquisition_amount)} = {fmt_cr(amt)} × {fmt_pct(stake)} ({how}) = {fmt_cr(v)}",
                   rules=rules, evidence=ev + ctx.fx_ref(s.acquisition_amount.currency), liquidity="LIQUID"))
        if s.valuation_rose_after_acquisition:
            g[f"{nid}.value"].notes.append("Valuation rose after acquisition — positive signal (SOP §8.2).")
        return f"{nid}.value"

    # Types B and C: private stake
    if s.valuation is None:
        raise MissingInput(f"{s.company}: latest valuation")
    stake, how, rules = _stake(ctx, s, nid)
    val = ctx.to_cr(s.valuation)
    gross = val * stake * s.vested_fraction
    g.add(Node(f"{nid}.gross", "calc", f"{label}: stake value", GROUP, value=gross,
               formula="valuation × stake × vested fraction",
               working=f"{ctx.money_working(s.valuation)} = {fmt_cr(val)} × {fmt_pct(stake)} ({how}) × {s.vested_fraction} vested = {fmt_cr(gross)}",
               rules=rules, evidence=ev + ctx.fx_ref(s.valuation.currency)))
    disc = rs.v("founder.illiquidity_discount")
    stale = s.valuation_date is not None and _months_between(s.valuation_date, ctx.facts.as_of) > disc["stale_months"]
    if s.liquidity_event:
        d, why = Decimal(0), "liquidity event has occurred → no illiquidity discount"
    elif stale or s.heavy_liquidation_preference:
        d = disc["stale_or_preferenced"]
        why = "valuation over 24 months old" if stale else "heavy liquidation-preference stack"
    else:
        d, why = disc["standard"], "standard private-stake discount"
    v = gross * (1 - d)
    g.add(Node(f"{nid}.value", "calc", label, GROUP, value=v, formula="stake value × (1 − illiquidity discount)",
               working=f"{fmt_cr(gross)} × (1 − {fmt_pct(d)}) [{why}] = {fmt_cr(v)}",
               inputs=[f"{nid}.gross"], rules=["founder.illiquidity_discount"],
               liquidity="SEMI" if s.liquidity_event else "PAPER"))
    return f"{nid}.value"


def founder(ctx: Ctx) -> str | None:
    g = ctx.g
    parts: list[str] = []
    if not ctx.facts.founder_stakes:
        ctx.missing.append("founder stake (route is founder but no company confirmed)")
        g.add(Node("founder.missing", "missing", "No founder stake confirmed", GROUP, unit="text",
                   display="Founder route selected but no company/stake confirmed"))
        return None
    for i, s in enumerate(ctx.facts.founder_stakes, 1):
        try:
            n = _one(ctx, s, i)
            if n:
                parts.append(n)
        except MissingInput as e:
            ctx.missing.append(e.what)
            g.add(Node(f"founder.stake{i}.missing", "missing", f"{s.company} (Type {s.type})", GROUP, unit="text",
                       display=f"Missing: {e.what}", evidence=ctx.refs(s)))
            ctx.flag("gap", f"{e.what} not confirmed — stake excluded, estimate understated.", f"founder.stake{i}.missing")
    if not parts:
        return None
    total = sum((g.value(p) for p in parts), Decimal(0))
    g.add(Node("founder.component", "result", "Founder equity", GROUP, value=total, formula="Σ stake values",
               working=" + ".join(fmt_cr(g.value(p)) for p in parts) + f" = {fmt_cr(total)}", inputs=parts))
    return "founder.component"
