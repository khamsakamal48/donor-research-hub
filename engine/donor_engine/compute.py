"""compute(facts, ruleset) → result. A pure function: the same confirmed facts and the same ruleset
version always give the same graph, the same figure and the same band."""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal

from .context import Ctx, MissingInput
from .facts import Facts
from .graph import Graph, Node, fmt_cr, q
from .routes.career import career
from .routes.founder import founder
from .routes.heuristics import heuristics
from .routes.holdings import holdings
from .routes.investor import investor
from .ruleset import Ruleset

ENGINE_VERSION = "1.0.0"
CONF_ORDER = ["Low", "Medium", "High"]
BAND_ORDER = ["Below Band C", "CoW", "C", "B", "A"]
OK_SOURCE = {"done", "empty", "manual", "not_applicable"}


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def facts_hash(facts: Facts) -> str:
    return hashlib.sha256(_canon(facts.model_dump(mode="json")).encode()).hexdigest()[:16]


def _band_of(x: Decimal, rs: Ruleset, trajectory: bool) -> str:
    if x >= rs.v("band.threshold.A"):
        return "A"
    if x >= rs.v("band.threshold.B"):
        return "B"
    if x >= rs.v("band.threshold.C"):
        return "C"
    return "CoW" if trajectory else "Below Band C"


def _dual(x: Decimal, rs: Ruleset, trajectory: bool) -> str | None:
    m = rs.v("band.boundary_margin")
    for b in ("A", "B", "C"):
        t = rs.v(f"band.threshold.{b}")
        if abs(x - t) <= t * m:
            hi = b
            lo = _band_of(t - Decimal("0.0001"), rs, trajectory)
            return f"{hi}/{lo}"
    return None


def _sources(ctx: Ctx) -> list[str]:
    """Source nodes and the list of required sources that were not checked."""
    unchecked = []
    names = sorted(set(ctx.facts.required_sources) | set(ctx.facts.source_status))
    for s in names:
        st = ctx.facts.source_status.get(s, "queued")
        req = s in ctx.facts.required_sources
        ctx.g.add(Node(f"source.{s}", "input", s, "sources", unit="text", display=st,
                       notes=["required"] if req else []))
        if req and st not in OK_SOURCE:
            unchecked.append(s)
    return unchecked


def _liquidity(ctx: Ctx, components: list[str]) -> tuple[str | None, dict[str, str]]:
    shares: dict[str, Decimal] = {"LIQUID": Decimal(0), "SEMI": Decimal(0), "PAPER": Decimal(0)}
    for c in components:
        for i in ctx.g[c].inputs:
            n = ctx.g[i]
            if n.liquidity and isinstance(n.value, Decimal):
                shares[n.liquidity] += n.value
    total = sum(shares.values())
    if total <= 0:
        return None, {}
    # largest share wins; ties go to the less liquid class (conservative)
    top = max(shares.values())
    best = "PAPER"
    for k in ("PAPER", "SEMI", "LIQUID"):
        if shares[k] == top:
            best = k
            break
    return best, {k: q(v / total * 100, "0.1") + "%" for k, v in shares.items() if v > 0}


