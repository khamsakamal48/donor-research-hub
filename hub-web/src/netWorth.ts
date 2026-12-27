// One model behind both views of a net worth (the beams and the graph): sources → amounts → parts → total.
// It only follows the calculation's own input lists, so a changed method gives a different picture by itself.
import type { CalcNode, Fact, ProcessDef, Run } from "./types";

/** One amount the net worth is made of, with the chain of steps that worked it out. */
export type Term = {
  id: string; name: string; how: string; steps: CalcNode[]; facts: Fact[];
  /** Every source it needed. The calculation does not split money between them, so neither does the picture. */
  sources: string[]; sourceKey: string;
  raw: number;   // as calculated
  value: number; // its share of the part it belongs to, after growth and the like
};
export type Part = { id: string; node: CalcNode; label: string; value: number; terms: Term[]; between: CalcNode[] };
export type Group = { id: string; sourceKey: string; part: Part; terms: Term[]; value: number; label: string; sub: string | null };
export type Sources = { key: string; ids: string[]; label: string; terms: Term[]; value: number; facts: number };
export type Model = {
  total: CalcNode; value: number; parts: Part[]; groups: Group[]; sources: Sources[]; terms: Term[];
  short: (id: string) => string; sourceOf: (f: Fact) => string;
};
export type Around = {
  fx: { label: string; at: string | null; rates: string[] } | null;
  empty: string[]; background: { id: string; facts: number }[]; trouble: string[];
  info: CalcNode[]; missing: CalcNode[];
};

const val = (n: CalcNode) => Number(n.value) || 0;
const near = (a: number, b: number) => Math.abs(a - b) <= Math.max(0.02, Math.abs(b) * 0.005);
const isFx = (f: Fact) => f.key === "fx" || f.key.startsWith("fx.");
export const shortSource = (label: string) => label.split(" / ")[0];

export function sourceNames(run: Run, p: ProcessDef) {
  const from = new Map(run.evidence.map((e) => [e.id, e.source]));
  const sourceOf = (f: Fact) => (f.evidence_id == null ? undefined : from.get(f.evidence_id)) ?? "researcher";
  const short = (id: string) => (id === "researcher" ? "Added by a researcher" : shortSource(p.sources.find((s) => s.id === id)?.label ?? id));
  return { sourceOf, short };
}

function factName(f: Fact | undefined): string | null {
  const v = f?.value as Record<string, unknown> | string | undefined;
  if (!v || typeof v !== "object") return null;
  if (v.title && v.employer) return `${v.title}, ${v.employer}`;
  return (v.label ?? v.company ?? v.name ?? v.employer ?? null) as string | null;
}

