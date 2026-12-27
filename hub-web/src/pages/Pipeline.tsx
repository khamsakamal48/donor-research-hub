// Alumni: everyone the sources have put forward. Research starts here.
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { can, useMe } from "../App";
import { ActionButton, Band, ErrorNote, PageHead, StatusPill, useLoad } from "../components/ui";
import { cr, day, num } from "../format";
import { useProcess } from "../process";
import { STATUS_LABEL } from "../types";

type Row = {
  id: number;
  full_name: string;
  grad_year: number | null;
  degree: string | null;
  department: string | null;
  current_title: string | null;
  current_company: string | null;
  city: string | null;
  country: string | null;
  needs_merge_review: boolean;
  sources: { source: string; reason: string | null; score: number | null }[];
  best_score: number | null;
  run_id: number | null;
  version: number | null;
  status: string | null;
  classification: string | null;
  headline_value: string | null;
  incomplete?: string | null;
  confidence: string | null;
};

type SourceRow = {
  id: string;
  label: string;
  description: string;
  kind: "feed" | "excel";
  as_of: string | null;
  active_people: number;
  versions: number;
};

type Totals = { funnel: { in_pipeline: number }; in_several_sources: number };

const PAGE = 100;
const AT_ONCE = 50; // the hub starts at most this many in one go
const KIND_LABEL: Record<string, string> = { feed: "Analytics project", excel: "Offline file" };

