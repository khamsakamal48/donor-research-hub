// Results: everyone with a calculated result, and what leadership has said about it. The row holds what is compared
// between people; the rest of what the research process declares, and what each source found, opens under it.
import { Fragment, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { FeedbackDialog } from "../components/Feedback";
import { Band, ErrorNote, FieldValue, PageHead, useLoad } from "../components/ui";
import { num, when } from "../format";
import { useProcess } from "../process";

type Row = {
  person_id: number;
  full_name: string;
  grad_year: number | null;
  degree: string | null;
  department: string | null;
  current_title: string | null;
  current_company: string | null;
  city: string | null;
  country: string | null;
  run_id: number;
  version: number;
  status: string;
  classification: string | null;
  confidence: string | null;
  calculated_at: string | null;
  headline_note?: string | null;
  decided_by: string | null;
  decided_at: string | null;
  summary: Record<string, unknown>;
  explains: Record<string, string>;
  unchecked_sources: string[];
  flags: number;
  feedback_n: number;
  feedback_open: number;
  found: { source: string; label: string; facts: string[] }[];
};

const PAGE = 50;

export default function BandingTab() {
  const p = useProcess();
  const [sp, setSp] = useSearchParams();
  const [open, setOpen] = useState<Set<number>>(new Set());
  const [q, setQ] = useState(sp.get("q") || "");
  const params = useMemo(() => {
    const x = new URLSearchParams(sp);
    x.set("limit", String(PAGE));
    return x.toString();
  }, [sp]);
  const all = useLoad(() => api.get<{ total: number }>("/api/banding?limit=1"), []);
  const [fbFor, setFbFor] = useState<Row | null>(null);
  const { data, error, reload } = useLoad(() => api.get<{ total: number; rows: Row[] }>(`/api/banding?${params}`), [params]);
  const set = (k: string, v: string) => {
    const x = new URLSearchParams(sp);
    if (v) x.set(k, v);
    else x.delete(k);
    x.delete("offset");
    setSp(x);
  };
  const page = Number(sp.get("offset") || 0) / PAGE;
  const goto = (n: number) => set("offset", n > 0 ? String(n * PAGE) : "");
  // The result columns, as the process declares them; the classification shows once, beside the headline.
  const fields = p.summary_fields.filter((f) => f.format !== "class");
  const amount = (f: { format: string }) => f.format === "crore" || f.format === "number";
  const inRow = fields.filter((f) => f.primary || amount(f) || f.key === "confidence").sort((a, b) => Number(b.primary) - Number(a.primary));
  // Another class, such as the band to ask on, matters only where it differs from the result.
  const other = (r: Row) => p.summary_fields.filter((f) => f.format === "class" && r.summary[f.key] != null && r.summary[f.key] !== r.classification);
  const below = fields.filter((f) => !inRow.includes(f));
  const cols = 4 + inRow.length;
  const toggle = (id: number) => {
    const s = new Set(open);
    if (s.has(id)) s.delete(id);
    else s.add(id);
    setOpen(s);
  };

  const cell = (f: (typeof fields)[number], r: Row) => (
    <td key={f.key} className={amount(f) ? "num" : ""}>
      <FieldValue format={f.format} value={r.summary[f.key]} />
      {f.primary && r.headline_note && <div className="muted small">{r.headline_note}</div>}
    </td>
  );

  return (
    <div className="page">
      <PageHead title={all.data ? `${num(all.data.total)} ${all.data.total === 1 ? "alum has" : "alumni have"} a result` : "Results"}>
        Open a row to see what each source found. Under Feedback, record what the CEO, a VP or a vertical head says; it is
        kept for the next change to the research.
      </PageHead>
      <details className="result-key">
        <summary>What the results mean</summary>
        <dl>
          {p.result_classes.map((c) => <div key={c.id}><dt><Band band={c.id} /></dt><dd>{c.description}</dd></div>)}
          {p.summary_fields.filter((f) => f.note).map((f) => <div key={f.key}><dt>{f.label}</dt><dd>{f.note}</dd></div>)}
        </dl>
      </details>

      <div className="filters">
        <form onSubmit={(e) => { e.preventDefault(); set("q", q.trim()); }}>
          <input type="search" placeholder="Name or company" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search" />
        </form>
        <select value={sp.get("classification") || ""} onChange={(e) => set("classification", e.target.value)} aria-label="Result">
          <option value="">Every result</option>
          {p.result_classes.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
        </select>
        <select value={sp.get("feedback") || ""} onChange={(e) => set("feedback", e.target.value)} aria-label="Feedback">
          <option value="">Any feedback</option>
          <option value="open">Feedback not yet acted on</option>
          <option value="any">Has feedback</option>
          <option value="none">No feedback yet</option>
        </select>
        <select value={sp.get("sort") || "value"} onChange={(e) => set("sort", e.target.value)} aria-label="Sort">
          <option value="value">Highest {p.summary_fields.find((f) => f.primary)?.label.toLowerCase() ?? "result"}</option>
          <option value="recent">Most recent</option>
          <option value="name">Name</option>
        </select>
      </div>
      <ErrorNote error={error} />

      {!data ? (
        <div className="loading">Loading…</div>
      ) : (
        <>
          <div className="muted small table-meta">{num(data.total)} {data.total === 1 ? "alum" : "alumni"}</div>
          <div className="table-wrap">
            <table className="table banding">
              <thead>
                <tr>
                  <th aria-label="Expand" />
                  <th>Alum</th>
                  {inRow.slice(0, 1).map((f) => <th key={f.key} className="num">{f.label}</th>)}
                  <th>Result</th>
                  {inRow.slice(1).map((f) => <th key={f.key} className={amount(f) ? "num" : ""}>{f.label}</th>)}
                  <th>Feedback</th>
                </tr>
              </thead>
              <tbody>
                {data.rows.map((r) => (
                  <Fragment key={r.run_id}>
                    <tr className={open.has(r.run_id) ? "expanded" : ""}>
                      <td>
                        <button className="icon-btn" aria-expanded={open.has(r.run_id)} aria-label={`Details for ${r.full_name}`} onClick={() => toggle(r.run_id)}>
                          {open.has(r.run_id) ? "▾" : "▸"}
                        </button>
                      </td>
                      <td>
                        <Link to={`/research/${r.run_id}`} className="strong">{r.full_name}</Link>
                        {r.version > 1 && <span className="muted small"> v{r.version}</span>}
                        {r.unchecked_sources.length > 0 && (
                          <span className="tag tag-gap" title={`Required but not checked: ${r.unchecked_sources.join(", ")}`}>
                            {r.unchecked_sources.length} {r.unchecked_sources.length === 1 ? "source" : "sources"} not checked
                          </span>
                        )}
                        <div className="muted small">{[r.current_title, r.current_company].filter(Boolean).join(", ") || "—"}</div>
                      </td>
                      {inRow.slice(0, 1).map((f) => cell(f, r))}
                      <td>
                        <Link to={`/research/${r.run_id}${r.explains.band ? `?focus=calc:${encodeURIComponent(r.explains.band)}` : ""}`} title="Show how this was worked out">
                          <Band band={r.classification} />
                        </Link>
                        {other(r).map((f) => <div key={f.key} className="small muted">{f.label}: <FieldValue format={f.format} value={r.summary[f.key]} /></div>)}
                      </td>
                      {inRow.slice(1).map((f) => cell(f, r))}
                      <td>
                        <button
                          className={`fb-btn${r.feedback_open ? " open" : r.feedback_n ? " has" : ""}`}
                          onClick={() => setFbFor(r)}
                          aria-label={`Leadership feedback for ${r.full_name}`}
                        >
                          {r.feedback_n ? `${r.feedback_n} ${r.feedback_n === 1 ? "note" : "notes"}` : "Add"}
                          {r.feedback_open > 0 && <span className="fb-open">{r.feedback_open} to act on</span>}
                        </button>
                      </td>
                    </tr>
                    {open.has(r.run_id) && (
                      <tr className="found-detail">
                        <td />
                        <td colSpan={cols - 1}>
                          <dl className="found-about">
                            <div><dt>Batch</dt><dd>{[r.degree, r.department, r.grad_year].filter(Boolean).join(" ") || "—"}</dd></div>
                            <div><dt>Place</dt><dd>{[r.city, r.country].filter(Boolean).join(", ") || "—"}</dd></div>
                            {below.map((f) => <div key={f.key}><dt>{f.label}</dt><dd><FieldValue format={f.format} value={r.summary[f.key]} /></dd></div>)}
                                                        <div><dt>Calculated</dt><dd>{when(r.calculated_at)}</dd></div>
                          </dl>
                          <h3>What each source found</h3>
                          {r.found.length === 0 && <span className="muted small">No confirmed data.</span>}
                          <div className="found-grid">
                            {r.found.map((g) => (
                              <div key={g.source} className="found-group">
                                <Link to={`/research/${r.run_id}?focus=summary:${encodeURIComponent(g.source)}`} className="strong">{g.label}</Link>
                                <ul>
                                  {g.facts.map((f, i) => <li key={i} className="small">{f}</li>)}
                                </ul>
                              </div>
                            ))}
                          </div>
                          {r.unchecked_sources.length > 0 && (
                            <p className="warn-note small">
                              Required but not checked:{" "}
                              {r.unchecked_sources.map((s, i) => (
                                <Fragment key={s}>
                                  {i > 0 && ", "}
                                  <Link to={`/research/${r.run_id}?focus=job:${encodeURIComponent(s)}`}>{p.sources.find((x) => x.id === s)?.label ?? s}</Link>
                                </Fragment>
                              ))}
                            </p>
                          )}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
                {data.rows.length === 0 && (
                  <tr><td colSpan={cols} className="empty">No result matches these filters.</td></tr>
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
      {fbFor && (
        <FeedbackDialog personId={fbFor.person_id} name={fbFor.full_name} runId={fbFor.run_id} onClose={() => setFbFor(null)} onChanged={reload} />
      )}
    </div>
  );
}
