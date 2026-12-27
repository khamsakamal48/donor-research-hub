// Right-hand panel for whatever is selected in the research picture: the alum, a source, a fact, what a source
// gave, or a calculation step.
import { listed } from "../runState";
import { StepList } from "./LookupTrail";
import { Fragment, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { can, useMe } from "../App";
import { factStatus, factSummary, isMerged, when } from "../format";
import { factKeyDef, sourceLabel } from "../process";
import { openCheck, openLogin } from "../pages/Logins";
import { JOB_LABEL, type CalcNode, type Fact, type ProcessDef, type Run } from "../types";
import { factLabel, graphIndex, ownContribution, type Sel } from "./RunGraph";
import RichText from "./RichText";
import FactForm, { factRows, RejectForm } from "./FactForm";
import LookupTrail from "./LookupTrail";
import { ActionButton, PageLink, Tag, useLoad } from "./ui";

export default function NodePanel({
  run,
  sel,
  process,
  onSelect,
  onChanged,
  onEvidence,
  onStory,
}: {
  run: Run;
  sel: Sel;
  process: ProcessDef;
  onSelect: (s: Sel | null) => void;
  onChanged: () => void;
  onEvidence: (id: number, quote?: string | null) => void;
  /** Given when there is a step-by-step text to go back to. */
  onStory?: () => void;
}) {
  return (
    <aside className="panel" aria-label="Details">
      {onStory && <button className="link small panel-back" onClick={onStory}>← Step by step</button>}
      <button className="icon-btn panel-close" aria-label="Close details" onClick={() => onSelect(null)}>×</button>
      {sel.type === "person" && <PersonPanel run={run} />}
      {sel.type === "job" && (
        <JobPanel run={run} gid={sel.id} process={process} onChanged={onChanged} onEvidence={onEvidence} onSelect={onSelect} />
      )}
      {sel.type === "summary" && <SummaryPanel run={run} source={sel.id} process={process} onSelect={onSelect} />}
      {sel.type === "fact" && (
        <FactPanel run={run} process={process} fact={run.facts.find((f) => f.id === sel.id)} onChanged={onChanged} onEvidence={onEvidence} />
      )}
      {sel.type === "calc" && (
        <CalcPanel run={run} process={process} node={run.result?.nodes.find((n) => n.id === sel.id)} onSelect={onSelect} onChanged={onChanged} />
      )}
    </aside>
  );
}

// ------------------------------------------------------------------ the alum

type Membership = { source_id: string; label: string; source_reason: string; source_score: number | null; active: boolean };

function PersonPanel({ run }: { run: Run }) {
  const p = run.person;
  const m = useLoad(() => api.get<{ memberships: Membership[] }>(`/api/people/${run.person_id}`), [run.person_id]);
  return (
    <>
      <div className="eyebrow">Alum</div>
      <h2>{p.full_name}</h2>
      <dl className="kv">
        <dt>IIT Bombay</dt><dd>{[p.grad_year, p.degree as string | undefined, p.department].filter(Boolean).join(" · ") || "—"}</dd>
        <dt>Currently</dt><dd>{[p.current_title, p.current_company].filter(Boolean).join(", ") || "—"}</dd>
        <dt>Location</dt><dd>{[p.city as string | undefined, p.country].filter(Boolean).join(", ") || "—"}</dd>
        <dt>RE lookup ID</dt><dd>{p.re_lookup_id ?? "—"}</dd>
        <dt>LinkedIn</dt><dd>{p.linkedin_url ? <a href={p.linkedin_url.startsWith("http") ? p.linkedin_url : `https://${p.linkedin_url}`} target="_blank" rel="noreferrer">profile</a> : "—"}</dd>
      </dl>
      <h3>Why they are listed</h3>
      <ul className="ev-list">
        {(m.data?.memberships ?? []).map((x) => (
          <li key={x.source_id}>
            <strong>{x.label}</strong>{!x.active && <span className="muted small"> (no longer listed)</span>}
            <div className="small">{x.source_reason}</div>
          </li>
        ))}
      </ul>
      <p className="small"><Link to={`/people/${run.person_id}`}>Person page: every version, start a new one →</Link></p>
    </>
  );
}

// ------------------------------------------------------------------ what one source gave

function SummaryPanel({ run, source, process, onSelect }: { run: Run; source: string; process: ProcessDef; onSelect: (s: Sel) => void }) {
  const ix = graphIndex(run);
  const facts = ix.factsBySource.get(source) ?? [];
  const steps = new Map<string, CalcNode>();
  facts.forEach((f) => (ix.citedBy.get(f.id) ?? []).forEach((c) => steps.set(c, ix.calc.get(c)!)));
  const stageLabel = (n: CalcNode) => process.stages.find((s) => s.id === n.stage)?.label ?? n.stage;
  const own = ownContribution(ix, source);
  const pages = run.evidence.filter((e) => e.source === source && e.url);
  const job = run.jobs.find((j) => j.source === source);
  return (
    <>
      <div className="eyebrow">What this source gave</div>
      <h2>{sourceLabel(process, source)}</h2>
      {job && (
        <p className="small">
          <button className="link" onClick={() => onSelect({ type: "job", id: `source.${source}` })}>
            {JOB_LABEL[job.state]}{job.reused_from_run ? " (reused from an earlier version)" : ""}
          </button>
        </p>
      )}
      {own && (
        <p>
          On its own this source gives{" "}
          <button className="link" onClick={() => onSelect({ type: "calc", id: own.id })}>{own.label}: <strong>{own.display}</strong></button>.
        </p>
      )}
      {pages.length > 0 && (
        <ul className="ev-list">
          {pages.map((e) => <li key={e.id}><span className="small">{e.title}</span><div><PageLink url={e.url} full /></div></li>)}
        </ul>
      )}
      <h3>Data taken from it ({facts.length})</h3>
      <ul className="ev-list">
        {facts.map((f) => (
          <li key={f.id}>
            <button className="link" onClick={() => onSelect({ type: "fact", id: f.id })}>{factLabel(f, process)}</button>{" "}
            <span className={`pill fact-${isMerged(f) ? "merged" : f.status}`}>{factStatus(f)}</span>
            <div className="small muted">{f.summary || factSummary(f.value)}</div>
          </li>
        ))}
      </ul>
      <h3>Where it was used ({steps.size})</h3>
      {steps.size === 0 && <p className="muted small">{run.result ? "No calculation step used it." : "The calculation has not been run yet."}</p>}
      <ul className="ev-list">
        {[...steps.values()].map((n) => (
          <li key={n.id}>
            <button className="link" onClick={() => onSelect({ type: "calc", id: n.id })}>{n.label}</button>
            <span className="muted small"> · {stageLabel(n)}{n.display ? ` · ${n.display}` : ""}</span>
          </li>
        ))}
      </ul>
    </>
  );
}

// ------------------------------------------------------------------ a source

function JobPanel({
  run,
  gid,
  process,
  onChanged,
  onEvidence,
  onSelect,
}: {
  run: Run;
  gid: string;
  process: ProcessDef;
  onChanged: () => void;
  onEvidence: (id: number) => void;
  onSelect: (s: Sel) => void;
}) {
  const me = useMe();
  const source = gid.replace(/^source\./, "");
  const job = run.jobs.find((j) => j.source === source);
  const meta = process.sources.find((s) => s.id === source);
  const [pasting, setPasting] = useState(false);
  const [fields, setFields] = useState<Record<string, string>>({});
  if (!job) return <p>Unknown source.</p>;
  const ev = run.evidence.filter((e) => e.source === source);
  const facts = run.facts.filter((f) => f.evidence_id && ev.some((e) => e.id === f.evidence_id));
  const editable = can(me, "researcher", "head_dr") && !["approved", "awaiting_approval"].includes(run.status);
  const last = job.steps?.at(-1);
  const shared = last ? run.jobs.filter((j) => j !== job && j.steps?.some((s) => s.at === last.at && s.text === last.text && s.url === last.url)) : [];

  return (
    <>
      <div className="eyebrow">Source</div>
      <h2>{meta?.label ?? source}</h2>
      <p className="muted">{meta?.what}</p>
      <dl className="kv">
        <dt>State</dt>
        <dd><span className={`pill job-${job.state}`}>{JOB_LABEL[job.state]}</span>{job.required ? " · required" : " · optional"}</dd>
        <dt>Read by</dt><dd>{meta?.collector === "onprem" ? "The campus database connection" : meta?.browser_account ? "Claude, in a signed-in browser" : meta?.collector === "agent" ? "Claude, on the public web" : meta?.lane === "internal" ? "Fixed n8n workflow, read-only" : "Fixed look-up"}</dd>
        <dt>Attempts</dt><dd>{job.attempts}</dd>
        <dt>Finished</dt><dd>{when(job.finished_at)}</dd>
        {job.reused_from_run && (<><dt>Reused</dt><dd>Evidence carried over from an earlier version</dd></>)}
      </dl>
      {job.detail && <RichText className="detail" text={job.detail} />}
      {job.state === "needs_human" && (
        <p className="warn-note">
          The site wants proof that a person is there. {me && run.runner === me.email
            ? "Press Pass the check: the page opens in your private browser. Complete it there, and the research carries on by itself."
            : `${run.runner ?? "The researcher"} can pass it, because the research uses their browser.`}
        </p>
      )}
      {job.last_error && <div className={["queued", "running"].includes(job.state) ? "muted small" : "error"}>{job.last_error}</div>}
      {job.required && !["done", "empty", "manual", "not_applicable", "waiting", "queued", "running"].includes(job.state) && (
        <p className="warn-note">This source is required. Until it is checked the result cannot be relied on: missing data must mean "checked and absent", never "not looked at".</p>
      )}

      {editable && (
        <div className="btn-row">
          <ActionButton disabled={["waiting", "queued", "running"].includes(job.state)} onClick={() => api.post(`/api/runs/${run.id}/jobs/${source}/retry`).then(onChanged)}>Retry this source</ActionButton>
          {job.state === "needs_human" && me && run.runner === me.email && (
            <ActionButton className="btn primary" onClick={() => openCheck(run.id, source)}>Pass the check</ActionButton>
          )}
          {job.state === "needs_login" && meta?.browser_account && me && run.runner === me.email && (
            <ActionButton className="btn primary" onClick={() => openLogin(meta.browser_account!)}>Sign in</ActionButton>
          )}
          <button className="btn" onClick={() => setPasting(!pasting)}>Paste manually</button>
        </div>
      )}

      {pasting && (
        <form
          className="paste"
          onSubmit={(e) => e.preventDefault()}
        >
          <p className="muted small">Paste what you found. Claude reads it like any other evidence and proposes facts for you to confirm.</p>
          {(meta?.paste_fields.length ? meta.paste_fields : ["notes"]).map((f) => (
            <label key={f} className="field">
              <span>{f.replace(/_/g, " ")}</span>
              <textarea rows={f === "notes" || f.includes("text") ? 5 : 2} value={fields[f] ?? ""} onChange={(e) => setFields({ ...fields, [f]: e.target.value })} />
            </label>
          ))}
          <label className="field">
            <span>source URL</span>
            <input value={fields.url ?? ""} onChange={(e) => setFields({ ...fields, url: e.target.value })} />
          </label>
          <ActionButton
            className="btn primary"
            disabled={!Object.values(fields).some((v) => v.trim())}
            onClick={async () => {
              await api.post(`/api/runs/${run.id}/jobs/${source}/manual`, { fields });
              setPasting(false);
              setFields({});
              onChanged();
            }}
          >
            Save evidence
          </ActionButton>
        </form>
      )}

      {job.steps?.length > 0 && (
        <details className="trail" open={job.state === "running"}>
          <summary>What Claude did ({job.steps.length})</summary>
          {shared.length > 0 && <p className="muted small">Claude checks this source together with {listed(shared.map((j) => sourceLabel(process, j.source)), 4)}, so the steps are for all of them.</p>}
          <StepList steps={job.steps} />
        </details>
      )}

      <h3>Pages read ({ev.length})</h3>
      {ev.length === 0 && <p className="muted small">None.</p>}
      <ul className="ev-list">
        {ev.map((e) => (
          <li key={e.id}>
            <strong className="ev-title">{e.title || e.url || `Evidence #${e.id}`}</strong>
            <div className="ev-actions">
              <button className="link" onClick={() => onEvidence(e.id)}>Read what was saved</button>
              <PageLink url={e.url} full />
            </div>
            <div className="muted small">Saved {when(e.fetched_at)}</div>
          </li>
        ))}
      </ul>
      <h3>Facts read from it ({facts.length})</h3>
      <ul className="ev-list">
        {facts.map((f) => (
          <li key={f.id}>
            <button className="link" onClick={() => onSelect({ type: "fact", id: f.id })}>{factLabel(f, process)}</button>
            <span className={`pill fact-${isMerged(f) ? "merged" : f.status}`}>{factStatus(f)}</span>
            <div className="small muted">{f.summary || factSummary(f.value)}</div>
          </li>
        ))}
      </ul>
    </>
  );
}

// ------------------------------------------------------------------ a fact

/** Why Claude counted this entry together with another one, and which one was kept. */
export function MergedInto({ run, process, fact }: { run: Run; process: ProcessDef; fact: Fact }) {
  if (!isMerged(fact)) return null;
  const kept = run.facts.filter((f) => fact.same_as?.includes(f.id));
  const from = (f: Fact) => sourceLabel(process, run.evidence.find((e) => e.id === f.evidence_id)?.source ?? "");
  return (
    <div className="merged small">
      {fact.merge_note}
      {kept.map((f) => <div key={f.id}>Kept instead: <strong>{f.summary || factSummary(f.value)}</strong> <span className="muted">({from(f)})</span></div>)}
    </div>
  );
}

export function FactChecks({ fact }: { fact: Fact }) {
  if (!fact.checks?.length || fact.status === "rejected") return null;
  return (
    <ul className="fact-checks">
      {fact.checks.map((c) => <li key={c}>{c}</li>)}
    </ul>
  );
}

export type FactMode = "read" | "correct" | "reject";

export function FactPanel({
  run,
  process,
  fact,
  onChanged,
  onEvidence,
  start,
  onClose,
}: {
  run: Run;
  process: ProcessDef;
  fact: Fact | undefined;
  onChanged: () => void;
  onEvidence: (id: number, quote?: string | null) => void;
  onClose?: () => void;                // in the Facts table: close the row again when done
  start?: FactMode;                    // open on the correction form or the reasons for rejecting
}) {
  const me = useMe();
  const [mode, setMode] = useState<FactMode>(start ?? "read");
  useEffect(() => setMode(start ?? "read"), [start, fact?.id]);
  const done = () => { setMode("read"); onClose?.(); };
  const inTable = !!onClose;           // the row above already shows the name, status and warnings
  if (!fact) return <p>This fact no longer exists.</p>;
  const editable = can(me, "researcher", "head_dr") && !["approved", "awaiting_approval", "collecting", "blocked"].includes(run.status);
  const def = factKeyDef(process, fact.key);
  const ev = run.evidence.find((e) => e.id === fact.evidence_id);
  const decide = (status: string, extra: object = {}) =>
    api.patch(`/api/facts/${fact.id}`, { status, ...extra }).then(() => {
      done();
      onChanged();
    });

  return (
    <>
      {!inTable && (
        <>
          <div className="eyebrow">{def?.label ?? "Fact"}</div>
          <h2>{factLabel(fact, process)}</h2>
          {fact.summary && <p>{fact.summary}</p>}
        </>
      )}
      {!inTable && <span className={`pill fact-${isMerged(fact) ? "merged" : fact.status}`}>{factStatus(fact)}</span>}
      {fact.decided_by && fact.decided_by !== "automatic" && <span className="muted small"> by {fact.decided_by}</span>}
      {!inTable && <MergedInto run={run} process={process} fact={fact} />}
      {fact.decided_by === "automatic" && fact.status === "confirmed" && (
        <p className="muted small">Its quote was found in the source and it needs no check. You can still correct or reject it.</p>
      )}
      {!inTable && <FactChecks fact={fact} />}
      {mode === "read" && (
        <dl className="kv">
          {factRows(def, fact.value).map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{v}</dd></Fragment>)}
        </dl>
      )}
      {fact.original_value != null && (
        <p className="muted small">Claude originally read: {factSummary(fact.original_value)}. Reason for the correction: {fact.reason}</p>
      )}
      {fact.validation_error && <div className="error">This value does not fit the fact's format: {fact.validation_error}</div>}
      {fact.quote && (
        <blockquote className={fact.quote_verified ? "quote ok" : "quote unverified"}>
          “{fact.quote}”
          <div className="small">
            {fact.quote_verified ? "Found word for word in the evidence." : "Not found word for word in the evidence: check it."}
          </div>
        </blockquote>
      )}
      {fact.note && <p className="detail">Claude's note: {fact.note}</p>}
      <dl className="kv small">
        <dt>From</dt>
        <dd>{ev ? <><button className="link" onClick={() => onEvidence(ev.id, fact.quote)}>{ev.title || ev.url || ev.source}</button><div><PageLink url={ev.url} full /></div></> : "Entered by a researcher"}</dd>
        <dt>Read by</dt><dd>{fact.extracted_by}{fact.prompt_version ? ` (prompt ${fact.prompt_version})` : ""}</dd>
      </dl>
      {can(me, "researcher", "head_dr") && <LookupTrail asked={(run.lookups ?? []).filter((l) => l.result_fact_id === fact.id)} run={run} onEvidence={onEvidence} />}

      {editable && mode === "read" && (
        <div className="btn-row">
          {fact.status !== "confirmed" && (
            <ActionButton className="btn primary" disabled={!!fact.validation_error} title={fact.validation_error ? "Correct it first" : undefined} onClick={() => decide("confirmed")}>Keep</ActionButton>
          )}
          <button className="btn" onClick={() => setMode("correct")}>Correct</button>
          {fact.status !== "rejected" && <button className="btn danger-quiet" onClick={() => setMode("reject")}>Reject</button>}
        </div>
      )}
      {editable && mode === "correct" && (
        <FactForm def={def} value={fact.value} askWhy submit="Save correction"
          onSubmit={(value, reason) => decide("corrected", { value, reason })} onCancel={() => (start && start !== "read" ? done() : setMode("read"))} />
      )}
      {editable && mode === "reject" && (
        <RejectForm onReject={(reject_kind, reason) => decide("rejected", { reject_kind, reason })} onCancel={() => (start && start !== "read" ? done() : setMode("read"))} />
      )}
    </>
  );
}

// ------------------------------------------------------------------ a calculation step

function CalcPanel({
  run,
  process,
  node,
  onSelect,
  onChanged,
}: {
  run: Run;
  process: ProcessDef;
  node: CalcNode | undefined;
  onSelect: (s: Sel) => void;
  onChanged: () => void;
}) {
  if (!node) return <p>This step is not in the current calculation.</p>;
  const all = new Map((run.result?.nodes ?? []).map((n) => [n.id, n]));
  const usedBy = (run.result?.nodes ?? []).filter((n) => n.inputs.includes(node.id));
  return (
    <>
      <div className="eyebrow">Calculation step · {process.stages.find((s) => s.id === node.stage)?.label ?? node.stage}</div>
      <h2>{node.label}</h2>
      <div className="big-value">{node.display}</div>
      {node.formula && (
        <>
          <h3>Formula</h3>
          <code className="formula">{node.formula}</code>
        </>
      )}
      {node.working && (
        <>
          <h3>Working</h3>
          <code className="formula">{node.working}</code>
        </>
      )}
      {node.inputs.length > 0 && (
        <>
          <h3>Comes from</h3>
          <ul className="ev-list">
            {node.inputs.map((i) => (
              <li key={i}>
                <button
                  className="link"
                  onClick={() => onSelect(i.startsWith("source.") ? { type: "job", id: i } : { type: "calc", id: i })}
                >
                  {all.get(i)?.label ?? i}
                </button>
                <span className="muted small"> {all.get(i)?.display}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      {node.evidence.length > 0 && (
        <>
          <h3>Facts and references</h3>
          <ul className="ev-list">
            {node.evidence.map((e) => {
              const f = e.startsWith("fact:") ? run.facts.find((x) => x.id === Number(e.slice(5))) : undefined;
              return (
                <li key={e}>
                  {f ? <button className="link" onClick={() => onSelect({ type: "fact", id: f.id })}>{factLabel(f, process)}</button> : <span>{e}</span>}
                </li>
              );
            })}
          </ul>
        </>
      )}
      {node.rules.length > 0 && (
        <>
          <h3>Rules applied</h3>
          {node.rules.map((r) => (
            <div key={r.id} className="rule">
              <div className="rule-head">
                <code>{r.id}</code> <Tag tag={r.tag} /> <span className="muted small">{r.ref}</span>
              </div>
              <div className="small">{r.text}</div>
              {r.value !== undefined && <div className="small muted">Value: <code>{JSON.stringify(r.value)}</code></div>}
            </div>
          ))}
        </>
      )}
      {node.notes.length > 0 && (
        <>
          <h3>Notes</h3>
          <ul>{node.notes.map((n, i) => <li key={i} className="small">{n}</li>)}</ul>
        </>
      )}
      {usedBy.length > 0 && (
        <>
          <h3>Feeds into</h3>
          <ul className="ev-list">
            {usedBy.map((n) => (
              <li key={n.id}><button className="link" onClick={() => onSelect({ type: "calc", id: n.id })}>{n.label}</button></li>
            ))}
          </ul>
        </>
      )}
      <Threads run={run} nodeId={node.id} onChanged={onChanged} />
    </>
  );
}

// ------------------------------------------------------------------ Ask / Challenge

function Threads({ run, nodeId, onChanged }: { run: Run; nodeId: string; onChanged: () => void }) {
  const me = useMe();
  const threads = run.threads.filter((t) => t.node_id === nodeId);
  const [kind, setKind] = useState<"ask" | "challenge" | "rule_wrong">("ask");
  const [body, setBody] = useState("");
  const [replies, setReplies] = useState<Record<number, string>>({});
  const KIND = { ask: "Question", challenge: "Challenge", rule_wrong: "Rule looks wrong" };

  return (
    <section className="threads">
      <h3>Ask or challenge this step</h3>
      <p className="muted small">
        Claude answers from the evidence and the rules. It cannot change a number. A "rule looks wrong" flag goes to the
        questions on the Methodology page for the Head of DR.
      </p>
      {threads.map((t) => (
        <div key={t.id} className={`thread st-${t.status}`}>
          <div className="thread-head">
            <span className="tag">{KIND[t.kind]}</span>
            <span className="muted small">{t.status}</span>
          </div>
          {(t.messages ?? []).map((m, i) => (
            <div key={i} className={m.author === "claude" ? "msg claude" : m.author === "system" ? "msg system" : "msg"}>
              <div className="msg-author">{m.author === "claude" ? "Claude" : m.author} · <span className="muted">{when(m.at)}</span></div>
              <RichText className="msg-body" text={m.body} />
            </div>
          ))}
          {can(me, "researcher", "head_dr") && t.status !== "resolved" && (
            <div className="reply">
              <input
                placeholder="Reply"
                value={replies[t.id] ?? ""}
                onChange={(e) => setReplies({ ...replies, [t.id]: e.target.value })}
              />
              <ActionButton
                disabled={!replies[t.id]?.trim()}
                onClick={async () => {
                  await api.post(`/api/threads/${t.id}/messages`, { body: replies[t.id] });
                  setReplies({ ...replies, [t.id]: "" });
                  onChanged();
                }}
              >
                Send
              </ActionButton>
              <ActionButton className="btn quiet" onClick={() => api.post(`/api/threads/${t.id}/resolve`).then(onChanged)}>Resolve</ActionButton>
            </div>
          )}
        </div>
      ))}
      {can(me, "researcher", "head_dr") && (
        <div className="new-thread">
          <div className="seg" role="radiogroup" aria-label="Type">
            {(Object.keys(KIND) as (keyof typeof KIND)[]).map((k) => (
              <button key={k} role="radio" aria-checked={kind === k} className={kind === k ? "on" : ""} onClick={() => setKind(k)}>
                {KIND[k]}
              </button>
            ))}
          </div>
          <textarea
            rows={3}
            placeholder={kind === "ask" ? "Why is this value what it is?" : kind === "challenge" ? "What do you think is wrong, and what should it be?" : "Which rule, and why does it give the wrong answer here?"}
            value={body}
            onChange={(e) => setBody(e.target.value)}
          />
          <ActionButton
            className="btn primary"
            disabled={!body.trim()}
            onClick={async () => {
              await api.post(`/api/runs/${run.id}/threads`, { node_id: nodeId, kind, body });
              setBody("");
              onChanged();
            }}
          >
            Send to Claude
          </ActionButton>
        </div>
      )}
    </section>
  );
}
