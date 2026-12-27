// The research as a graph, read left to right: sources → facts → amounts → parts → net worth → band. Arrows show what
// feeds what, and carry the rupees passed on. It is drawn from the same model as the beams (netWorth.ts). Research that
// has no net worth yet shows its sources, what each has given so far, and what is still missing.
import { createContext, memo, useContext, useEffect, useMemo, useRef, useState } from "react";
import {
  BaseEdge, Controls, getBezierPath, Handle, Position, ReactFlow,
  type Edge, type EdgeProps, type Node, type NodeProps, type ReactFlowInstance,
} from "@xyflow/react";
import { cr } from "../format";
import { around, sourceNames, type Model, type Part, type Term } from "../netWorth";
import { classColor, factKeyDef, sourceLabel } from "../process";
import { JOB_LABEL, type CalcNode, type Fact, type ProcessDef, type Run } from "../types";
import { partColor } from "./BeamView";
import { FieldValue } from "./ui";

export type Sel =
  | { type: "person" }
  | { type: "job"; id: string } // id = "source.<source id>"
  | { type: "fact"; id: number }
  | { type: "summary"; id: string } // id = source id
  | { type: "calc"; id: string };

/** Lets a source box retry its own source, or open the human check that stopped it, without the side panel. */
type SourceAct = (source: string) => Promise<unknown>;
const RetryCtx = createContext<{ retry?: SourceAct; check?: SourceAct }>({});

function RetryButton({ source, state }: { source: string; state: string }) {
  const act = useContext(RetryCtx);
  const check = state === "needs_human" && !!act.check;
  const retry = check ? act.check : act.retry;
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  if (!retry) return null;
  const running = state === "queued" || state === "running";
  const urgent = ["failed", "needs_login", "needs_human"].includes(state);
  const label = running ? "Running…" : busy ? "Starting…" : check ? "Pass the check" : urgent ? "Retry" : "Run again";
  return (
    <button
      className={`gnode-retry nodrag nopan${urgent ? " urgent" : ""}`}
      disabled={running || busy}
      title={err ?? (check ? "Opens the site in your private browser. Pass the check there; the research then carries on by itself" : urgent ? "Check this source again" : "Collect this source again; later steps are redone")}
      onClick={async (e) => {
        e.stopPropagation();
        setBusy(true);
        setErr(null);
        try {
          await retry(source);
        } catch (x) {
          setErr((x as Error).message);
        } finally {
          setBusy(false);
        }
      }}
    >
      <svg viewBox="0 0 16 16" width="12" height="12" aria-hidden>
        <path d="M13.5 8a5.5 5.5 0 1 1-1.6-3.9M13.5 2.5v3h-3" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      {urgent || running || busy ? label : <span className="sr">{label}</span>}
      {err && <span className="gnode-retry-err">!</span>}
    </button>
  );
}

/** The boxes that stay lit, by amount; null when everything is. */
const LitCtx = createContext<Set<string> | null>(null);
const faded = (lit: Set<string> | null, ids: string[]) => !!lit && !ids.some((i) => lit.has(i));

type BoxData = {
  title: React.ReactNode; tip?: string; sub?: React.ReactNode; lines?: { label: string; value: React.ReactNode }[];
  ids: string[]; w: number; h: number; tone?: string; color?: string; threads?: number;
  retry?: { source: string; state: string }; sel?: Sel; open?: boolean;
};
type GNode = Node<BoxData, "box"> | Node<{ label: string }, "head">;

const Box = memo(function Box({ data, selected }: NodeProps<Node<BoxData, "box">>) {
  const lit = useContext(LitCtx);
  return (
    <div className={`gb${data.tone ? ` gb-${data.tone}` : ""}${selected ? " sel" : ""}${faded(lit, data.ids) ? " off" : ""}${data.sel || data.open ? "" : " still"}`}
      style={{ width: data.w, height: data.h, ...(data.color ? { ["--c" as string]: data.color } : {}) }} title={data.tip}>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <div className="gb-top"><strong>{data.title}</strong>
        {data.threads ? <span className="gb-threads" title="Discussion on this">{data.threads}</span> : null}
        {data.retry && <RetryButton source={data.retry.source} state={data.retry.state} />}
      </div>
      {data.sub && <span className="gb-sub">{data.sub}</span>}
      {data.lines && <dl>{data.lines.map((l) => <div key={l.label}><dt>{l.label}</dt><dd>{l.value}</dd></div>)}</dl>}
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  );
});
const Head = memo(function Head({ data }: NodeProps<Node<{ label: string }, "head">>) {
  return <div className="gb-head">{data.label}</div>;
});