def compute(facts: Facts, rs: Ruleset | None = None) -> dict:
    rs = rs or Ruleset.load()
    ctx = Ctx(facts, rs, Graph(rs))
    g = ctx.g
    routes = set(facts.routes)

    unchecked = _sources(ctx)

    # -------- components (SOP §15.2: dual roles are summed)
    components: list[str] = []
    try:
        if routes & {"salaried", "partner", "listed_exec", "academic"}:
            if c := career(ctx):
                components.append(c)
        if "founder" in routes and (c := founder(ctx)):
            components.append(c)
        if "investor" in routes and (c := investor(ctx)):
            components.append(c)
        if c := holdings(ctx):
            components.append(c)
    except MissingInput as e:  # e.g. FX missing for a currency
        ctx.missing.append(e.what)
        ctx.flag("gap", f"Missing input: {e.what}")

    primary: Decimal | None = None
    if components:
        primary = sum((g.value(c) for c in components), Decimal(0))
        g.add(Node("estimate.primary", "result", "Primary estimate (liquid / financial wealth)", "estimate", value=primary,
                   formula="Σ components (dual roles summed, SOP §15.2)",
                   working=" + ".join(fmt_cr(g.value(c)) for c in components) + f" = {fmt_cr(primary)}",
                   inputs=components))

    heur = heuristics(ctx)

    # -------- Hurun override
    basis = "primary"
    figure: Decimal | None = primary
    figure_node = "estimate.primary" if primary is not None else None
    max_conf = "Medium"
    conf_reasons: list[str] = []
    diverged = False
    if facts.hurun is not None:
        h = facts.hurun
        try:
            v = ctx.to_cr(h.net_worth)
            g.add(Node("hurun.figure", "input", f"{h.list_name} {h.year}", "estimate", value=v,
                       working=f"{ctx.money_working(h.net_worth)} = {fmt_cr(v)}",
                       evidence=ctx.refs(h, h.net_worth) + ctx.fx_ref(h.net_worth.currency),
                       notes=["Published Hurun figure overrides the calculated estimate (SOP)."]))
            figure, figure_node, basis, max_conf = v, "hurun.figure", "hurun", "High"
            conf_reasons.append("Hurun list figure: direct disclosure")
        except MissingInput as e:
            ctx.missing.append(e.what)

    # -------- cross-check
    if basis != "hurun":
        checks: dict[str, tuple[Decimal, str]] = {}
        ranks = rs.v("crosscheck.evidence_rank")
        for i, c in enumerate(facts.cross_checks, 1):
            nid = f"check.{i}"
            try:
                if c.method in ("disclosure", "portfolio"):
                    if c.value is None:
                        raise MissingInput(f"cross-check '{c.label}': value")
                    v = ctx.to_cr(c.value)
                    g.add(Node(nid, "input", f"Cross-check ({c.method}): {c.label}", "crosscheck", value=v,
                               working=f"{ctx.money_working(c.value)} = {fmt_cr(v)}",
                               evidence=ctx.refs(c, c.value) + ctx.fx_ref(c.value.currency)))
                elif c.method == "shareholding":
                    vis = sum((h.shares * ctx.to_cr(h.price) for h in c.holdings), Decimal(0))
                    d = rs.v("crosscheck.shareholding_divisor")["promoter" if c.promoter else "executive"]
                    v = vis / d
                    g.add(Node(nid, "calc", f"Cross-check (shareholding): {c.label}", "crosscheck", value=v,
                               formula="visible stock ÷ divisor", working=f"{fmt_cr(vis)} ÷ {d} = {fmt_cr(v)}",
                               rules=["crosscheck.shareholding_divisor"],
                               evidence=ctx.refs(c, *c.holdings) + [r for h in c.holdings for r in ctx.refs(h.price)]))
                else:  # age_income: sanity only
                    if c.age is None or c.annual_income is None:
                        raise MissingInput(f"cross-check '{c.label}': age and annual income")
                    inc = ctx.to_cr(c.annual_income)
                    d = rs.v("crosscheck.age_income_divisor")
                    v = Decimal(c.age) * inc / d
                    g.add(Node(nid, "info", f"Sanity check: age × income ÷ {d}", "crosscheck", value=v,
                               formula="age × annual income ÷ 10", working=f"{c.age} × {fmt_cr(inc)} ÷ {d} = {fmt_cr(v)}",
                               rules=["crosscheck.age_income_divisor"], evidence=ctx.refs(c, c.annual_income),
                               notes=["Shares the income input with the salary model, so never the independent second method."]))
                    continue
            except MissingInput as e:
                ctx.missing.append(e.what)
                continue
            if c.method not in checks:
                checks[c.method] = (v, nid)

        independent = [m for m in ranks if m in checks]
        if primary is not None and independent:
            m = independent[0]
            cv, cnid = checks[m]
            lo, hi = min(primary, cv), max(primary, cv)
            ratio = (hi / lo) if lo > 0 else None
            agree, div = rs.v("crosscheck.agreement")["agree"], rs.v("crosscheck.agreement")["diverge"]
            better_is_check = ranks.index(m) < ranks.index("primary")
            if ratio is not None and ratio <= agree:
                outcome = "agree"
                max_conf = "High" if (better_is_check and m == "disclosure") else "Medium"
            elif ratio is not None and ratio <= div:
                outcome = "diverge"
                max_conf = "Low"
                ctx.flag("gap", f"Primary estimate and {m} cross-check are {q(ratio, '0.1')}× apart — banded on the better-evidenced figure.", "crosscheck.result")
            else:
                outcome = "conflict"
                diverged = True
                ctx.flag("gap", f"Primary estimate {fmt_cr(primary)} and {m} cross-check {fmt_cr(cv)} are more than {div}× apart — not banded. Re-research the driving input.", "crosscheck.result")
            if outcome != "conflict" and better_is_check:
                figure, figure_node, basis = cv, cnid, f"crosscheck:{m}"
            g.add(Node("crosscheck.result", "result", "Cross-check", "crosscheck", value=ratio, unit="ratio",
                       display=f"{q(ratio, '0.01')}× apart → {outcome}" if ratio is not None else "cannot compare (zero)",
                       formula="max(primary, check) ÷ min(primary, check)",
                       working=f"{fmt_cr(primary)} vs {fmt_cr(cv)}",
                       inputs=["estimate.primary", cnid], rules=["crosscheck.agreement", "crosscheck.evidence_rank"]))
            conf_reasons.append(f"Cross-check ({m}) {outcome}: max confidence {max_conf}")
            if diverged:
                figure, figure_node = None, None
        elif primary is not None:
            conf_reasons.append("Only one method available: max confidence Medium")

    # -------- confidence caps
    conf = max_conf
    if unchecked:
        conf = "Low"
        conf_reasons.append(f"Required sources not checked: {', '.join(unchecked)} → capped at Low")
        ctx.flag("gap", f"Not checked: {', '.join(unchecked)}. Retry or paste manually; confidence capped at Low.")
    if ctx.missing and conf != "Low":
        conf = "Low"
        conf_reasons.append("Inputs missing (see gaps) → Low")

    # -------- band
    heur_bands = sorted({b for b, _ in heur}, key=BAND_ORDER.index, reverse=True)
    band_dual = None
    if figure is not None:
        band = _band_of(figure, rs, facts.trajectory_to_band)
        band_dual = _dual(figure, rs, facts.trajectory_to_band)
        ask_band = band_dual.split("/")[1] if band_dual else band
        if heur_bands and BAND_ORDER.index(heur_bands[0]) > BAND_ORDER.index(band):
            ctx.flag("info", f"SOP §8.2 heuristic suggests Band {heur_bands[0]} but the figure gives {band}. Not raised automatically — Head of Donor Relations to decide.")
    elif diverged:
        band = ask_band = "Unidentified – High Potential"
    elif heur_bands:
        band = ask_band = heur_bands[0]
        basis, conf = "heuristic", "Low"
        conf_reasons.append("Band from SOP §8.2 heuristic only, no figure → Low")
    elif facts.hni_signals:
        band = ask_band = "Unidentified – High Potential"
        basis = "none"
    else:
        band = ask_band = "Insufficient data"
        basis = "none"
        ctx.flag("gap", "No figure and no HNI signal: SOP §7.3 — escalate to the Batch Leader.")

    band_inputs = [x for x in [figure_node] + [n for _, n in heur] if x]
    g.add(Node("result.band", "result", "Recommended band", "result", unit="band",
               display=band + (f" (boundary: {band_dual}, ask on {ask_band})" if band_dual else ""),
               formula="thresholds A ≥ 216, B ≥ 100, C ≥ 36 (₹ Cr); ±20% boundary → dual band",
               working=f"{fmt_cr(figure)} → {band}" if figure is not None else f"basis: {basis}",
               inputs=band_inputs,
               rules=["band.threshold.A", "band.threshold.B", "band.threshold.C", "band.boundary_margin"],
               notes=["Recommended, pending Head of Donor Relations (SOP §9.2)."]))

    # -------- liquidity and capacity
    liq, mix = _liquidity(ctx, components)
    if liq is None:
        liq_used = "PAPER"
        liq_note = "liquidity unknown → PAPER rate used (conservative)"
    else:
        liq_used, liq_note = liq, ", ".join(f"{k} {v}" for k, v in mix.items())
    g.add(Node("result.liquidity", "result", "Liquidity", "result", unit="text", display=liq_used,
               working=liq_note, inputs=components, rules=["liquidity.overall"]))
    capacity = None
    if figure is not None:
        rate = rs.v("capacity.rate")[liq_used]
        capacity = figure * rate
        bar = rs.v("capacity.major_donor_bar")
        g.add(Node("result.capacity", "result", "Indicative 5-year gift capacity", "result", value=capacity,
                   formula="banded figure × capacity rate(liquidity)",
                   working=f"{fmt_cr(figure)} × {q(rate * 100, '0.1')}% = {fmt_cr(capacity)} ({'clears' if capacity >= bar else 'below'} ₹50 lakh bar)",
                   inputs=[figure_node, "result.liquidity"], rules=["capacity.rate", "capacity.major_donor_bar"],
                   notes=["[PROPOSED] Ceiling, not an ask. For PAPER wealth prefer a pledge or structured gift."]))
    g.add(Node("result.confidence", "result", "Confidence", "result", unit="text", display=conf,
               working="; ".join(conf_reasons) or "—", inputs=["result.band"],
               rules=["confidence.missing_source_cap"] if unchecked else []))

    for s in facts.asset_signals:
        idx = len([n for n in g.nodes if n.startswith("signal.")]) + 1
        val = None
        if s.value is not None:
            try:
                val = ctx.to_cr(s.value)
            except MissingInput:
                pass
        g.add(Node(f"signal.{idx}", "info", s.label, "signals", value=val, evidence=ctx.refs(s, s.value),
                   notes=["Asset signal — immovable property is excluded from the banded figure (SOP §7.1)."]))
    for r in facts.red_flags:
        ctx.flag("red_flag", r)

    used = g.rules_used()
    result = {
        "engine_version": ENGINE_VERSION,
        "ruleset": {"version": rs.version, "hash": rs.hash, "status": rs.status},
        "facts_hash": facts_hash(facts),
        "person": facts.person_name,
        "as_of": facts.as_of.isoformat(),
        "routes": sorted(routes),
        "net_worth_cr": q(figure),
        "primary_estimate_cr": q(primary),
        "basis": basis,
        "band": band,
        "band_dual": band_dual,
        "ask_band": ask_band,
        "heuristic_bands": heur_bands,
        "liquidity": liq_used,
        "confidence": conf,
        "confidence_reasons": conf_reasons,
        "capacity_cr": q(capacity),
        "clears_major_donor_bar": None if capacity is None else bool(capacity >= rs.v("capacity.major_donor_bar")),
        "flags": [f.as_dict() for f in ctx.flags],
        "missing_inputs": sorted(set(ctx.missing)),
        "unchecked_sources": unchecked,
        "proposed_rules_used": [r for r in used if rs[r].tag == "PROPOSED"],
        "sop_gap_rules_used": [r for r in used if rs[r].tag == "SOP-GAP"],
        "nodes": g.as_list(),
    }
    result["result_hash"] = hashlib.sha256(_canon(result).encode()).hexdigest()[:16]
    return result