/** Null when there is no net worth to show. */
export function netWorth(run: Run, p: ProcessDef): Model | null {
  const primary = p.summary_fields.find((f) => f.primary)?.key ?? "";
  const nodes = new Map((run.result?.nodes ?? []).map((n) => [n.id, n]));
  const total = nodes.get(run.result?.explains?.[primary] ?? "");
  if (!total || !(val(total) > 0)) return null;
  const facts = new Map(run.facts.map((f) => [`fact:${f.id}`, f]));
  const { sourceOf, short } = sourceNames(run, p);
  const order = (s: string) => { const i = p.sources.findIndex((x) => x.id === s); return i < 0 ? 999 : i; };
  const said = new Map((run.story ?? []).flatMap((s) => s.lines.map((l) => [l.node, l] as const)));
  const into = (n: CalcNode) => n.inputs.map((i) => nodes.get(i)).filter((x): x is CalcNode => !!x && !x.id.startsWith("source."));
  /** Inputs that add up to the step. Anything else (the lower of two readings, say) is one amount of its own. */
  const adds = (n: CalcNode) => { const c = into(n); return c.length > 1 && c.every((x) => val(x) >= 0) && near(c.reduce((t, x) => t + val(x), 0), val(n)); };
  const under = (n: CalcNode, seen = new Set<CalcNode>()): CalcNode[] => {
    if (seen.has(n)) return [];
    seen.add(n);
    return [...into(n).flatMap((x) => under(x, seen)), n];
  };

  const term = (n: CalcNode, value: number): Term => {
    const steps = under(n);
    const own = [...new Set(steps.flatMap((s) => s.evidence))].map((e) => facts.get(e)).filter((f): f is Fact => !!f && !isFx(f));
    const sources = [...new Set(own.map(sourceOf))].sort((a, b) => order(a) - order(b));
    const v = own[0]?.value as Record<string, unknown> | undefined;
    const how = said.get(steps[0].id)?.how || steps[0].display;
    return {
      id: n.id, name: factName(own[0]) ?? steps[0].label, steps, facts: own, sources, sourceKey: sources.join("+") || "none", raw: val(n), value,
      how: v && typeof v === "object" && v.start_year ? `${v.start_year}–${v.end_year ?? "now"}, ${steps[0].display}` : how === n.display ? "Amount as reported" : how,
    };
  };
  /** Follow a step down to the amounts it is made of. */
  const open = (n: CalcNode, value: number, between: CalcNode[]): Term[] => {
    const chain: CalcNode[] = [];
    let c = n;
    while (!adds(c) && into(c).length === 1) { chain.push(c); c = into(c)[0]; }
    if (!adds(c)) return [term(n, value)];
    between.unshift(c, ...chain.reverse());
    const sum = into(c).reduce((t, x) => t + val(x), 0);
    return into(c).filter((x) => val(x) > 0).flatMap((x) => open(x, (val(x) / sum) * value, between));
  };

  const parts = (adds(total) ? into(total) : [into(total).length === 1 ? into(total)[0] : total])
    .filter((n) => val(n) > 0)
    .map((n): Part => {
      const between: CalcNode[] = [];
      const terms = open(n, val(n), between).sort((a, b) => b.value - a.value);
      return { id: n.id, node: n, label: n.label, value: val(n), terms, between };
    })
    .sort((a, b) => b.value - a.value);
  const terms = parts.flatMap((x) => x.terms);
  const kind = (t: Term) => { const k = t.facts[0]?.key ?? ""; return p.fact_keys.find((x) => x.key === k || k.startsWith(`${x.key}.`))?.label.toLowerCase() ?? "amounts"; };
  const groups = parts.flatMap((part) => [...new Set(part.terms.map((t) => t.sourceKey))].map((sourceKey): Group => {
    const ts = part.terms.filter((t) => t.sourceKey === sourceKey);
    const last = part.between.filter((n) => n.id !== part.id && !adds(n)).at(-1);
    return {
      id: `${sourceKey}|${part.id}`, sourceKey, part, terms: ts, value: ts.reduce((a, t) => a + t.value, 0),
      label: ts.length > 1 ? `${ts.length} ${new Set(ts.map(kind)).size === 1 ? kind(ts[0]) : "amounts"}` : ts[0].name,
      sub: ts.length > 1 ? (last ? `with ${last.label.toLowerCase()}` : null) : null,
    };
  }));
  const names = (ids: string[]) => (ids.length === 1 && ids[0] !== "researcher" ? p.sources.find((s) => s.id === ids[0])?.label ?? ids[0] : ids.length ? ids.map(short).join(ids.length > 2 ? ", " : " and ") : "No source recorded");
  const sources = [...new Set(terms.map((t) => t.sourceKey))].map((key): Sources => {
    const ts = terms.filter((t) => t.sourceKey === key);
    return { key, ids: ts[0].sources, label: names(ts[0].sources), terms: ts, value: ts.reduce((a, t) => a + t.value, 0), facts: new Set(ts.flatMap((t) => t.facts)).size };
  });
  return { total, value: val(total), parts, groups, sources, terms, short, sourceOf };
}

/** What stands around the picture: everything that did not add money. */
export function around(run: Run, p: ProcessDef, m: Model | null): Around {
  const { sourceOf } = sourceNames(run, p);
  const kept = run.facts.filter((f) => f.status !== "rejected");
  const fx = kept.filter(isFx);
  const fxFrom = new Set(fx.map(sourceOf));
  const used = new Set(m?.sources.flatMap((s) => s.ids) ?? []);
  const rest = run.jobs.filter((j) => !fxFrom.has(j.source) && !used.has(j.source));
  return {
    fx: fx.length ? {
      label: p.sources.find((s) => s.id === sourceOf(fx[0]))?.label ?? sourceNames(run, p).short(sourceOf(fx[0])),
      at: run.evidence.find((e) => e.id === fx[0].evidence_id)?.fetched_at ?? null,
      rates: fx.map((f) => `${f.key.slice(3)} ₹${(f.value as { inr_per_unit?: string }).inr_per_unit}`),
    } : null,
    empty: rest.filter((j) => ["empty", "not_applicable", "switched_off"].includes(j.state)).map((j) => j.source),
    background: rest.filter((j) => ["done", "manual"].includes(j.state)).map((j) => ({ id: j.source, facts: kept.filter((f) => sourceOf(f) === j.source).length })),
    trouble: run.jobs.filter((j) => ["failed", "needs_login", "needs_human"].includes(j.state)).map((j) => j.source),
    info: (run.result?.nodes ?? []).filter((n) => n.kind === "info" && n.value != null && n.unit === "INR_CR"),
    missing: (run.result?.nodes ?? []).filter((n) => n.kind === "missing"),
  };
}

/** The amounts something in the calculation belongs to: a step, a fact, a source or a part. */
export function termsOf(m: Model, ids: Iterable<string>): Set<string> {
  const out = new Set<string>();
  for (const id of ids)
    for (const part of m.parts) {
      if (id === part.id || (id !== m.total.id && part.between.some((n) => n.id === id))) part.terms.forEach((t) => out.add(t.id));
      for (const t of part.terms)
        if (t.steps.some((s) => s.id === id) || t.facts.some((f) => `fact:${f.id}` === id) || t.sources.some((s) => id === `source.${s}`)) out.add(t.id);
    }
  return out;
}