type ArrowData = { ids: string[]; amount?: string; color?: string };
const Arrow = memo(function Arrow({ sourceX, sourceY, targetX, targetY, data }: EdgeProps<Edge<ArrowData>>) {
  const lit = useContext(LitCtx), d = data!;
  const run = d.amount ? 14 + d.amount.length * 6.6 : 0; // the arrow stays level under its amount, then bends
  const [bend] = getBezierPath({ sourceX: sourceX + run, sourceY, targetX: targetX - 6, targetY, sourcePosition: Position.Right, targetPosition: Position.Left });
  const path = run ? `M${sourceX} ${sourceY}L${bend.slice(1)}` : bend;
  const state = faded(lit, d.ids) ? "off" : lit ? "lit" : "";
  return (
    <g className={`ga ${state}`} style={d.color ? { ["--c" as string]: d.color } : undefined}>
      <BaseEdge path={path} />
      <path className="ga-head" d={`M${targetX - 9} ${targetY - 5}L${targetX - 1} ${targetY}L${targetX - 9} ${targetY + 5}Z`} />
      {d.amount && <text x={sourceX + 7} y={sourceY - 5}>{d.amount}</text>}
    </g>
  );
});
const nodeTypes = { box: Box, head: Head }, edgeTypes = { arrow: Arrow };

const MAX_ROWS = 10, PITCH = 50, BOX = 42, TOP = 34;
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
/** Keep a column's order but never let two boxes touch. */
function spread(want: number[], pitch: number): number[] {
  const y = [...want];
  for (let i = 1; i < y.length; i++) y[i] = Math.max(y[i], y[i - 1] + pitch);
  const over = y.length ? y.reduce((t, v, i) => t + v - want[i], 0) / y.length : 0; // share the push between both ends
  const lift = Math.min(over, y[0] ?? 0);
  return y.map((v) => v - lift);
}

type Built = { nodes: GNode[]; edges: Edge<ArrowData>[]; w: number; h: number };

function threadsOn(run: Run, ids: string[]) {
  const n = run.threads.filter((t) => ids.includes(t.node_id)).length;
  return n || undefined;
}

