// The research sources' health, as one button in the top bar. Its dot says whether anything needs attention (a
// browser account that has to sign in again, a source failing often); clicking it opens the numbers behind that.
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { Link } from "react-router-dom";
import { can, useMe } from "../App";
import { useProcess } from "../process";
import type { Workspace } from "../types";
import { useLoad } from "./ui";

type Health = {
  source_reliability: { source: string; jobs: number; ok: number; needs_login: number; needs_human: number; failed: number; manual: number }[];
  extraction_corrections: { source: string; corrected: number; reviewed: number }[];
};

const pct = (a: number, b: number) => Math.round((100 * a) / Math.max(1, b));

export default function SourceHealth() {
  const p = useProcess();
  const health = useLoad(() => api.get<Health>("/api/overview"), [], () => true, 60000);
  const me = useMe();
  const signsIn = can(me, "researcher", "head_dr");
  const mine = useLoad(() => (signsIn ? api.get<Workspace>("/api/workspace") : Promise.resolve(null)), [signsIn], () => true, 60000);
  const [open, setOpen] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const click = (e: MouseEvent) => wrap.current && !wrap.current.contains(e.target as Node) && setOpen(false);
    const key = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", click);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("mousedown", click);
      document.removeEventListener("keydown", key);
    };
  }, [open]);

  const label = (id: string) => p.sources.find((x) => x.id === id)?.label ?? id;
  const rel = health.data?.source_reliability ?? [];
  const logins = (mine.data?.logins ?? []).filter((l) => l.state === "needs_login");
  const failing = rel.filter((s) => s.jobs >= 3 && pct(s.ok + s.manual, s.jobs) < 60);
  // any login prompt or failure is worth seeing, even on a source checked only a few times
  const shaky = rel.filter((s) => s.needs_login > 0 || s.needs_human > 0 || s.failed > 0 || (s.jobs >= 3 && pct(s.ok + s.manual, s.jobs) < 85));
  const why = (s: Health["source_reliability"][number]) =>
    [s.needs_login && `${s.needs_login} needed login`, s.needs_human && `${s.needs_human} wanted a human check`, s.failed && `${s.failed} failed`].filter(Boolean).join(", ") || `${pct(s.ok, s.jobs)}% worked`;
  const level = !health.data ? "unknown" : logins.length || failing.length ? "bad" : shaky.length ? "warn" : rel.length ? "ok" : "unknown";
  const headline =
    level === "bad"
      ? [logins.length && `${logins.length} ${logins.length === 1 ? "login needs" : "logins need"} renewing`,
         failing.length && `${failing.map((s) => label(s.source)).join(", ")} failing often`].filter(Boolean).join(" · ")
      : level === "warn"
        ? `Needs a look: ${shaky.map((s) => `${label(s.source)} (${why(s)})`).join("; ")}`
        : level === "ok"
          ? "All sources working"
          : "No checks run yet";

  return (
    <div className="health-pop" ref={wrap}>
      <button
        className={`health-btn lvl-${level}`}
        aria-expanded={open}
        aria-label={`Source health: ${headline}`}
        title={headline}
        onClick={() => setOpen(!open)}
      >
        <span className="health-dot" aria-hidden />
        Sources
      </button>
      {open && (
        <div className="health-panel" role="dialog" aria-label="How the research sources are holding up">
          <div className="health-panel-head">
            <strong>How the research sources are holding up</strong>
            <span className="muted small">last 90 days</span>
          </div>
          <p className={`health-summary lvl-${level}`}>{headline}</p>

          {logins.length > 0 && (
            <p className="small">
              Signed out of {logins.map((l) => l.label).join(", ")}. <Link to="/logins" onClick={() => setOpen(false)}>Sign in again</Link>
            </p>
          )}

          <table className="table compact">
            <thead>
              <tr>
                <th>Source</th>
                <th className="num" title="Times the source was checked">Checks</th>
                <th className="num" title="Found data, or confirmed there was nothing">Worked</th>
                <th className="num">Login</th>
                <th className="num" title="Waiting for a person to pass the site's human check">Human check</th>
                <th className="num">Failed</th>
                <th className="num" title="Researcher pasted the data by hand">Pasted</th>
              </tr>
            </thead>
            <tbody>
              {rel.map((s) => (
                <tr key={s.source}>
                  <td>{label(s.source)}</td>
                  <td className="num">{s.jobs}</td>
                  <td className="num">{pct(s.ok, s.jobs)}%</td>
                  <td className={s.needs_login ? "num warn" : "num"}>{s.needs_login}</td>
                  <td className={s.needs_human ? "num warn" : "num"}>{s.needs_human}</td>
                  <td className={s.failed ? "num bad" : "num"}>{s.failed}</td>
                  <td className="num">{s.manual}</td>
                </tr>
              ))}
              {rel.length === 0 && <tr><td colSpan={7} className="muted small">No source has been checked yet.</td></tr>}
            </tbody>
          </table>

          {(health.data?.extraction_corrections.length ?? 0) > 0 && (
            <>
              <h3>How often Claude's reading was corrected</h3>
              <p className="small muted">Lower is better. Every correction is shown to Claude as an example next time.</p>
              <table className="table compact">
                <tbody>
                  {health.data!.extraction_corrections.map((c) => (
                    <tr key={c.source}>
                      <td>{label(c.source)}</td>
                      <td className="num">{c.corrected} of {c.reviewed} facts</td>
                      <td className="num">{pct(c.corrected, c.reviewed)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </div>
      )}
    </div>
  );
}
