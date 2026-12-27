// Moves small marks along SVG paths. Each path is sampled once into transform keyframes, so the browser's compositor
// runs the motion and the page's own script does nothing while it plays.
export type Stream = { path: SVGPathElement; count: number; ms: number; jitter: number; color?: string };

/** Starts the marks and returns what stops them. Still for reduced-motion settings; paused in a hidden tab. */
export function startMarks(layer: HTMLElement, streams: Stream[]): () => void {
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const playing: Animation[] = [];
  let seed = 7;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647; // the same picture every time
  for (const s of streams) {
    const frames = sample(s.path);
    for (let i = 0; i < s.count; i++) {
      const el = document.createElement("i");
      el.style.setProperty("--j", `${((rnd() - 0.5) * 2 * Math.max(0, s.jitter)).toFixed(1)}px`);
      if (s.color) el.style.setProperty("--c", s.color);
      el.append(document.createElement("b"));
      layer.append(el);
      playing.push(el.animate(frames, { duration: s.ms, iterations: Infinity, delay: (-s.ms * (i + rnd() * 0.7)) / s.count }));
    }
  }
  const follow = () => playing.forEach((a) => (document.hidden || calm.matches ? a.pause() : a.play()));
  follow();
  document.addEventListener("visibilitychange", follow);
  calm.addEventListener("change", follow);
  return () => {
    document.removeEventListener("visibilitychange", follow);
    calm.removeEventListener("change", follow);
    playing.forEach((a) => a.cancel());
    layer.replaceChildren();
  };
}

function sample(path: SVGPathElement): Keyframe[] {
  const len = path.getTotalLength();
  const n = Math.max(12, Math.round(len / 22));
  return Array.from({ length: n + 1 }, (_, i) => {
    const at = (len * i) / n;
    const p = path.getPointAtLength(at);
    const ahead = path.getPointAtLength(Math.min(len, at + 1));
    const behind = path.getPointAtLength(Math.max(0, at - 1));
    const turn = Math.atan2(ahead.y - behind.y, ahead.x - behind.x);
    return { transform: `translate(${p.x.toFixed(1)}px, ${p.y.toFixed(1)}px) rotate(${turn}rad)`, opacity: i === 0 || i === n ? 0 : 1, offset: i / n };
  });
}