/** A calculated net worth: six columns, arrows only between neighbours. */
function finished(run: Run, p: ProcessDef, m: Model, all: boolean, selected: Sel | null): Built {
  const X = { source: 0, fact: 214, amount: 440, part: 760, total: 1052, end: 1250 }, W = { source: 164, fact: 198, amount: 190, part: 172, total: 160, end: 176 };
  const nodes: GNode[] = [], edges: Edge<ArrowData>[] = [];
  const said = new Map((run.story ?? []).flatMap((s) => s.lines.map((l) => [l.node, l] as const)));
  const box = (id: string, x: number, mid: number, w: number, d: Omit<BoxData, "w" | "h">, h = BOX) =>
    nodes.push({ id, type: "box", position: { x, y: TOP + mid - h / 2 }, data: { ...d, w, h }, selected: !!selected && JSON.stringify(selected) === JSON.stringify(d.sel) });
  const arrow = (source: string, target: string, data: ArrowData) => edges.push({ id: `${source}->${target}`, source, target, type: "arrow", data });
  const everyone = m.terms.map((t) => t.id);

  // the smallest amounts of the longest part share one box until it is opened
  const longest = m.parts.reduce((a, b) => (b.terms.length > a.terms.length ? b : a));
  const fold = all ? 0 : Math.max(0, m.terms.length - MAX_ROWS) && Math.min(longest.terms.length - 1, m.terms.length - MAX_ROWS + 1);
  type Row = { id: string; part: Part; terms: Term[]; y: number };
  const rows: Row[] = m.parts.flatMap((part) => {
    const keep = part === longest && fold ? part.terms.length - fold : part.terms.length;
    // amounts from the same sources stand together, so their arrows do not cross
    const own = [...new Set(part.terms.map((t) => t.sourceKey))].flatMap((k) => part.terms.slice(0, keep).filter((t) => t.sourceKey === k));
    return [...own.map((t) => ({ id: t.id, part, terms: [t], y: 0 })), ...(keep < part.terms.length ? [{ id: `more|${part.id}`, part, terms: part.terms.slice(keep), y: 0 }] : [])];
  });
  let y = BOX / 2, before: Part | null = null;
  for (const r of rows) { if (before && before !== r.part) y += 12; r.y = y; y += PITCH; before = r.part; }
  const mean = (ys: number[]) => (Math.min(...ys) + Math.max(...ys)) / 2;

  for (const r of rows) {
    const t = r.terms[0], ids = r.terms.map((x) => x.id), many = r.terms.length > 1, facts = new Set(r.terms.flatMap((x) => x.facts)), color = partColor(m, r.part);
    const kinds = [...new Set([...facts].map((f) => factKeyDef(p, f.key)?.label ?? f.key))];
    box(`fact|${r.id}`, X.fact, r.y, W.fact, {
      title: many ? plural(r.terms.length, "smaller amount") : t.name, tip: many ? undefined : t.name, sub: many ? plural(facts.size, "fact") : kinds.join(" and "), ids, open: many,
      sel: many || !t.facts[0] ? undefined : { type: "fact", id: t.facts[0].id }, tone: [...facts].some((f) => f.status === "proposed") ? "check" : undefined,
      threads: threadsOn(run, [...facts].map((f) => `fact:${f.id}`)),
    });
    const last = t.steps.at(-1)!, line = said.get(last.id);
    box(r.id, X.amount, r.y, W.amount, {
      title: many ? "Click to open" : line?.label ?? last.label, sub: many ? "Each worked out like the ones above" : `${plural(t.steps.length, "step")}: ${line?.how || t.how}`,
      tip: many ? undefined : t.steps.map((s) => `${said.get(s.id)?.label ?? s.label}: ${said.get(s.id)?.value ?? s.display}`).join("\n"),
      ids, color, open: many, sel: many ? undefined : { type: "calc", id: t.id }, threads: threadsOn(run, t.steps.map((s) => s.id)),
    });
    arrow(`fact|${r.id}`, r.id, { ids });
    arrow(r.id, `part|${r.part.id}`, { ids, color, amount: cr(r.terms.reduce((a, x) => a + x.raw, 0)) });
  }
  const sources = [...new Set(m.terms.flatMap((t) => t.sources))].map((id) => {
    const mine = rows.filter((r) => r.terms.some((t) => t.sources.includes(id)));
    return { id, mine, want: mine.reduce((t, r) => t + r.y, 0) / mine.length };
  }).sort((a, b) => a.want - b.want);
  const trouble = around(run, p, m).trouble.filter((s) => !sources.some((x) => x.id === s));
  const ys = spread(sources.map((s) => s.want), PITCH);
  sources.forEach((s, i) => {
    const job = run.jobs.find((j) => j.source === s.id), ids = m.terms.filter((t) => t.sources.includes(s.id)).map((t) => t.id);
    const n = new Set(m.terms.flatMap((t) => t.facts).filter((f) => m.sourceOf(f) === s.id)).size;
    box(`source|${s.id}`, X.source, ys[i], W.source, {
      title: m.short(s.id), tip: sourceLabel(p, s.id), sub: `${plural(n, "fact")} used`, ids, sel: s.id === "researcher" ? undefined : { type: "summary", id: s.id },
      retry: job && { source: s.id, state: job.state }, threads: threadsOn(run, [`source.${s.id}`]),
    });
    s.mine.forEach((r) => arrow(`source|${s.id}`, `fact|${r.id}`, { ids: r.terms.filter((t) => t.sources.includes(s.id)).map((t) => t.id) }));
  });
  let bottom = Math.max(y - PITCH + BOX / 2, (ys.at(-1) ?? 0) + BOX / 2);
  trouble.forEach((id) => {
    const job = run.jobs.find((j) => j.source === id)!;
    bottom += 8 + BOX;
    box(`source|${id}`, X.source, bottom - BOX / 2, W.source + 40, { title: m.short(id), tip: job.last_error ?? undefined, sub: JOB_LABEL[job.state], tone: "bad", ids: [], sel: { type: "job", id: `source.${id}` }, retry: { source: id, state: job.state } });
  });

  const PART = 58, py = spread(m.parts.map((x) => mean(rows.filter((r) => r.part === x).map((r) => r.y))), PART + 12);
  m.parts.forEach((x, i) => {
    const ids = x.terms.map((t) => t.id), step = x.between.map((n) => said.get(n.id)).filter((l) => l?.how && !/^[^×]*$/.test(l.how)).at(-1);
    box(`part|${x.id}`, X.part, py[i], W.part, { title: x.label, sub: step ? step.how : x.terms.length > 1 ? `${x.terms.length} amounts added up` : "One amount", tip: step?.how, ids, color: partColor(m, x), sel: { type: "calc", id: x.id }, threads: threadsOn(run, [x.id, ...x.between.map((n) => n.id)]) }, PART);
    arrow(`part|${x.id}`, "total", { ids, color: partColor(m, x), amount: cr(x.value) });
  });
  const cy = mean(py), r = run.result!;
  const primary = p.summary_fields.find((f) => f.primary);
  box("total", X.total, cy, W.total, { title: cr(m.value), sub: m.parts.length > 1 ? `${m.parts.length} parts added up` : primary?.label ?? "Net worth", ids: everyone, tone: "total", sel: { type: "calc", id: m.total.id }, threads: threadsOn(run, [m.total.id]) }, 64);
  const lines = p.summary_fields.filter((f) => !f.primary && r[f.key] != null && !(f.key === "ask_band" && r[f.key] === r.classification)).map((f) => ({ label: f.label, value: <FieldValue format={f.format} value={r[f.key]} process={p} /> }));
  const endH = 20 + lines.length * 36, first = r.explains?.[p.summary_fields.find((f) => f.format === "class")?.key ?? ""];
  box("end", X.end, cy, W.end, { title: "", lines, ids: everyone, color: classColor(p, r.classification), tone: "end", sel: first ? { type: "calc", id: first } : undefined }, endH);
  arrow("total", "end", { ids: everyone });
  const heads: [number, string][] = [[X.source, "Sources"], [X.fact, "Facts"], [X.amount, "Amounts"], [X.part, "Parts"], [X.total, "Net worth"], [X.end, "What it means"]];
  const minY = Math.min(0, ...nodes.map((n) => n.position.y - TOP));
  heads.forEach(([x, label]) => nodes.push({ id: `head|${label}`, type: "head", position: { x, y: minY }, data: { label }, selectable: false }));
  return { nodes, edges, w: X.end + W.end, h: Math.max(bottom, cy + endH / 2) + TOP - minY };
}

