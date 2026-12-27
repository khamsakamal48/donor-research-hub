// Net worth research: everyone whose research has started, and for the one picked, the whole picture of
// how it was done (sources → data → what each source gave → calculation → result).
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api";
import RunView from "../components/RunView";
import type { Sel } from "../components/RunGraph";
import { Band, ErrorNote, StatusPill, useLoad } from "../components/ui";
import { cr, num } from "../format";
import { STATUS_LABEL, WAITS_FOR } from "../types";

type Row = {
  id: number;
  full_name: string;
  grad_year: number | null;
  department: string | null;
  current_company: string | null;
  run_id: number;
  version: number;
  status: string;
  classification: string | null;
  headline_value: string | null;
  incomplete?: string | null;
  run_updated: string;
};

const STAGES: [string, string][] = [
  ["researched", "All research"],
  ["under_way", "Under way"],
  ["ready", "Result ready"],
  ["feedback", "With leadership feedback"],
];

/** "?focus=summary:linkedin" | "job:linkedin" | "calc:<id>" | "fact:<n>" opens the picture on that box. */
function parseFocus(v: string | null): Sel | null {
  if (!v) return null;
  const [t, ...rest] = v.split(":");
  const id = rest.join(":");
  if (t === "summary") return { type: "summary", id };
  if (t === "job") return { type: "job", id: `source.${id}` };
  if (t === "calc") return { type: "calc", id };
  if (t === "fact") return { type: "fact", id: Number(id) };
  return null;
}

export default function ResearchTab() {
  const { runId } = useParams();
  const nav = useNavigate();
  const [sp, setSp] = useSearchParams();
  const stage = sp.get("stage") || "researched";
  const [q, setQ] = useState(sp.get("q") || "");
  const params = useMemo(() => {
    const p = new URLSearchParams({ stage, sort: "recent", limit: "200" });
    if (sp.get("q")) p.set("q", sp.get("q")!);
    return p.toString();
  }, [stage, sp]);
  const list = useLoad(
    () => api.get<{ total: number; rows: Row[] }>(`/api/people?${params}`),
    [params],
    (d) => d.rows.some((r) => r.status === "collecting" || r.status === "blocked" || r.status === "extracting"),
    8000,
  );
  const focus = useMemo(() => parseFocus(sp.get("focus")), [sp]);
  const selected = runId ? Number(runId) : null;
  const go = (id: number) => nav(`/research/${id}${sp.toString() ? "?" + new URLSearchParams([...sp].filter(([k]) => k !== "focus")).toString() : ""}`);
  const setParam = (k: string, v: string) => {
    const p = new URLSearchParams(sp);
    if (v) p.set(k, v);
    else p.delete(k);
    p.delete("focus");
    setSp(p);
  };

  return (
    <div className={`research-tab${selected ? " has-run" : ""}`}>
      <aside className="research-list" aria-label="Alumni being researched">
        <div className="research-list-head">
          <h1>Net worth research</h1>
          <select value={stage} onChange={(e) => setParam("stage", e.target.value)} aria-label="Which research">
            {STAGES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <form onSubmit={(e) => { e.preventDefault(); setParam("q", q.trim()); }}>
            <input type="search" placeholder="Find an alum" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Find an alum" />
          </form>
        </div>
        <ErrorNote error={list.error} />
        {!list.data ? (
          <div className="loading">Loading…</div>
        ) : list.data.rows.length === 0 ? (
          <div className="empty small">
            No research here yet. Start it from the <Link to="/alumni">Alumni</Link> list.
          </div>
        ) : (
          <ul className="rl">
            {list.data.rows.map((r) => (
              <li key={r.run_id}>
                <button className={`rl-item${selected === r.run_id ? " on" : ""}`} onClick={() => go(r.run_id)} aria-current={selected === r.run_id}>
                  <span className="rl-top">
                    <strong>{r.full_name}</strong>
                    <Band band={r.classification} />
                  </span>
                  <span className="rl-sub muted small">
                    {[r.grad_year, r.current_company].filter(Boolean).join(" · ")}
                  </span>
                  <span className="rl-sub">
                    <StatusPill status={r.status} incomplete={r.incomplete} />
                    <span className="num small">{r.headline_value ? cr(r.headline_value) : ""}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {list.data && <div className="muted small rl-count">{num(list.data.total)} · {STATUS_LABEL[stage] ?? STAGES.find((s) => s[0] === stage)?.[1]}</div>}
      </aside>

      <section className="research-main">
        {selected ? (
          <>
            <button className="btn small back-to-list" onClick={() => nav(`/research${sp.toString() ? "?" + sp.toString() : ""}`)}>← All research</button>
            <RunView key={`${selected}:${sp.get("focus") ?? ""}`} runId={selected} initialSel={focus} />
          </>
        ) : (
          <Waiting />
        )}
      </section>
    </div>
  );
}

/** With nobody picked: who needs someone now, and what is running. */
function Waiting() {
  const { data, error } = useLoad(() => api.get<{ total: number; rows: Row[] }>("/api/people?stage=under_way&sort=recent&limit=100"), [], () => true, 10000);
  const notes = useLoad(() => api.get<{ total: number }>("/api/banding?feedback=open&limit=1"), []);
  if (!data) return error ? <ErrorNote error={error} /> : <div className="loading">Loading…</div>;
  const need = data.rows.filter((r) => !["collecting", "extracting"].includes(r.status)), running = data.rows.filter((r) => !need.includes(r));
  const group = (title: string, rows: Row[]) => rows.length > 0 && (
    <section className="sec">
      <h2>{title}</h2>
      <ul className="who-list">
        {rows.map((r) => (
          <li key={r.run_id}>
            <Link to={`/research/${r.run_id}`}>
              <strong>{r.full_name}</strong><span className="muted">{[r.grad_year, r.current_company].filter(Boolean).join(" · ")}</span>
              {WAITS_FOR[r.status] && <span className="muted small why">{r.incomplete ? "No net worth can be worked out yet. Open it to see what is missing." : WAITS_FOR[r.status]}</span>}
            </Link>
            <StatusPill status={r.status} incomplete={r.incomplete} />
          </li>
        ))}
      </ul>
    </section>
  );
  return (
    <div className="research-start">
      <h2 className="as-title">{need.length ? `${num(need.length)} ${need.length === 1 ? "alum needs" : "alumni need"} someone now` : "Nobody needs anything now"}</h2>
      <p className="lede">Pick anyone in the list to see where their money comes from, source by source, and how it adds up to the net worth.</p>
      {group("Waiting for someone", need)}
      {group("Being researched now", running)}
      {!!notes.data?.total && (
        <section className="sec">
          <h2>Leadership feedback</h2>
          <p><Link to="/banding?feedback=open">{notes.data.total === 1 ? "1 result has feedback" : `${num(notes.data.total)} results have feedback`} to act on</Link></p>
        </section>
      )}
    </div>
  );
}
