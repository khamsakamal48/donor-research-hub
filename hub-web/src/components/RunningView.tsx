// Research that is under way, or stopped: every source on the left, and marks moving only from those being read now.
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { startMarks } from "../flow";
import { ago, plural, type RunState } from "../runState";
import { StepLine } from "./LookupTrail";
import type { Sel } from "./RunGraph";
import { ActionButton } from "./ui";

/** How long ago, kept right by itself: a slow page must not keep saying "just now". */
function Ago({ at }: { at: string }) {
  const [, tick] = useState(0);
  useEffect(() => {
    const t = setInterval(() => tick((n) => n + 1), 5000);
    return () => clearInterval(t);
  }, []);
  return <span className="muted"> {ago(at)}</span>;
}

type Act = (source: string) => Promise<unknown>;

export default function RunningView({ state, whatToDo, showSteps, selected, onSelect, onRetry, onCheck }: {
  state: RunState;
  whatToDo?: ReactNode;
  /** Researchers see what Claude is doing; others see how far it is. */
  showSteps: boolean;
  selected: Sel | null;
  onSelect: (s: Sel) => void;
  onRetry?: Act; onCheck?: Act;
}) {
  const box = useRef<HTMLDivElement>(null), svg = useRef<SVGSVGElement>(null), marks = useRef<HTMLDivElement>(null);
  const [{ W, H }, setSize] = useState({ W: 0, H: 0 });
  useLayoutEffect(() => {
    const el = box.current!, read = () => setSize({ W: el.clientWidth, H: el.clientHeight });
    const ro = new ResizeObserver(read);
    ro.observe(el);
    read();
    return () => ro.disconnect();
  }, []);

  const { rows } = state, wide = W > 820;
  const xs = 388, slit = Math.round(W * 0.64), cy = H / 2, gap = Math.min(11, 260 / Math.max(1, rows.length));
  const lines = rows.map((r, i) => {
    const y = (H / rows.length) * (i + 0.5), ye = cy + (i - (rows.length - 1) / 2) * gap, xm = (xs + slit) / 2, h = 4;
    const curve = (a: number, b: number, to: number) => `C${xm} ${a} ${xm} ${b} ${to} ${b}`;
    return { r, y, line: `M${xs} ${y}${curve(y, ye, slit)}`, beam: `M${xs} ${y - h}${curve(y - h, ye - h, slit)}V${ye + h}${curve(ye + h, y + h, xs)}Z` };
  });

  const shape = wide && H ? JSON.stringify(lines.filter((l) => l.r.moving).map((l) => l.line)) : "";
  useEffect(() => {
    if (!shape || shape === "[]" || !svg.current || !marks.current) return;
    const paths = [...svg.current.querySelectorAll<SVGPathElement>("path[data-moving]")];
    return startMarks(marks.current, paths.map((path) => ({ path, count: 9, ms: 2800, jitter: 3 })));
  }, [shape]);

  return (
    <div ref={box} className={`beam-stage rw${wide ? "" : " narrow"}`} style={{ ["--rows" as string]: rows.length }}>
      {wide && H > 0 && (
        <svg ref={svg} aria-hidden>
          <defs>{(["found", "none", "reading"] as const).map((k) => (
            <linearGradient key={k} id={`rw-${k}`} gradientUnits="userSpaceOnUse" x1={xs} x2={slit} y1={0} y2={0}>
              {(k === "found" ? [0.3, 0.55] : k === "none" ? [0.1, 0.16] : [0.14, 0.24]).map((o, i) => <stop key={i} offset={i} style={{ stopColor: "var(--source)", stopOpacity: o }} />)}
            </linearGradient>
          ))}</defs>
          {lines.map(({ r, y, line, beam }) => (
            <g key={r.source}>
              {r.kind === "stuck" ? <><path className="rw-stop" d={`M${xs} ${y}H${xs + 70}`} strokeWidth={3} /><path className="rw-stop" d={`M${xs + 74} ${y - 8}V${y + 8}`} strokeWidth={4} /></>
                : r.kind === "waiting" ? <path className="rw-wait" d={line} />
                : <path d={beam} fill={`url(#rw-${r.moving ? "reading" : r.kind})`} />}
              {r.moving && <path d={line} data-moving fill="none" />}
            </g>
          ))}
          <path className="beam-slit" d={`M${slit} ${cy - 92}V${cy + 92}`} opacity={state.phase === "paused" ? 0.35 : 1} />
        </svg>
      )}
      <div ref={marks} className="ov-marks" aria-hidden />
      <ul className="rw-rows" aria-label="Sources">
        {lines.map(({ r, y }) => {
          const check = r.job.state === "needs_human" && !!onCheck, act = check ? onCheck : r.kind === "stuck" && r.job.state !== "waiting" ? onRetry : undefined;
          return (
            <li key={r.source} className={`rw-${r.moving ? "reading" : r.kind}`} style={wide ? { top: y } : undefined}>
              <button className="rw-row" aria-pressed={selected?.type === "job" && selected.id === `source.${r.source}`} title={r.job.last_error ?? r.job.detail ?? undefined} onClick={() => onSelect({ type: "job", id: `source.${r.source}` })}>
                <strong>{r.label}</strong><span>{r.note}</span>
              </button>
              {act && <ActionButton className="btn small" onClick={() => act(r.source)}>{check ? "Pass the check" : "Retry"}</ActionButton>}
            </li>
          );
        })}
      </ul>
      <div className="beam-end rw-end" style={wide ? { left: slit + 30, top: cy, width: W - slit - 40 } : undefined}>
        <span className="rw-count">{state.done} of {rows.length}</span>
        <strong>sources done</strong>
        {(state.facts > 0 || state.pages > 0) && <p>{state.facts > 0 ? `${plural(state.facts, "fact")} found so far` : `${plural(state.pages, "page")} saved so far`}</p>}
        {whatToDo ?? <p>{state.next}</p>}
        {showSteps && state.doing.length > 0 && (
          <section className="rw-doing" aria-label="What Claude is doing">
            <h3>What Claude is doing</h3>
            {state.doing.slice(0, 3).map((d) => (
              <div key={d.sources[0]}>
                <button className="link" onClick={() => onSelect({ type: "job", id: `source.${d.sources[0]}` })}>{d.label}</button>
                {d.step.at && <Ago at={d.step.at} />}
                <p><StepLine step={d.step} /></p>
              </div>
            ))}
          </section>
        )}
      </div>
    </div>
  );
}
