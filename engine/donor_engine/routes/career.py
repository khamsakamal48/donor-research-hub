"""Route 1 (salaried) career-savings model, also used by the partner, listed-executive and academic
routes for their salary years. Everything here is [PROPOSED]: the SOP leaves employee net worth as a
placeholder (§7.3, §18.1)."""
from __future__ import annotations

from decimal import Decimal

from ..context import Ctx, MissingInput
from ..facts import Money, Role
from ..graph import CRORE, Node, fmt_cr, fmt_money, fmt_pct, q

GROUP = "career"


def region_of(ctx: Ctx, country: str, node_id: str) -> tuple[str, str]:
    """(region, rule id that decided it)."""
    regions = ctx.rs.v("salaried.region.countries")
    c = country.strip().lower()
    for region, names in regions.items():
        if c in {n.lower() for n in names}:
            return region, "salaried.region.countries"
    default = ctx.rs.v("salaried.region.default")
    ctx.flag("gap", f"Country '{country}' is not in the ruleset's region list; {default} tables assumed.", node_id)
    return default, "salaried.region.default"


def tiered_rate(tiers: list[dict], x: Decimal, key: str, margin: Decimal) -> tuple[Decimal, str]:
    """Rate for income x from an ordered tier table, blending linearly within ±margin of a boundary."""
    for i, t in enumerate(tiers):
        upper = t[key]
        if upper is None or i + 1 >= len(tiers):
            continue
        lo, hi = upper * (1 - margin), upper * (1 + margin)
        if lo <= x <= hi:
            r0, r1 = t["rate"], tiers[i + 1]["rate"]
            frac = (x - lo) / (hi - lo)
            rate = r0 + (r1 - r0) * frac
            return rate, f"blended {fmt_pct(r0)}→{fmt_pct(r1)} near boundary {upper}: {fmt_pct(rate)}"
    for t in tiers:
        if t[key] is None or x < t[key]:
            return t["rate"], f"tier {'over top' if t[key] is None else 'under ' + str(t[key])}: {fmt_pct(t['rate'])}"
    raise AssertionError("tier table must end with an open tier")


def _gross(ctx: Ctx, role: Role, rid: str) -> tuple[Money, list[str], str]:
    """Annual gross pay for a role, imputing partner pay from the ruleset when not disclosed."""
    rules: list[str] = []
    if role.annual_comp is not None:
        comp = role.annual_comp
        how = f"{fmt_money(comp.amount, comp.currency)} ({role.comp_basis.replace('_', ' ')})"
        if role.partner_class == "ib_md" and role.base_only:
            m = ctx.rs.v("partner.ib_md_bonus_multiple")
            comp = Money(amount=comp.amount * (1 + m), currency=comp.currency, ref=comp.ref)
            rules.append("partner.ib_md_bonus_multiple")
            how += f" base × (1 + {m}) bonus = {fmt_money(comp.amount, comp.currency)}"
        return comp, rules, how
    if role.partner_class in ("mbb_senior", "big4_senior"):
        rid_rule = f"partner.comp.{role.partner_class}"
        r = ctx.rs.v(rid_rule)
        mid = (r["low"] + r["high"]) / 2
        return (Money(amount=mid, currency=r["currency"]), [rid_rule],
                f"midpoint of {fmt_money(r['low'], r['currency'])}–{fmt_money(r['high'], r['currency'])}")
    raise MissingInput(f"annual pay for {role.title} at {role.employer}")


