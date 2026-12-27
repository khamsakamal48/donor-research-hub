// The one picture of the pipeline: sources come in as plain light, research is the slit they pass through, and the
// results come out in the colour of their band. A source leaves the picture when everyone in it is researched.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { startMarks, type Stream } from "../flow";
import { num } from "../format";
import { classColor } from "../process";
import type { Funnel, ProcessDef } from "../types";

const SHOWN = 5; // more sources than this: the largest ones, and a link to the rest
const NO_DATA = "Insufficient data";

type Point = [number, number];
/** Sources gather towards the slit; results fan out from it. */
function curve([x0, y0]: Point, [x1, y1]: Point, out: boolean) {
  const k = x1 - x0;
  return out
    ? `C${x0 + k * 0.35} ${y0 + (y1 - y0) * 0.72} ${x0 + k * 0.72} ${y1} ${x1} ${y1}`
    : `C${x0 + k * 0.62} ${y0} ${x0 + k * 0.72} ${y1} ${x1} ${y1}`;
}
function back([x0, y0]: Point, [x1, y1]: Point, out: boolean) {
  const k = x1 - x0;
  return out
    ? `C${x0 + k * 0.72} ${y1} ${x0 + k * 0.35} ${y0 + (y1 - y0) * 0.72} ${x0} ${y0}`
    : `C${x0 + k * 0.72} ${y1} ${x0 + k * 0.62} ${y0} ${x0} ${y0}`;
}
const ribbon = (a: Point, ha: number, b: Point, hb: number, out: boolean) => {
  const up = (p: Point, h: number): Point => [p[0], p[1] - h / 2];
  const down = (p: Point, h: number): Point => [p[0], p[1] + h / 2];
  return `M${up(a, ha)}${curve(up(a, ha), up(b, hb), out)}L${down(b, hb)}${back(down(a, ha), down(b, hb), out)}Z`;
};

/** Every class the process defines, then those without a figure. */
export function resultRows(p: ProcessDef, byClass: Funnel["by_class"]) {
  const n = (id: string) => byClass.filter((b) => b.ready && b.classification === id).reduce((t, b) => t + b.n, 0);
  const known = p.result_classes.map((c) => ({ id: c.id, label: c.label, note: c.description, n: n(c.id), to: `/banding?classification=${encodeURIComponent(c.id)}` }));
  const extra = byClass.filter((b) => b.ready && b.classification !== NO_DATA && !p.result_classes.some((c) => c.id === b.classification));
  return [
    ...known,
    ...extra.map((b) => ({ id: b.classification, label: b.classification, note: "From an earlier method", n: b.n, to: `/banding?classification=${encodeURIComponent(b.classification)}` })),
    { id: NO_DATA, label: "Not enough data", note: "No figure yet", n: n(NO_DATA), to: `/alumni?classification=${encodeURIComponent(NO_DATA)}` },
  ];
}

