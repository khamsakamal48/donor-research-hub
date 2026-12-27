// One alum: what research found first, then why they are listed, every version, feedback and record numbers.
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import { can, useMe } from "../App";
import { FeedbackPanel } from "../components/Feedback";
import { ActionButton, Band, ErrorNote, FieldValue, Modal, PageHead, StatusPill, useLoad } from "../components/ui";
import { cr, day, when } from "../format";
import { useProcess } from "../process";
import type { Person, Run } from "../types";

type PersonFull = Person & {
  memberships: {
    source_id: string;
    label: string;
    source_reason: string | null;
    source_score: number | null;
    attributes: Record<string, unknown>;
    first_seen: string;
    last_seen: string;
    active: boolean;
  }[];
  runs: {
    id: number;
    version: number;
    status: string;
    classification: string | null;
    headline_value: string | null;
  incomplete?: string | null;
    confidence: string | null;
    process_id: string;
    process_version: string;
    ruleset_version: string | null;
    started_by: string;
    started_at: string;
    decided_by: string | null;
  }[];
};

export default function PersonPage() {
  const { id } = useParams();
  const nav = useNavigate();
  const me = useMe();
  const { data: p, error } = useLoad(() => api.get<PersonFull>(`/api/people/${id}`), [id]);
  const [starting, setStarting] = useState(false);
  const proc = useProcess();
  const headline = proc.summary_fields.find((f) => f.primary)?.label ?? "Result";
  if (error) return <div className="page"><ErrorNote error={error} /></div>;
  if (!p) return <div className="page loading">Loading…</div>;
  const latest = p.runs[0];
  const done = p.runs.find((r) => r.headline_value != null || (r.classification && ["calculated", "awaiting_approval", "approved"].includes(r.status)));
  const shown = latest?.incomplete ? undefined : done;
  const busy = latest && ["collecting", "extracting", "blocked"].includes(latest.status);

  return (
    <div className="page">
      <PageHead
        crumbs={<><Link to="/alumni">Alumni</Link> / {p.full_name}</>}
        title={p.full_name}
        action={
          can(me, "researcher", "head_dr") &&
            (busy ? (
              <Link className="btn primary" to={`/research/${latest.id}`}>Open research in progress</Link>
            ) : (
              latest ? (
                <button className="btn primary" onClick={() => setStarting(true)}>Start a new research version</button>
              ) : (
                <>
                  <button className="link" onClick={() => setStarting(true)}>Add details first</button>
                  <ActionButton className="btn primary" onClick={async () => nav(await startResearch(p.id, known(p), null))}>
                    Start research on net worth
                  </ActionButton>
                </>
              )
            ))}
      >
        {[p.current_title, p.current_company].filter(Boolean).join(", ")}
        {p.grad_year ? ` · ${[p.degree, p.department, p.grad_year].filter(Boolean).join(" ")}` : ""}
        {p.country ? ` · ${p.city ? p.city + ", " : ""}${p.country}` : ""}
      </PageHead>

      <Found run={shown} latest={latest} />

      <div className="grid-2">
        <section className="sec">
          <h2>Why they are listed</h2>
          {p.memberships.map((m) => (
            <details key={m.source_id} className="membership" open={p.memberships.length < 3}>
              <summary>
                <strong>{m.source_reason || "Listed"}</strong> <span className="muted">{m.label}</span>
                {!m.active && <span className="muted small"> (no longer in the latest list)</span>}
              </summary>
              <div className="muted small">First seen {day(m.first_seen)} · last seen {day(m.last_seen)}</div>
              <dl className="kv small">
                {Object.entries(m.attributes ?? {}).filter(([, v]) => v !== null && v !== "").map(([k, v]) => (
                  <FragmentKV key={k} k={k} v={v} />
                ))}
              </dl>
            </details>
          ))}
        </section>

        <section className="sec">
          <h2>Every version of the research</h2>
          {p.runs.length === 0 ? (
            <div className="empty">Not researched yet.</div>
          ) : (
            <div className="table-scroll"><table className="table">
              <thead>
                <tr><th>Version</th><th>Status</th><th className="num">{headline}</th><th>Result</th><th>Method</th><th>Started</th></tr>
              </thead>
              <tbody>
                {p.runs.map((r) => (
                  <tr key={r.id}>
                    <td><Link to={`/research/${r.id}`}>v{r.version}</Link></td>
                    <td><StatusPill status={r.status} incomplete={r.incomplete} /></td>
                    <td className="num">{cr(r.headline_value)}</td>
                    <td><Band band={r.classification} /></td>
                    <td className="muted small" >Rules v{r.ruleset_version ?? "—"}<br />research process v{r.process_version}</td>
                    <td className="muted small">{when(r.started_at)}<br />{r.started_by.split("@")[0]}</td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          )}
        </section>

        {p.runs.length > 0 && (
          <section className="sec">
            <h2>Leadership feedback</h2>
            <p className="muted small">What the CEO, VPs and vertical heads said about this alum's result.</p>
            <FeedbackPanel personId={p.id} runId={(shown ?? latest)?.id} versions={p.runs} />
          </section>
        )}

        <section className="sec">
          <h2>Record numbers</h2>
          <dl className="kv">
            <dt>Salesforce ID</dt><dd>{String(p.salesforce_account_id ?? "—")}</dd>
            <dt>RE lookup ID</dt><dd>{String(p.re_lookup_id ?? "—")}</dd>
            <dt>RE constituent ID</dt><dd>{String(p.re_constituent_id ?? "—")}</dd>
            <dt>LinkedIn</dt>
            <dd>{p.linkedin_url ? <a href={p.linkedin_url} target="_blank" rel="noreferrer">{p.linkedin_url}</a> : "—"}</dd>
          </dl>
        </section>
      </div>

      {starting && <StartDialog person={p} previous={!!latest} onClose={() => setStarting(false)} />}
    </div>
  );
}

/** The newest result, with what it rests on. The caution stands beside the figure, never apart from it. */
function Found({ run: v, latest }: { run?: PersonFull["runs"][number]; latest?: PersonFull["runs"][number] }) {
  const proc = useProcess();
  const { data: run, error } = useLoad(() => (v ? api.get<Run>(`/api/runs/${v.id}`) : Promise.resolve(null)), [v?.id]);
  const newer = latest && latest.id !== v?.id ? latest : null;
  if (!latest) return <p className="found-none">Not researched yet, so there is no net worth to show.</p>;
  if (!v) return <p className="found-none"><StatusPill status={latest.status} incomplete={latest.incomplete} /> <Link to={`/research/${latest.id}`}>Open the research</Link></p>;
  const res = (run?.result ?? {}) as Record<string, unknown>;
  const rest = proc.summary_fields.filter((f) => !f.primary && res[f.key] != null && !(f.format === "class" && res[f.key] === v.classification));
  return (
    <section className="found-top" aria-label="What research found">
      <div>
        <strong className="found-figure">{v.headline_value == null ? "No figure" : cr(v.headline_value)}</strong>
        <Band band={v.classification} />
        {typeof res.headline_note === "string" && <span className="caution">{res.headline_note}</span>}
      </div>
      <dl className="found-about">
        {rest.map((f) => <div key={f.key}><dt>{f.label}</dt><dd><FieldValue format={f.format} value={res[f.key]} /></dd></div>)}
      </dl>
      <ErrorNote error={error} />
      <p>
        <Link className="btn" to={`/research/${v.id}`}>See how it was worked out</Link>
        {newer && <span className="muted"> This is version {v.version}. Version {newer.version}: <Link to={`/research/${newer.id}`}><StatusPill status={newer.status} incomplete={newer.incomplete} /></Link></span>}
      </p>
    </section>
  );
}

function FragmentKV({ k, v }: { k: string; v: unknown }) {
  return (
    <>
      <dt>{k.replace(/_/g, " ")}</dt>
      <dd>{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
    </>
  );
}

/** What the alumni record already says that helps Claude find the right person. */
const known = (p: PersonFull) => ({
  re_lookup_id: String(p.re_lookup_id ?? ""),
  linkedin_url: String(p.linkedin_url ?? ""),
  company: String(p.current_company ?? ""),
});

/** Starts the research and gives the address of its page. `refresh`: sources to read again, or null for all of them. */
async function startResearch(personId: number, hints: Record<string, string>, refresh: string[] | null) {
  const clean = Object.fromEntries(Object.entries(hints).filter(([, v]) => v.trim()));
  const r = await api.post<{ run_id: number }>(`/api/people/${personId}/research`, { hints: clean, refresh });
  return `/research/${r.run_id}`;
}

function StartDialog({ person, previous, onClose }: { person: PersonFull; previous: boolean; onClose: () => void }) {
  const nav = useNavigate();
  const proc = useProcess();
  const [hints, setHints] = useState(known(person));
  const [mode, setMode] = useState<"all" | "reuse" | "some">(previous ? "reuse" : "all");
  const [refresh, setRefresh] = useState<Set<string>>(new Set());

  return (
    <Modal title={previous ? "New research version" : "Add details first"} onClose={onClose}>
      <p className="muted">
        These help Claude find the right person. All are optional: leave empty what you do not know.
      </p>
      <label className="field">
        <span>LinkedIn profile address (optional)</span>
        <input placeholder="https://www.linkedin.com/in/…" value={hints.linkedin_url} onChange={(e) => setHints({ ...hints, linkedin_url: e.target.value })} />
      </label>
      <label className="field">
        <span>RE lookup ID (optional)</span>
        <input value={hints.re_lookup_id} onChange={(e) => setHints({ ...hints, re_lookup_id: e.target.value })} />
      </label>
      <label className="field">
        <span>Current company (optional)</span>
        <input value={hints.company} onChange={(e) => setHints({ ...hints, company: e.target.value })} />
      </label>

      {previous && (
        <fieldset className="field">
          <legend>Sources</legend>
          <label className="radio">
            <input type="radio" checked={mode === "reuse"} onChange={() => setMode("reuse")} />
            Reuse everything collected last time (same evidence, so the same facts and number unless rules changed)
          </label>
          <label className="radio">
            <input type="radio" checked={mode === "some"} onChange={() => setMode("some")} />
            Refresh only some sources
          </label>
          <label className="radio">
            <input type="radio" checked={mode === "all"} onChange={() => setMode("all")} />
            Collect every source again
          </label>
          {mode === "some" && (
            <div className="check-grid">
              {proc.sources.map((s) => (
                <label key={s.id} className="check">
                  <input
                    type="checkbox"
                    checked={refresh.has(s.id)}
                    onChange={() => {
                      const n = new Set(refresh);
                      if (n.has(s.id)) n.delete(s.id);
                      else n.add(s.id);
                      setRefresh(n);
                    }}
                  />
                  {s.label}
                </label>
              ))}
            </div>
          )}
        </fieldset>
      )}

      <div className="modal-actions">
        <button className="btn" onClick={onClose}>Cancel</button>
        <ActionButton
          className="btn primary"
          onClick={async () => nav(await startResearch(person.id, hints, mode === "all" ? null : mode === "reuse" ? [] : [...refresh]))}
        >
          Start research
        </ActionButton>
      </div>
    </Modal>
  );
}
