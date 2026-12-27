// How a net worth adds up, as beams: the thicker the beam, the more rupees. Sources on the left, the net worth on the
// right. A part made of several amounts opens in place.
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { startBeams, type Beam, type Beams } from "../beams";
import { cr } from "../format";
import type { Model, Part, Term } from "../netWorth";
import { classColor } from "../process";
import type { ProcessDef } from "../types";
import type { Sel } from "./RunGraph";

export const partColor = (m: Model, p: Part) => `var(--part-${(m.parts.findIndex((x) => x.id === p.id) % 4) + 1})`;

const BEHIND_WORDS = 0.5;

type Slot = { value: number; h: number; y: number; min: number }; // min: the room its label needs
type Item = Slot & { id: string; ids: string[]; terms: Term[]; key: string; color: string };

/** Give every item in a column a place: as tall as its money, but never too small to read. One scale for all columns. */
function place(cols: Slot[][], H: number) {
  const need = (u: number) => Math.max(...cols.map((c) => c.reduce((t, n) => t + Math.max(n.min, n.value * u + 16), 0)));
  let lo = 0, hi = H;
  for (let i = 0; i < 40; i++) { const m = (lo + hi) / 2; if (need(m) > H) hi = m; else lo = m; }
  for (const c of cols) {
    const s = c.map((n) => Math.max(n.min, n.value * lo + 16));
    const free = Math.max(0, H - s.reduce((a, b) => a + b, 0)) / c.length;
    let y = 0;
    c.forEach((n, i) => { n.h = n.value * lo; n.y = y + (s[i] + free) / 2; y += s[i] + free; });
  }
  return lo;
}

export function layout(m: Model, inside: Part | null, W: number, H: number, bandColor: string) {
  const item = (id: string, key: string, terms: Term[], color: string, min = inside ? 40 : 62): Item => ({ min, id, key, terms, ids: terms.map((t) => t.id), value: terms.reduce((a, t) => a + t.value, 0), color, h: 0, y: 0 });
  const rows = inside ? inside.terms.map((t) => item(t.id, t.sourceKey, [t], partColor(m, inside))) : m.groups.map((g) => item(g.id, g.sourceKey, g.terms, partColor(m, g.part)));
  const srcs = m.sources.map((s) => item(s.key, s.key, inside ? s.terms.filter((t) => inside.terms.includes(t)) : s.terms, "")).filter((s) => s.terms.length);
  const parts = inside ? [] : m.parts.map((p) => item(p.id, p.id, p.terms, partColor(m, p), p.label.length > 22 ? 92 : 74));
  const u = place([srcs, rows, ...(parts.length ? [parts] : [])], H);
  const xs = 190, x1 = W * (inside ? 0.28 : 0.262), wm = inside ? Math.min(400, W * 0.3) : 196, x2 = x1 + wm + 14, x3 = W * 0.525, x4 = x3 + 200, slit = W * 0.765;
  const beams: Beam[] = [];
  const edges: { x: number; y: number; h: number; ids: string[]; color: string }[] = [];
  const beam = (x0: number, y0: number, xb: number, y1: number, h: number, ids: string[], to: string, seed: number, from = to, strength = 1) => beams.push({ x0, y0, x1: xb, y1, h: Math.max(h, 2), from, to, ids, seed, strength });
  // The beam goes on, faintly, behind the words between two of its ends.
  const through = (x0: number, xb: number, n: Item, seed: number) => beam(x0, n.y, xb, n.y, n.h, n.ids, n.color, seed, n.color, n.h < 12 ? 1 : BEHIND_WORDS); // a hairline needs its full strength to be seen
  const edge = (x: number, n: Item, color = "var(--ink)") => edges.push({ x, y: n.y, h: Math.max(n.h, 3), ids: n.ids, color });
  const out = new Map(srcs.map((s) => [s.key, s.y - s.h / 2])), into = new Map(parts.map((p) => [p.id, p.y - p.h / 2]));
  srcs.forEach((s) => edge(xs, s));
  const all = (inside?.value ?? m.value) * u, cy = H / 2;
  let sy = cy - all / 2;
  rows.forEach((r, i) => {
    const y0 = out.get(r.key)!;
    beam(xs, y0 + r.h / 2, x1, r.y, r.h, r.ids, r.color, i, "var(--source)");
    through(x1, x2, r, i);
    out.set(r.key, y0 + r.h);
    edge(x1, r); edge(x2, r);
    if (inside) { beam(x2, r.y, slit, sy + r.h / 2, r.h, r.ids, r.color, i); sy += r.h; return; }
    const part = m.groups[i].part.id, py = into.get(part)!;
    beam(x2, r.y, x3, py + r.h / 2, r.h, r.ids, r.color, i);
    into.set(part, py + r.h);
  });
  parts.forEach((p, i) => {
    through(x3, x4, p, 20 + i);
    edge(x3, p, p.color); edge(x4, p, p.color);
    beam(x4, p.y, slit, sy + p.h / 2, p.h, p.ids, p.color, 20 + i); sy += p.h;
  });
  const h = Math.max(all, 8), xe = slit + 58, end = inside && m.parts.length > 1 ? partColor(m, inside) : bandColor;
  beam(slit + 3, cy, xe, cy, h, m.terms.map((t) => t.id), end, 40);
  edges.push({ x: xe, y: cy, h, ids: [], color: end });
  return { srcs, rows, parts, beams, edges, slit, cy, h, xe, x1, x3, wm };
}