export default function SourceFlow({ data, process }: { data: Funnel; process: ProcessDef }) {
  const stage = useRef<HTMLElement>(null);
  const marks = useRef<HTMLDivElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  const [W, setW] = useState(0);
  useLayoutEffect(() => {
    const el = stage.current!;
    const ro = new ResizeObserver(() => setW(el.clientWidth));
    ro.observe(el);
    setW(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  const c = data.counts;
  const all = data.sources.filter((s) => s.people > 0).map((s) => ({ ...s, left: s.people - s.researched }));
  const feeding = all.filter((s) => s.left > 0).sort((a, b) => b.left - a.left);
  const over = all.filter((s) => s.left === 0);
  const live = feeding.slice(0, SHOWN);
  const rows = resultRows(process, data.by_class);

  // ---- where everything goes
  const H = 430;
  const wide = W > 1000;
  const xs = 270, xm = W * 0.47, xe = W - 330, mid = H / 2;
  const left = live.reduce((t, s) => t + s.left, 0);
  // thickness = alumni still to research; the thinnest stays visible, the exact number stands beside it
  const raw = live.map((s) => Math.max(4, (124 * s.left) / Math.max(1, left)));
  const slitIn = raw.reduce((t, h) => t + h, 0);
  let at = mid - slitIn / 2;
  const sources = live.map((s, i) => {
    const h = raw[i], y = live.length === 1 ? mid : 76 + ((H - 164) * i) / (live.length - 1), m = at + h / 2;
    at += h;
    return { s, h, y, m, path: ribbon([xs, y], h, [xm, m], h, false), line: `M${xs} ${y}${curve([xs, y], [xm, m], false)}` };
  });
  const gap = (H - 110) / Math.max(1, rows.length - 1);
  const most = Math.max(1, ...rows.map((r) => r.n));
  const per = Math.min(6, (gap * 0.86) / most); // pixels for each person, with a few results as with many
  const inSlit = Math.min(8, 120 / Math.max(1, c.ready));
  let from = mid - (c.ready * inSlit) / 2;
  const results = rows.map((r, i) => {
    const y = 40 + gap * i, h = r.n * inSlit, m = from + h / 2, h2 = Math.max(6, r.n * per);
    from += h;
    return { r, y, h, h2, m, color: classColor(process, r.id), path: ribbon([xm + 3, m], h, [xe, y], h2, true), line: `M${xm} ${m}${curve([xm, m], [xe, y], true)}` };
  });

  // ---- the marks: people moving through. They restart only when the picture itself changes.
  const shape = JSON.stringify([wide, sources.map((s) => s.line), results.map((r) => [r.r.n > 0, r.line])]);
  useEffect(() => {
    if (!wide || !svg.current || !marks.current) return;
    const lines = [...svg.current.querySelectorAll<SVGPathElement>("path[data-line]")];
    const streams: Stream[] = lines.map((path) => {
      const h = Number(path.dataset.h), out = path.dataset.line === "out";
      return { path, count: Math.round(out ? Math.min(14, 3 + h / 6) : Math.min(36, 4 + h / 3)), ms: out ? 5600 : 4600, jitter: out ? h / 3 : h / 2 - 3, color: path.dataset.color };
    });
    return startMarks(marks.current, streams);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shape]);

  return (
    <section ref={stage} className="ov-stage" aria-label="Where alumni come from, and what research found" style={wide ? { height: H } : undefined}>
      {wide && (
        <svg ref={svg} aria-hidden>
          <defs>
            <linearGradient id="ov-in" gradientUnits="userSpaceOnUse" x1={xs} x2={xm} y1={0} y2={0}>
              <stop offset="0" style={{ stopColor: "var(--ink)", stopOpacity: 0.05 }} /><stop offset="1" style={{ stopColor: "var(--ink)", stopOpacity: 0.34 }} />
            </linearGradient>
            {results.map((r, i) => (
              <linearGradient key={r.r.id} id={`ov-out-${i}`} gradientUnits="userSpaceOnUse" x1={xm} x2={xe} y1={0} y2={0}>
                <stop offset="0" style={{ stopColor: r.color, stopOpacity: 0.62 }} /><stop offset="1" style={{ stopColor: r.color, stopOpacity: 0.16 }} />
              </linearGradient>
            ))}
          </defs>
          {sources.map((s) => (
            <g key={s.s.id}><path d={s.path} fill="url(#ov-in)" /><path d={s.line} data-line="in" data-h={s.h} fill="none" /></g>
          ))}
          {results.map((r, i) => r.r.n > 0 && (
            <g key={r.r.id}>
              <path d={r.path} fill={`url(#ov-out-${i})`} />
              <path d={`M${xe} ${r.y - r.h2 / 2}V${r.y + r.h2 / 2}`} style={{ stroke: r.color }} strokeWidth={4} />
              <path d={r.line} data-line="out" data-h={r.h2} data-color={r.color} fill="none" />
            </g>
          ))}
          <path className="ov-slit" d={`M${xm} 40V${H - 78}`} strokeWidth={1.5} opacity={0.5} />
          <path className="ov-slit" d={`M${xm} ${mid - 66}V${mid + 66}`} strokeWidth={5} strokeLinecap="round" />
        </svg>
      )}
      <div ref={marks} className="ov-marks" aria-hidden />
      {live.length > 0 && <h2 className="ov-cap">Still to research, by source</h2>}
      <ul className="ov-sources">
        {sources.map((s) => (
          <li key={s.s.id} style={wide ? { top: s.y } : undefined}>
            <Link to={`/alumni?source=${encodeURIComponent(s.s.id)}`}>
              <strong>{s.s.label}</strong>
              <span><em>{num(s.s.left)}</em> left of {num(s.s.people)}</span>
            </Link>
          </li>
        ))}
      </ul>
      {!all.length && <p className="ov-none">No source has been loaded yet. <Link to="/sources">Add one</Link></p>}
      <Link className="ov-mid" to="/research?stage=under_way" style={wide ? { left: xm, top: H - 66 } : undefined}>
        <strong>{c.under_way ? `${num(c.under_way)} in research` : "Nobody in research now"}</strong>
        <span>{num(c.not_started)} waiting for their turn</span>
      </Link>
      {wide && live.length > 0 && <p className="ov-key">Thicker means more alumni. The marks show the path they take.</p>}
      {(over.length > 0 || feeding.length > SHOWN) && (
        <p className="ov-gone">
          {feeding.length > SHOWN && <Link to="/sources">{feeding.length - SHOWN} smaller {feeding.length - SHOWN === 1 ? "source" : "sources"} not drawn</Link>}
          {feeding.length > SHOWN && over.length > 0 && ". "}
          {over.length > 2 ? <Link to="/sources">{over.length} sources finished</Link> : over.map((s) => `${s.label}: all ${num(s.people)} researched`).join(". ")}
        </p>
      )}
      <h2 className="ov-cap" style={wide ? { left: xe + 76 } : undefined}>Researched, by band</h2>
      <ul className="ov-results">
        {results.map((r) => (
          <li key={r.r.id} className={r.r.n ? "" : "zero"} style={wide ? { left: xe + 6, top: r.y } : undefined}>
            <Link to={r.r.to} title={r.r.note}><em>{num(r.r.n)}</em><strong>{r.r.label}</strong><span>{r.r.note.split(";")[0]}</span></Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