/** No net worth (yet): what each source has given so far, and what is missing. */
function underWay(run: Run, p: ProcessDef, selected: Sel | null): Built {
  const X = { source: 0, fact: 400, total: 720 }, W = { source: 330, fact: 230, total: 280 }, H = 34, pitch = 40;
  const nodes: GNode[] = [], edges: Edge<ArrowData>[] = [];
  const { sourceOf } = sourceNames(run, p), about = around(run, p, null);
  const kept = run.facts.filter((f) => f.status !== "rejected" && !f.key.startsWith("fx."));
  const order = (s: string) => p.sources.findIndex((x) => x.id === s);
  const jobs = run.jobs.filter((j) => p.sources.find((s) => s.id === j.source)?.label !== about.fx?.label && !(run.result && about.empty.includes(j.source))).sort((a, b) => order(a.source) - order(b.source));
  const box = (id: string, x: number, mid: number, w: number, h: number, d: Omit<BoxData, "w" | "h">) =>
    nodes.push({ id, type: "box", position: { x, y: TOP + mid - h / 2 }, data: { ...d, w, h }, selected: !!selected && JSON.stringify(selected) === JSON.stringify(d.sel) });
  const list = [...jobs.map((j) => j.source), ...(kept.some((f) => sourceOf(f) === "researcher") ? ["researcher"] : [])];
  const cy = ((list.length - 1) * pitch) / 2 + H / 2;
  list.forEach((s, i) => {
    const job = jobs.find((j) => j.source === s), mine = kept.filter((f) => sourceOf(f) === s), y = i * pitch + H / 2, ids = [s];
    const bad = !!job && ["failed", "needs_login", "needs_human"].includes(job.state), live = !!job && ["queued", "running"].includes(job.state);
    box(`source|${s}`, X.source, y, W.source, H, { title: sourceLabel(p, s), sub: job ? JOB_LABEL[job.state] : undefined, tip: job?.last_error ?? job?.detail ?? undefined, ids, tone: `row ${bad ? "gb-bad" : live ? "gb-live" : mine.length ? "" : "gb-quiet"}`, sel: job && { type: "job", id: `source.${s}` }, retry: job && { source: s, state: job.state }, threads: threadsOn(run, [`source.${s}`]) });
    if (!mine.length) return;
    const check = mine.filter((f) => f.status === "proposed").length;
    box(`fact|${s}`, X.fact, y, W.fact, H, { title: plural(mine.length, "fact"), sub: check ? `${check} to check` : "accepted", ids, tone: `row${check ? " gb-check" : ""}`, sel: { type: "summary", id: s } });
    edges.push({ id: `s${s}`, source: `source|${s}`, target: `fact|${s}`, type: "arrow", data: { ids } }, { id: `f${s}`, source: `fact|${s}`, target: "total", type: "arrow", data: { ids } });
  });
  const missing = about.missing.length;
  const why = run.status === "blocked" ? "Research is paused" : ["collecting", "extracting"].includes(run.status) ? "Comes after the sources are read" : missing ? `${plural(missing, "job")} without a pay figure` : run.result ? run.result.incomplete ?? "Too little to work it out" : "Confirm the route, then calculate";
  box("total", X.total, cy, W.total, 64, { title: "No net worth yet", sub: why, ids: list, tone: "total", sel: about.missing[0] ? { type: "calc", id: about.missing[0].id } : undefined });
  ([[X.source, "Sources"], [X.fact, "Facts"], [X.total, "Net worth"]] as const).forEach(([x, label]) => nodes.push({ id: `head|${label}`, type: "head", position: { x, y: 0 }, data: { label }, selectable: false }));
  return { nodes, edges, w: X.total + W.total, h: TOP + list.length * pitch };
}

