// The frame both views of a net worth share: which view, full screen, and the few lines around the picture.
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { cr, day } from "../format";
import { around, sourceNames, termsOf, type Model, type Part } from "../netWorth";
import type { RunState } from "../runState";
import type { ProcessDef, Run } from "../types";
import BeamView from "./BeamView";
import RunningView from "./RunningView";
import RunGraph, { type Follow, type Sel } from "./RunGraph";
import { FieldValue } from "./ui";

const KEY = "hub-net-worth-view";
const remembered = () => { try { return localStorage.getItem(KEY) === "graph"; } catch { return false; } };

export default function NetWorthPicture({ run, process, model, state, whatToDo, selected, follow, mayGraph, onSelect, onExplain, onMethod, onRetry, onCheck, need, panel }: {
  run: Run; process: ProcessDef; model: Model | null;
  /** How far research is; drawn until there is a result. */
  state: RunState;
  /** When it is paused: takes the place of what comes next. */
  whatToDo?: ReactNode;
  selected: Sel | null; follow: Follow | null;
  /** Researchers may swap the beams for the graph. */
  mayGraph: boolean;
  onSelect: (s: Sel | null) => void;
  onExplain?: () => void; onMethod?: () => void;
  onRetry?: (source: string) => Promise<unknown>; onCheck?: (source: string) => Promise<unknown>;
  /** What to do when there is no net worth: it takes the picture's place, or stands above the graph. */
  need?: ReactNode;
  /** The details or the step-by-step text; it lies over the picture, so it is there in full screen too. */
  panel: ReactNode;
}) {
  const [graph, setGraph] = useState(remembered);
  const [full, setFull] = useState(false);
  const [insideId, setInside] = useState<string | null>(null);
  const inside = model?.parts.find((p) => p.id === insideId) ?? null;
  const about = useMemo(() => around(run, process, model), [run, process, model]);
  const names = useMemo(() => sourceNames(run, process), [run, process]);
  const ready = !!run.result; // until then the picture shows how far the sources are
  const asGraph = ready && mayGraph && graph;
  const lit = useMemo(() => {
    if (!model) return null;
    const ids = selected ? (selected.type === "calc" || selected.type === "job" ? [selected.id] : selected.type === "fact" ? [`fact:${selected.id}`] : selected.type === "summary" ? [`source.${selected.id}`] : []) : follow?.mark ? [follow.mark] : follow?.ids ?? [];
    const t = termsOf(model, ids);
    return t.size ? t : null;
  }, [model, selected, follow]);

  const swap = () => { setGraph(!graph); try { localStorage.setItem(KEY, graph ? "beams" : "graph"); } catch { /* until the page closes */ } };
  // The whole page goes full screen and the picture covers it, so dialogs opened from the picture still show.
  const screen = async (on: boolean) => {
    setFull(on);
    try {
      if (on) await document.documentElement.requestFullscreen();
      else if (document.fullscreenElement) await document.exitFullscreen();
    } catch { /* refused: the picture fills the window instead */ }
  };
  useEffect(() => {
    const left = () => { if (!document.fullscreenElement) setFull(false); };
    document.addEventListener("fullscreenchange", left);
    return () => { document.removeEventListener("fullscreenchange", left); if (document.fullscreenElement) void document.exitFullscreen(); };
  }, []);
  const leave = () => {
    const id = insideId;
    setInside(null);
    requestAnimationFrame(() => document.querySelector<HTMLElement>(`[data-part="${CSS.escape(id ?? "")}"]`)?.focus({ preventScroll: true }));
  };
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || document.querySelector("[role=dialog], .modal")) return;
      if (panel) onSelect(null);
      else if (inside) leave();
      else if (full) void screen(false);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });

  const r = run.result;
  const fields = r ? process.summary_fields.filter((f) => r[f.key] != null && !(f.key === "ask_band" && r[f.key] === r.classification)) : [];
  const figure = fields.find((f) => f.primary), band = fields.find((f) => f.format === "class");
  const step = (key: string) => { const id = r?.explains?.[key]; return id ? () => onSelect({ type: "calc", id }) : undefined; };
  const line = (id?: string) => run.story?.flatMap((s) => s.lines).find((l) => l.node === id);
  const cls = process.result_classes.find((c) => c.id === r?.classification);
  const only = model?.parts.length === 1 ? model.parts[0] : null;
  const how = (p: Part) => p.between.map((n) => line(n.id)).filter((l) => !!l?.how);
  const end = inside && model && model.parts.length > 1 ? (
    <>
      <button className="end-figure" onClick={() => onSelect({ type: "calc", id: inside.id })}>{cr(inside.value)}</button>
      <strong>{inside.label}</strong>
      {how(inside).map((l) => <p key={l!.node}>{l!.label}: {l!.how}</p>)}
    </>
  ) : r && (
    <>
      {figure && <button className="end-figure" title="How this was worked out" onClick={step(figure.key)}>{cr(r[figure.key] as string)}</button>}
      <strong>{cls?.label ?? r.classification}</strong>
      {cls?.description && <p>{cls.description}{r.band_dual ? `. On the boundary: ${r.band_dual}` : ""}</p>}
      {r.headline_note && (onMethod ? <button className="link end-warn" onClick={onMethod}>{r.headline_note}</button> : <p className="end-warn">{r.headline_note}</p>)}
      {only && how(only).filter((l) => /×/.test(l!.how)).map((l) => <p key={l!.node}>{l!.label}: {l!.how}</p>)}
      <dl>{fields.filter((f) => f !== figure && f !== band).map((f) => (
        <div key={f.key}><dt>{f.label}</dt><dd><button className="link" onClick={step(f.key)}><FieldValue format={f.format} value={r[f.key]} process={process} /></button>{/×/.test(line(r.explains?.[f.key])?.how ?? "") && <small>{line(r.explains?.[f.key])!.how}</small>}{f.note && <small>{f.note}</small>}</dd></div>
      ))}</dl>
    </>
  );
  const open = (s: string, label = names.short(s)) => <button key={s} className="link" onClick={() => onSelect({ type: "job", id: `source.${s}` })}>{label}</button>;
  const list = (xs: ReactNode[]) => xs.flatMap((x, i) => (i ? [", ", x] : [x]));

  return (
    <section className={`nw${full ? " full" : ""}`} aria-label="Research picture">
      <div className="nw-bar">
        <div>
          {inside && !asGraph && model && model.parts.length > 1 ? <><button className="link" onClick={leave}>All of the net worth</button> › {inside.label}</>
            : asGraph ? <span className="muted">Arrows show what feeds what. Point at a box to follow it; click for the working.</span>
            : model ? <span className="muted">The thicker the beam, the more money it adds; the moving dots show where it goes. Click an amount for the working.</span>
            : ready ? null : <span className="muted">{state.rows.some((r) => r.moving) ? "The moving marks show what is being read now. " : "Nothing is being read now. "}{state.rows.some((r) => r.kind === "waiting") && "Dotted lines are still to come. "}Click a source for its details.</span>}
        </div>
        <div className="btn-row">
          {onExplain && <button className="btn small" onClick={onExplain}>Explain step by step</button>}
          {mayGraph && ready && <button className="btn small" onClick={swap}>{asGraph ? "Show as beams" : "Show as graph"}</button>}
          <button className="btn small" aria-pressed={full} onClick={() => void screen(!full)}>{full ? "Leave full screen" : "Full screen"}</button>
        </div>
      </div>
      {asGraph && need}
      <div className={`nw-stage${!ready ? ` running phase-${state.phase}` : asGraph ? " graph" : ""}`}>
        {!ready ? <RunningView state={state} whatToDo={whatToDo} showSteps={mayGraph} selected={selected} onSelect={onSelect} onRetry={onRetry} onCheck={onCheck} />
          : asGraph ? <RunGraph run={run} process={process} model={model} lit={lit} selected={selected} onSelect={onSelect} onRetry={onRetry} onCheck={onCheck} />
          : model ? <BeamView model={model} process={process} band={r?.classification ?? null} lit={lit} inside={inside} onInside={(p) => setInside(p?.id ?? null)} onSelect={onSelect} end={end} />
          : (
            <div className="nw-none">
              <h2>No net worth for this alum</h2>
              {need ?? (about.missing.length ? <>
                <p>The sources were read, but this is missing:</p>
                <ul>{about.missing.map((n) => <li key={n.id}><button className="link" onClick={() => onSelect({ type: "calc", id: n.id })}>{n.label}</button>: {n.display.replace(/^Missing: /, "")}</li>)}</ul>
                <p>Add it under Facts, then recalculate.</p>
              </> : <p>The sources gave too little to work one out.</p>)}
            </div>
          )}
        {panel && <div className="nw-panel">{panel}</div>}
      </div>
      <footer className="nw-foot">
        {!ready && [["not_applicable", "Does not apply to this alum"], ["switched_off", "Switched off"]].map(([why, label]) => {
          const those = state.aside.filter((a) => a.why === why);
          return those.length > 0 && <p key={why}><strong>{label}:</strong> {list(those.map((a) => open(a.source)))}.</p>;
        })}
        {about.info.length > 0 && <p><strong>Not counted:</strong> {about.info.map((n) => `${n.label}, ${n.display}`).join("; ")}. {run.story?.find((s) => s.lines.some((l) => l.node === about.info[0].id))?.text}</p>}
        {ready && about.trouble.length > 0 && <p className="end-warn"><strong>Could not be read:</strong> {list(about.trouble.map((s) => open(s)))}.</p>}
        {ready && about.background.length > 0 && <p><strong>Read, but added no money:</strong> {list(about.background.map((b) => open(b.id)))}.</p>}
        {ready && about.empty.length > 0 && <p><strong>Nothing found in {about.empty.length} more:</strong> {list(about.empty.map((s) => open(s)))}.</p>}
        {about.fx && <p className="nw-fx">Converted to rupees at {about.fx.label}{about.fx.at ? `, ${day(about.fx.at)}` : ""}: {about.fx.rates.join(", ")}.</p>}
      </footer>
    </section>
  );
}