def career(ctx: Ctx) -> str | None:
    """Builds the career-savings component. Returns the component node id, or None if no role could be valued."""
    g, rs = ctx.g, ctx.rs
    if not ctx.facts.roles:
        ctx.missing.append("career history (no roles confirmed)")
        g.add(Node("career.missing", "missing", "No confirmed roles", GROUP, unit="text",
                   display="Career history not confirmed — salary model cannot run"))
        return None

    role_totals: list[str] = []
    total_years = Decimal(0)
    margin = rs.v("salaried.savings_rate.blend_margin")
    for i, role in enumerate(sorted(ctx.facts.roles, key=lambda r: (r.start_year, r.employer, r.title)), 1):
        rid = f"career.role{i}"
        end = role.end_year if role.end_year is not None else ctx.year
        years = max(Decimal(end - role.start_year) - role.gap_years, Decimal(0))
        label = f"{role.title}, {role.employer} ({role.start_year}–{role.end_year or 'now'})"
        try:
            comp, comp_rules, how = _gross(ctx, role, rid)
            region, region_rule = region_of(ctx, role.country, rid)
            gross_cr = ctx.to_cr(comp)
        except MissingInput as e:
            ctx.missing.append(e.what)
            g.add(Node(f"{rid}.missing", "missing", label, GROUP, unit="text",
                       display=f"Missing: {e.what}", evidence=ctx.refs(role)))
            ctx.flag("gap", f"{label}: {e.what} not confirmed — role excluded, estimate understated.", f"{rid}.missing")
            continue

        g.add(Node(f"{rid}.gross", "input", label, GROUP, value=gross_cr,
                   display=f"{fmt_money(comp.amount, comp.currency)}/yr", formula="gross annual pay",
                   working=f"{how}; {ctx.money_working(comp)} = {fmt_cr(gross_cr)}/yr",
                   rules=comp_rules, evidence=ctx.refs(role, comp) + ctx.fx_ref(comp.currency),
                   notes=[f"{years} years counted" + (f" (after {role.gap_years} gap years)" if role.gap_years else "")]))
        last = f"{rid}.gross"
        cur = gross_cr

        old_after = rs.v("salaried.old_role.years")
        if role.comp_basis == "current_published" and role.end_year is not None and ctx.year - role.end_year > old_after:
            f = rs.v("salaried.old_role.factor")
            cur = cur * f
            g.add(Node(f"{rid}.era", "calc", "Old-role adjustment", GROUP, value=cur,
                       formula="gross × old_role_factor", working=f"{fmt_cr(gross_cr)} × {f} = {fmt_cr(cur)}",
                       inputs=[last], rules=["salaried.old_role.years", "salaried.old_role.factor"]))
            last = f"{rid}.era"

        tax = rs.v("salaried.tax_factor")[region]
        post = cur * tax
        g.add(Node(f"{rid}.post_tax", "calc", "After tax", GROUP, value=post,
                   formula=f"gross × tax_factor[{region}]", working=f"{fmt_cr(cur)} × {tax} = {fmt_cr(post)}",
                   inputs=[last], rules=["salaried.tax_factor", region_rule]))

        if region == "IN":
            rate, why = tiered_rate(rs.v("salaried.savings_rate.IN"), cur, "upto_inr_cr", margin)
            rate_rule = "salaried.savings_rate.IN"
        else:
            usd = cur * CRORE / ctx.fx("USD")  # cur is INR crore; tiers are in USD
            rate, why = tiered_rate(rs.v("salaried.savings_rate.INTL"), usd, "upto_usd", margin)
            rate_rule = "salaried.savings_rate.INTL"
        annual = post * rate
        g.add(Node(f"{rid}.annual_saving", "calc", "Saved per year", GROUP, value=annual,
                   formula="post_tax × savings_rate", working=f"{fmt_cr(post)} × {fmt_pct(rate)} ({why}) = {fmt_cr(annual)}",
                   inputs=[f"{rid}.post_tax"], rules=[rate_rule, "salaried.savings_rate.blend_margin"]))
        tot = annual * years
        g.add(Node(f"{rid}.total", "calc", f"Saved in role ({q(years, '0.1')} yrs)", GROUP, value=tot,
                   formula="saved_per_year × years", working=f"{fmt_cr(annual)} × {q(years, '0.1')} = {fmt_cr(tot)}",
                   inputs=[f"{rid}.annual_saving"], liquidity="LIQUID"))
        role_totals.append(f"{rid}.total")
        total_years += years

    if not role_totals:
        return None

    s = sum((g.value(n) for n in role_totals), Decimal(0))
    g.add(Node("career.savings", "calc", "Savings accumulated across career", GROUP, value=s,
               formula="Σ saved in each role", working=" + ".join(fmt_cr(g.value(n)) for n in role_totals) + f" = {fmt_cr(s)}",
               inputs=role_totals))
    mult = next(t["multiplier"] for t in rs.v("salaried.growth_multiplier")
                if t["under_years"] is None or total_years < t["under_years"])
    grown = s * mult
    g.add(Node("career.grown", "calc", "Growth on savings", GROUP, value=grown,
               formula="savings × growth_multiplier(career length)",
               working=f"{fmt_cr(s)} × {mult} ({q(total_years, '0.1')}-year career) = {fmt_cr(grown)}",
               inputs=["career.savings"], rules=["salaried.growth_multiplier"], liquidity="LIQUID"))
    parts = ["career.grown"]

    esops = [(i, r) for i, r in enumerate(ctx.facts.roles, 1) if r.esop_realised is not None]
    for i, r in esops:
        v = ctx.to_cr(r.esop_realised)
        g.add(Node(f"career.esop{i}", "input", f"Realised equity, {r.employer}", GROUP, value=v,
                   working=f"{ctx.money_working(r.esop_realised)} = {fmt_cr(v)}",
                   evidence=ctx.refs(r.esop_realised) + ctx.fx_ref(r.esop_realised.currency), liquidity="LIQUID"))
        parts.append(f"career.esop{i}")

    total = sum((g.value(p) for p in parts), Decimal(0))
    g.add(Node("career.component", "result", "Career wealth", GROUP, value=total,
               formula="grown savings + realised equity", working=" + ".join(fmt_cr(g.value(p)) for p in parts) + f" = {fmt_cr(total)}",
               inputs=parts, liquidity="LIQUID"))
    return "career.component"