export default function PipelineTab() {
  const me = useMe();
  const p = useProcess();
  const nav = useNavigate();
  const [sp, setSp] = useSearchParams();
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [notice, setNotice] = useState<string | null>(null);
  const [qInput, setQInput] = useState(sp.get("q") || "");
  const params = useMemo(() => {
    const q = new URLSearchParams(sp);
    if (!q.get("sort")) q.set("sort", "score");
    q.set("limit", String(PAGE));
    return q;
  }, [sp]);
  useEffect(() => setSelected(new Set()), [sp]); // only people on screen can be picked, however the list changed
  const page = Number(sp.get("offset") || 0) / PAGE;
  const researcher = can(me, "researcher", "head_dr");
  const requester = researcher || !!me?.roles.includes("fundraiser");

  const sources = useLoad(() => api.get<SourceRow[]>("/api/sources"), []);
  const totals = useLoad(() => api.get<Totals>("/api/overview"), []);
  const { data, error, reload } = useLoad(
    () => api.get<{ total: number; rows: Row[] }>(`/api/people?${params}`),
    [params.toString()],
    (d) => d.rows.some((r) => r.status === "collecting" || r.status === "blocked" || r.status === "extracting"),
    8000,
  );
  const labels = Object.fromEntries((sources.data ?? []).map((s) => [s.id, s.label]));

  const set = (k: string, v: string) => {
    const q = new URLSearchParams(sp);
    if (v) q.set(k, v);
    else q.delete(k);
    q.delete("offset");
    setSp(q);
  };
  const goto = (n: number) => {
    const q = new URLSearchParams(sp);
    if (n > 0) q.set("offset", String(n * PAGE));
    else q.delete("offset");
    setSp(q);
  };
  const toggle = (id: number) => {
    const s = new Set(selected);
    if (s.has(id)) s.delete(id);
    else s.add(id);
    setSelected(s);
  };
  // No approval step: once a result is calculated the person can be researched again (a new version).
  const startable = (r: Row) => !r.status || ["calculated", "awaiting_approval", "approved", "returned"].includes(r.status);
  const headline = p.summary_fields.find((f) => f.primary);
  const activeSource = sp.get("source");

  const from = (sources.data ?? []).filter((s) => s.active_people > 0).length;
  const picked = sources.data?.find((s) => s.id === activeSource);
  const several = totals.data?.in_several_sources ?? 0;

  return (
    <div className="page">
      <PageHead
        title={totals.data ? `${num(totals.data.funnel.in_pipeline)} alumni from ${from || "no"} ${from === 1 ? "source" : "sources"}` : "Alumni"}
        action={requester && <Link className="btn" to="/requests/new">Send a list to research</Link>}
      >
        {researcher ? "Pick people to research, or open someone to see why they are listed." : "Open someone to see why they are listed and what research found."}
        {several > 0 && ` ${num(several)} are in more than one source and appear once.`}{" "}
        <Link to="/sources">About the sources</Link>
      </PageHead>
      <ErrorNote error={sources.error} />

      <section aria-label="Alumni">
        <div className="filters">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              set("q", qInput.trim());
            }}
          >
            <input
              type="search"
              placeholder="Name, company or RE lookup ID"
              value={qInput}
              onChange={(e) => setQInput(e.target.value)}
              aria-label="Search"
            />
          </form>
          <select value={activeSource || ""} onChange={(e) => set("source", e.target.value)} aria-label="Source">
            <option value="">All sources</option>
            {(sources.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
          </select>
          <select value={sp.get("status") || ""} onChange={(e) => set("status", e.target.value)} aria-label="Research status">
            <option value="">Any research status</option>
            {Object.entries(STATUS_LABEL).filter(([k]) => !["awaiting_approval", "approved", "returned"].includes(k)).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <select value={sp.get("classification") || ""} onChange={(e) => set("classification", e.target.value)} aria-label="Result">
            <option value="">Any result</option>
            {p.result_classes.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
          </select>
          <select value={sp.get("sort") || "score"} onChange={(e) => set("sort", e.target.value)} aria-label="Sort">
            <option value="score">Highest source score</option>
            <option value="networth">Highest {headline?.label.toLowerCase() ?? "result"}</option>
            <option value="recent">Most recently researched</option>
            <option value="name">Name</option>
          </select>
        </div>
        {notice && (
          <div className="notice">
            {notice} <Link to="/research?stage=under_way">Follow it under Net worth research →</Link>
          </div>
        )}
        <ErrorNote error={error} />

        {!data ? (
          <div className="loading">Loading…</div>
        ) : (
          <>
            <div className="muted small table-meta">
              {num(data.total)} {data.total === 1 ? "person" : "people"}
              {activeSource ? ` from ${labels[activeSource] ?? activeSource}` : ""}
              {picked && ` · ${KIND_LABEL[picked.kind] ?? picked.kind}, data as of ${day(picked.as_of)}${picked.description ? ` · ${picked.description}` : ""}`}
            </div>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th className="sel-col" aria-label="Select" />
                    <th>Alum</th>
                    <th>Batch</th>
                    <th>Why they are listed</th>
                    <th>Research</th>
                    <th className="num">{headline?.label ?? "Result"}</th>
                    <th>Result</th>
                  </tr>
                </thead>
                <tbody>
                  {data.rows.map((r) => (
                    <tr key={r.id} className={selected.has(r.id) ? "selected" : ""}>
                      <td className="sel-col">
                        {researcher && startable(r) && (
                          <input
                            type="checkbox"
                            checked={selected.has(r.id)}
                            onChange={() => toggle(r.id)}
                            aria-label={`Select ${r.full_name}`}
                          />
                        )}
                      </td>
                      <td>
                        <Link to={`/people/${r.id}`} className="strong">{r.full_name}</Link>
                        {r.needs_merge_review && (
                          <span className="tag tag-gap" title="May be the same person as another record (same name and batch), or one ID is shared by two records. Nothing was merged by name.">check match</span>
                        )}
                        <div className="muted small">
                          {[r.current_title, r.current_company].filter(Boolean).join(", ") || "—"}
                          {r.city || r.country ? ` · ${[r.city, r.country].filter(Boolean).join(", ")}` : ""}
                        </div>
                      </td>
                      <td className="small">
                        {r.grad_year ?? "—"}
                        <div className="muted">{[r.degree, r.department].filter(Boolean).join(", ")}</div>
                      </td>
                      <td className="reasons">
                        {(r.sources ?? []).map((s) => (
                          <div key={s.source} className="reason">
                            <span>{s.reason || "Listed"}</span> <span className="muted small">{labels[s.source] ?? s.source}</span>
                          </div>
                        ))}
                      </td>
                      <td>
                        {r.run_id ? (
                          <Link to={`/research/${r.run_id}`}><StatusPill status={r.status} incomplete={r.incomplete} /></Link>
                        ) : (
                          <StatusPill status={null} />
                        )}
                        {r.version && r.version > 1 && <span className="muted small"> v{r.version}</span>}
                      </td>
                      <td className="num">{headline?.format === "crore" ? cr(r.headline_value) : r.headline_value ?? "—"}</td>
                      <td>
                        <Band band={r.classification} />
                        {r.confidence && <div className="muted small">{r.confidence} confidence</div>}
                      </td>
                    </tr>
                  ))}
                  {data.rows.length === 0 && (
                    <tr><td colSpan={7} className="empty">Nobody matches these filters.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
            {data.total > PAGE && (
              <div className="pager">
                <button className="btn" disabled={page === 0} onClick={() => goto(page - 1)}>Previous</button>
                <span className="muted small">Page {page + 1} of {Math.ceil(data.total / PAGE)}</span>
                <button className="btn" disabled={(page + 1) * PAGE >= data.total} onClick={() => goto(page + 1)}>Next</button>
              </div>
            )}
          </>
        )}
      </section>

      {researcher && selected.size > 0 && (
        <div className="pick-bar" role="region" aria-label="Selected alumni">
          <ActionButton
            className="btn primary"
            disabled={selected.size > AT_ONCE}
            onClick={async () => {
              const r = await api.post<{ started: { run_id: number }[]; skipped: { person_id: number; reason: string }[] }>(
                "/api/research/bulk",
                { person_ids: [...selected] },
              );
              setSelected(new Set());
              setNotice(
                `Started research for ${r.started.length} ${r.started.length === 1 ? "person" : "people"}` +
                  (r.skipped.length ? `; skipped ${r.skipped.length}: ${[...new Set(r.skipped.map((s) => s.reason.replace(/\.$/, "")))].join("; ")}.` : "."),
              );
              if (r.started.length === 1) nav(`/research/${r.started[0].run_id}`);
              else reload();
            }}
          >
            Start research on {selected.size} selected
          </ActionButton>
          <button className="btn quiet" onClick={() => setSelected(new Set())}>Clear</button>
          {selected.size > AT_ONCE && <span className="muted small">At most {AT_ONCE} at a time.</span>}
        </div>
      )}
    </div>
  );
}