export default function RunGraph({ run, process, model, lit, selected, onSelect, onRetry, onCheck }: {
  run: Run; process: ProcessDef; model: Model | null;
  /** The amounts something open beside the graph is about. */
  lit: Set<string> | null;
  selected: Sel | null;
  onSelect: (s: Sel | null) => void;
  /** Given when the viewer may retry sources; each source box then shows a retry button. */
  onRetry?: SourceAct;
  /** Given to the person whose browser the research uses. */
  onCheck?: SourceAct;
}) {
  const [all, setAll] = useState(false);
  const [hover, setHover] = useState<string | null>(null);
  const g = useMemo(() => (model ? finished(run, process, model, all, selected) : underWay(run, process, selected)), [run, process, model, all, selected]);
  const [rf, setRf] = useState<ReactFlowInstance<GNode, Edge<ArrowData>> | null>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const shown = useMemo(() => {
    const ids = hover ? g.nodes.find((n) => n.id === hover)?.data : null;
    if (ids && "ids" in ids && ids.ids.length) return model && ids.ids.length === model.terms.length ? null : new Set(ids.ids);
    return lit && model && lit.size < model.terms.length ? lit : null;
  }, [hover, lit, g, model]);

  // Fit the whole graph; when it would get too small to read, start at the top and let the reader drag.
  useEffect(() => {
    const el = wrap.current;
    if (!rf || !el) return;
    const fit = () => {
      const { width, height } = el.getBoundingClientRect();
      if (!width || !height) return;
      const zoom = Math.max(0.7, Math.min(1.35, (width - 24) / g.w, (height - 20) / g.h));
      rf.setViewport({ x: Math.max(12, (width - g.w * zoom) / 2), y: Math.max(8, (height - g.h * zoom) / 2), zoom });
    };
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, [rf, g.w, g.h]);

  const act = (d: GNode["data"]) => { if ("ids" in d) { if (d.open) setAll(true); else if (d.sel) onSelect(d.sel); } };
  return (
    <div className="graph-wrap" ref={wrap}>
      <RetryCtx.Provider value={{ retry: onRetry, check: onCheck }}>
        <LitCtx.Provider value={shown}>
          <ReactFlow
            nodes={g.nodes} edges={g.edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes} onInit={setRf}
            minZoom={0.3} maxZoom={2} nodesConnectable={false} nodesDraggable={false} edgesFocusable={false}
            onNodeClick={(_, n) => act(n.data)}
            onNodeMouseEnter={(_, n) => setHover(n.id)} onNodeMouseLeave={() => setHover(null)}
            onKeyDown={(e) => { const id = (e.target as HTMLElement).dataset.id; const n = e.key === "Enter" && g.nodes.find((x) => x.id === id); if (n) act(n.data); }}
            onFocus={(e) => { const el = e.target as HTMLElement; if (el.dataset.id && el.matches(":focus-visible")) setHover(el.dataset.id); }} onBlur={() => setHover(null)}
            onPaneClick={() => onSelect(null)}
            proOptions={{ hideAttribution: true }} zoomOnScroll={false} preventScrolling={false} zoomOnDoubleClick={false}
          >
            <Controls showInteractive={false} fitViewOptions={{ padding: 0.04 }} />
          </ReactFlow>
        </LitCtx.Provider>
      </RetryCtx.Provider>
      {all && model && model.terms.length > MAX_ROWS && <button className="btn small graph-less" onClick={() => setAll(false)}>Show fewer amounts</button>}
    </div>
  );
}

export const factLabel = (f: Fact, p?: ProcessDef | null) => {
  const def = factKeyDef(p ?? null, f.key);
  const v = f.value as Record<string, unknown> | string;
  const kind = def?.label ?? f.key.replace(/_/g, " ");
  if (typeof v !== "object" || v === null) return kind;
  const name = (v.employer || v.company || v.name || v.label || v.list_name || v.method || v.section) as string | undefined;
  return name ? `${kind}: ${name}` : f.key.startsWith("fx.") ? `${kind}: ${f.key.slice(3)}` : kind;
};

/** The step of the text beside the picture: what it is about stays lit. */
export type Follow = { key: string; ids: string[]; mark: string | null };

/** Where each fact came from (its evidence's source, or "researcher"). */
export function factSource(run: Run, f: Fact): string {
  if (!f.evidence_id) return "researcher";
  return run.evidence.find((e) => e.id === f.evidence_id)?.source ?? "researcher";
}

export type Index = {
  calc: Map<string, CalcNode>;
  consumers: Map<string, string[]>; // calc id → calc ids that take it as input
  factsBySource: Map<string, Fact[]>;
  srcOfFact: Map<number, string>;
  citedBy: Map<number, string[]>; // fact id → calc ids citing it
};

export function graphIndex(run: Run, facts: Fact[] = run.facts.filter((f) => f.status !== "rejected")): Index {
  const calc = new Map((run.result?.nodes ?? []).map((n) => [n.id, n]));
  const consumers = new Map<string, string[]>();
  for (const n of calc.values()) for (const i of n.inputs) consumers.set(i, [...(consumers.get(i) ?? []), n.id]);
  const factsBySource = new Map<string, Fact[]>();
  const srcOfFact = new Map<number, string>();
  for (const f of facts) {
    const s = factSource(run, f);
    srcOfFact.set(f.id, s);
    factsBySource.set(s, [...(factsBySource.get(s) ?? []), f]);
  }
  const citedBy = new Map<number, string[]>();
  for (const n of calc.values())
    for (const e of n.evidence)
      if (e.startsWith("fact:")) {
        const id = Number(e.slice(5));
        citedBy.set(id, [...(citedBy.get(id) ?? []), n.id]);
      }
  return { calc, consumers, factsBySource, srcOfFact, citedBy };
}

/** The largest calculation step that rests on this source's facts alone (none when other sources were needed). */
export function ownContribution(ix: Index, src: string): CalcNode | null {
  const sourcesOf = new Map<string, Set<string>>();
  const visit = (id: string): Set<string> => {
    if (sourcesOf.has(id)) return sourcesOf.get(id)!;
    const out = new Set<string>();
    sourcesOf.set(id, out);
    const n = ix.calc.get(id);
    if (!n) return out;
    for (const e of n.evidence) if (e.startsWith("fact:")) out.add(ix.srcOfFact.get(Number(e.slice(5))) ?? "?");
    for (const i of n.inputs) {
      if (i.startsWith("source.")) continue;
      visit(i).forEach((s) => out.add(s));
    }
    return out;
  };
  const only = [...ix.calc.values()].filter((n) => {
    const s = visit(n.id);
    return s.size === 1 && s.has(src) && !!n.display && n.kind !== "info" && n.kind !== "missing";
  });
  const onlyIds = new Set(only.map((n) => n.id));
  const top = only.filter((n) => !(ix.consumers.get(n.id) ?? []).some((c) => onlyIds.has(c)));
  return top.length === 1 ? top[0] : null;
}
