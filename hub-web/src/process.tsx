// The research process the dashboard draws. Nothing about routes, bands, sources or fact kinds is written into
// the web app: it comes from /api/process (the process new research uses) or, for a run made under another
// version, /api/processes/{id}/{version}.
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api } from "./api";
import type { ProcessDef, Run } from "./types";

const ProcessCtx = createContext<ProcessDef | null>(null);
const cache = new Map<string, Promise<ProcessDef>>();

export function ProcessProvider({ children }: { children: ReactNode }) {
  const [p, setP] = useState<ProcessDef | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api.get<ProcessDef>("/api/process").then((d) => {
      cache.set(`${d.id}@${d.version}`, Promise.resolve(d));
      setP(d);
    }, (e) => setErr(e.message));
  }, []);
  if (err) return <div className="fatal">Could not load the research process: {err}</div>;
  if (!p) return <div className="loading-page">Loading…</div>;
  return <ProcessCtx.Provider value={p}>{children}</ProcessCtx.Provider>;
}

/** The process new research uses. */
export function useProcess(): ProcessDef {
  return useContext(ProcessCtx)!;
}

/** The process a run was made under (the active one unless the run is older). */
export function useRunProcess(run: Pick<Run, "process_id" | "process_version"> | null | undefined): ProcessDef | null {
  const active = useProcess();
  const key = run ? `${run.process_id}@${run.process_version}` : "";
  const same = !run || (run.process_id === active.id && run.process_version === active.version);
  const [p, setP] = useState<ProcessDef | null>(same ? active : null);
  useEffect(() => {
    if (same) {
      setP(active);
      return;
    }
    if (!cache.has(key)) cache.set(key, api.get<ProcessDef>(`/api/processes/${encodeURIComponent(run!.process_id)}/${encodeURIComponent(run!.process_version)}`));
    let live = true;
    cache.get(key)!.then((d) => live && setP(d), () => live && setP(active));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, same]);
  return p;
}

export const sourceLabel = (p: ProcessDef | null, id: string) =>
  id === "researcher" ? "Added by researcher" : p?.sources.find((s) => s.id === id)?.label ?? id.replace(/_/g, " ");

export const routeLabel = (p: ProcessDef | null, id: string) => p?.routes.find((r) => r.id === id)?.label ?? id;

const TONES: Record<string, string> = { top: "var(--band-a)", high: "var(--band-b)", mid: "var(--band-c)", low: "var(--band-cow)", watch: "var(--band-cow)", none: "var(--band-below)" };
/** A result class's colour. Classes sharing a tone would look alike, so only the first of them gets it. */
export function classColor(p: ProcessDef, id: string | null | undefined) {
  const c = p.result_classes.find((x) => x.id === id);
  if (!c || p.result_classes.find((x) => x.tone === c.tone) !== c) return "var(--band-u)";
  return TONES[c.tone] ?? "var(--band-u)";
}

/** "A", but "Corridors of Wealth" in full: nobody outside the team knows "CoW". */
export const classLabel = (p: ProcessDef, id: string) => p.result_classes.find((c) => c.id === id)?.label.replace(/^Band /, "") ?? id;

export function factKeyDef(p: ProcessDef | null, key: string) {
  if (!p) return undefined;
  return p.fact_keys.find((k) => k.key === key) ?? p.fact_keys.find((k) => k.kind === "dict" && key.startsWith(k.key + "."));
}
