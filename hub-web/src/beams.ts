// The dot matrix: each beam is a still grid of dots that lights up in waves, moving from the source to the net worth.
// Drawn by the graphics chip with plain WebGL2, so the page itself does almost nothing while it plays.
export type Beam = { x0: number; y0: number; x1: number; y1: number; h: number; from: string; to: string; ids: string[];
  /** The same seed on two beams that meet makes the waves run on from one into the other. */
  seed: number;
  /** Fainter where it passes behind words. */
  strength: number };
export type Beams = { show: (beams: Beam[], w: number, h: number) => void; light: (ids: Set<string> | null) => void; stop: () => void };

const VS = `#version 300 es
uniform vec4 uP; uniform float uH; uniform vec2 uSize; out vec2 q; out float k;
void main() { float t = float(gl_VertexID / 2) / 48.0, u = 1.0 - t, side = float(gl_VertexID % 2);
  float x = mix(uP.x, uP.z, 1.5 * u * u * t + 1.5 * u * t * t + t * t * t), y = mix(uP.y, uP.w, 3.0 * u * t * t + t * t * t);
  q = vec2(x, side * uH); k = t; vec2 c = vec2(x, y + (side - 0.5) * uH) / uSize * 2.0 - 1.0; gl_Position = vec4(c.x, -c.y, 0, 1); }`;
const FS = `#version 300 es
precision highp float; in vec2 q; in float k; out vec4 o;
uniform float uH, uT, uSeed, uDim, uLight; uniform vec3 uA, uB;
float h2(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p) { vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(h2(i), h2(i + vec2(1, 0)), f.x), mix(h2(i + vec2(0, 1)), h2(i + vec2(1, 1)), f.x), f.y); }
void main() {
  vec3 c; float a, v = q.y / uH, s = q.x;
  float n = max(1.0, floor(uH / 8.0)); vec2 cell = vec2(floor(s / 8.0), floor(v * n)), f = vec2(fract(s / 8.0) - 0.5, fract(v * n) - 0.5) * vec2(8.0, uH / n);
  float w = noise(vec2(cell.x * 0.13 - uT * 1.15, cell.y * 0.11 + uSeed)) * 0.75 + 0.25 * noise(vec2(cell.x * 0.4 - uT * 2.0, cell.y * 0.5));
  w = smoothstep(0.32, 0.78, w); float R = min(mix(1.5, 3.1, w), uH / n * 0.5);
  a = (1.0 - smoothstep(R - 0.5, R + 0.5, length(f))) * mix(uLight > 0.5 ? 0.6 : 0.5, 1.0, w);
  float kc = k - f.x * dFdx(k) / max(dFdx(q.x), 1e-4);      // each dot is either plain or coloured, so no colour is muddied by mixing
  c = h2(cell + 17.0) < smoothstep(0.1, 0.75, kc) ? uB : uA;
  if (uLight < 0.5) c = mix(c, vec3(1), w * w * 0.35);      // on a light page a lit dot is the pure colour
  a = clamp(a, 0.0, 1.0) * uDim; o = vec4(clamp(c, 0.0, 1.0) * a, a);
}`;

function rgb(color: string): number[] {
  const e = document.createElement("i");
  e.style.color = color;
  document.body.append(e);
  const v = getComputedStyle(e).color.match(/[\d.]+/g)!.slice(0, 3).map((x) => Number(x) / 255);
  e.remove();
  return v;
}

/** Null when the browser cannot draw this way; plain beams are shown instead. */
export function startBeams(host: HTMLElement, lost: () => void): Beams | null {
  const cv = document.createElement("canvas");
  cv.setAttribute("aria-hidden", "true");
  const gl = cv.getContext("webgl2", { antialias: true, premultipliedAlpha: true, powerPreference: "low-power" });
  if (!gl) return null;
  const pr = gl.createProgram()!;
  for (const [type, src] of [[gl.VERTEX_SHADER, VS], [gl.FRAGMENT_SHADER, FS]] as const) {
    const s = gl.createShader(type)!;
    gl.shaderSource(s, src);
    gl.compileShader(s);
    gl.attachShader(pr, s);
  }
  gl.linkProgram(pr);
  if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) return null;
  gl.useProgram(pr);
  const at = Object.fromEntries(["uP", "uH", "uSize", "uT", "uSeed", "uDim", "uLight", "uA", "uB"].map((n) => [n, gl.getUniformLocation(pr, n)]));
  gl.bindVertexArray(gl.createVertexArray());
  gl.enable(gl.BLEND);
  gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
  host.prepend(cv);

  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  let list: (Beam & { a: number[]; b: number[]; dim: number })[] = [];
  let lit: Set<string> | null = null;
  let raf = 0, rest = 0, clock = 0, last = 0, over = false;

  const draw = (now: number) => {
    const step = Math.min(60, now - last);
    last = now;
    if (!calm.matches) clock += step / 1000;
    gl.uniform1f(at.uT, clock);
    gl.clear(gl.COLOR_BUFFER_BIT);
    let easing = false;
    list.forEach((b) => {
      const to = lit && !b.ids.some((x) => lit!.has(x)) ? 0.14 : 1;
      b.dim += (to - b.dim) * Math.min(1, step / 70);
      if (Math.abs(to - b.dim) > 0.01) easing = true;
      else b.dim = to;
      gl.uniform4f(at.uP, b.x0, b.y0, b.x1, b.y1);
      gl.uniform1f(at.uH, b.h);
      gl.uniform1f(at.uSeed, b.seed * 1.7);
      gl.uniform1f(at.uDim, b.dim * b.strength);
      gl.uniform3fv(at.uA, b.a);
      gl.uniform3fv(at.uB, b.b);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 98);
    });
    if (calm.matches && !easing) raf = 0; // reduced motion: draw once, then rest
    else rest = window.setTimeout(() => { raf = requestAnimationFrame(draw); }, 24); // about 30 a second: plenty for a slow drift
  };
  const go = () => {
    cancelAnimationFrame(raf);
    clearTimeout(rest);
    raf = 0;
    if (over || !list.length || document.hidden) return;
    last = performance.now();
    raf = requestAnimationFrame(draw);
  };
  const colours = () => {
    const seen: Record<string, number[]> = {};
    list.forEach((b) => { b.a = seen[b.from] ??= rgb(b.from); b.b = seen[b.to] ??= rgb(b.to); });
    gl.uniform1f(at.uLight, document.documentElement.dataset.theme === "light" ? 1 : 0);
    go();
  };
  const dark = new MutationObserver(colours);
  dark.observe(document.documentElement, { attributeFilter: ["data-theme"] });
  document.addEventListener("visibilitychange", go);
  calm.addEventListener("change", go);
  const stop = () => {
    over = true;
    cancelAnimationFrame(raf);
    clearTimeout(rest);
    dark.disconnect();
    document.removeEventListener("visibilitychange", go);
    calm.removeEventListener("change", go);
    cv.remove();
    gl.getExtension("WEBGL_lose_context")?.loseContext();
  };
  cv.addEventListener("webglcontextlost", () => { if (!over) { stop(); lost(); } });
  return {
    show(beams, w, h) {
      const dpr = Math.min(devicePixelRatio || 1, 1.5);
      cv.width = Math.round(w * dpr);
      cv.height = Math.round(h * dpr);
      gl.viewport(0, 0, cv.width, cv.height);
      gl.uniform2f(at.uSize, w, h);
      list = beams.map((b) => ({ ...b, a: [], b: [], dim: 1 }));
      colours();
    },
    light(ids) {
      lit = ids;
      if (!raf) go();
    },
    stop,
  };
}