const ribbon = (b: Beam) => {
  const c = (x0: number, y0: number, x1: number, y1: number) => `C${(x0 + x1) / 2} ${y0} ${(x0 + x1) / 2} ${y1} ${x1} ${y1}`, h = b.h / 2;
  return `M${b.x0} ${b.y0 - h}${c(b.x0, b.y0 - h, b.x1, b.y1 - h)}V${b.y1 + h}${c(b.x1, b.y1 + h, b.x0, b.y0 + h)}Z`;
};

export default function BeamView({ model: m, process, band, lit, inside, onInside, onSelect, end }: {
  model: Model; process: ProcessDef; band: string | null;
  /** The amounts to keep lit because something about them is open beside the picture. */
  lit: Set<string> | null;
  inside: Part | null; onInside: (p: Part | null) => void;
  onSelect: (s: Sel) => void;
  /** What stands at the end of the picture. */
  end: ReactNode;
}) {
  const stage = useRef<HTMLDivElement>(null);
  const beams = useRef<Beams | null>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [plain, setPlain] = useState(false);
  const [hover, setHover] = useState<string | null>(null); // ids of the item pointed at, joined
  const shown = inside ?? (m.parts.length === 1 ? m.parts[0] : null); // a single part needs no column of its own
  const wide = size.w > 900;

  useLayoutEffect(() => {
    const el = stage.current!;
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    setSize({ w: el.clientWidth, h: el.clientHeight });
    return () => ro.disconnect();
  }, []);
  const L = useMemo(() => (wide && size.h > 0 ? layout(m, shown, size.w, size.h, band ? classColor(process, band) : "var(--ink)") : null), [m, shown, size.w, size.h, wide, band, process]);

  useEffect(() => {
    if (!wide || plain) return;
    beams.current = startBeams(stage.current!, () => setPlain(true));
    if (!beams.current) setPlain(true);
    return () => { beams.current?.stop(); beams.current = null; };
  }, [wide, plain]);
  useEffect(() => { if (L) beams.current?.show(L.beams, size.w, size.h); }, [L, plain, size.w, size.h]);
  const on = useMemo(() => (hover ? new Set(hover.split("\n")) : lit && lit.size < m.terms.length ? lit : null), [hover, lit, m]);
  useEffect(() => beams.current?.light(on), [on, L, plain]);
  useEffect(() => setHover(null), [shown]);

  const off = (ids: string[]) => (on && ids.length && !ids.some((i) => on.has(i)) ? " off" : "");
  const watch = (ids: string[]) => ({
    onPointerEnter: () => setHover(ids.join("\n")), onPointerLeave: () => setHover(null),
    onFocus: (e: React.FocusEvent) => e.target.matches(":focus-visible") && setHover(ids.join("\n")), onBlur: () => setHover(null),
  });
  const at = (left: number, top: number, width: number) => (wide ? { left, top, maxWidth: width } : undefined);
  const sources = m.sources.filter((s) => !shown || s.terms.some((t) => shown.terms.includes(t)));
  const openPart = (p: Part) => (p.terms.length > 1 ? onInside(p) : onSelect({ type: "calc", id: p.terms[0].id }));
  const row = (id: string) => L?.rows.find((r) => r.id === id);

  return (
    <div ref={stage} className={`beam-stage${wide ? "" : " narrow"}${plain ? " plain" : ""}`} role="group" aria-label="How the net worth adds up">
      {L && (
        <svg aria-hidden>
          {plain && L.beams.map((b, i) => <path key={i} d={ribbon(b)} className={`ribbon${off(b.ids)}`} style={{ fill: b.to, fillOpacity: b.strength }} />)}
          {L.edges.map((e, i) => <path key={i} d={`M${e.x} ${e.y - e.h / 2}V${e.y + e.h / 2}`} className={off(e.ids)} style={{ stroke: e.color }} strokeWidth={2} />)}
          <path d={`M${L.slit} ${L.cy - L.h / 2 - 4}V${L.cy + L.h / 2 + 4}`} className="beam-slit" />
        </svg>
      )}
      {sources.map((s) => {
        const ids = s.terms.map((t) => t.id);
        return (
          <button key={s.key} className={`bn bn-source${off(ids)}`} style={at(0, L?.srcs.find((x) => x.id === s.key)?.y ?? 0, 182)} {...watch(ids)}
            onClick={() => s.ids[0] && s.ids[0] !== "researcher" && onSelect({ type: "summary", id: s.ids[0] })}>
            <strong>{s.label}</strong><span>{s.facts} {s.facts === 1 ? "fact" : "facts"} used</span>
          </button>
        );
      })}
      {shown
        ? shown.terms.map((t) => (
            <button key={t.id} className={`bn bn-term${off([t.id])}`} style={at(L ? L.x1 + 6 : 0, row(t.id)?.y ?? 0, L?.wm ?? 0)} {...watch([t.id])} onClick={() => onSelect({ type: "calc", id: t.id })}>
              <em>{cr(t.raw)}</em><strong title={t.name}>{t.name}</strong><span title={t.how}>{t.how}</span>
            </button>
          ))
        : m.groups.map((g) => {
            const ids = g.terms.map((t) => t.id);
            return (
              <button key={g.id} className={`bn bn-group${off(ids)}`} style={at(L ? L.x1 + 6 : 0, row(g.id)?.y ?? 0, L?.wm ?? 0)} {...watch(ids)} onClick={() => (g.terms.length > 1 ? onInside(g.part) : onSelect({ type: "calc", id: g.terms[0].id }))}>
                <strong title={g.label}>{g.label}</strong><span>{cr(g.value)}{g.sub && ` ${g.sub}`}</span>
              </button>
            );
          })}
      {!shown && m.parts.map((p) => {
        const ids = p.terms.map((t) => t.id);
        return (
          <button key={p.id} data-part={p.id} className={`bn bn-part${off(ids)}`} style={at(L ? L.x3 + 6 : 0, L?.parts.find((x) => x.id === p.id)?.y ?? 0, 188)} {...watch(ids)} onClick={() => openPart(p)}>
            <em>{cr(p.value)}</em><strong>{p.label}</strong><span className="bn-open">{p.terms.length > 1 ? `See its ${p.terms.length} amounts` : "See how"}</span>
          </button>
        );
      })}
      <div className="beam-end" style={L ? { left: L.xe + 16, top: L.cy, width: size.w - L.xe - 16 } : undefined}>{end}</div>
    </div>
  );
}
