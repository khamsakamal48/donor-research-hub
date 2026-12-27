// One person's research (the right-hand side of the Net worth research tab): the picture of sources → data →
// calculation → result, the facts to confirm, the evidence, and version comparison. Labels, routes, result classes
// and columns all come from the research process the run was made under.
import { Fragment, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, download } from "../api";
import { can, useMe } from "../App";
import { FeedbackDialog } from "./Feedback";
import Paused from "./Paused";
import RichText from "./RichText";
import DatabaseUpdate from "./DatabaseUpdate";
import DataView from "./DataView";
import AddFact from "./AddFact";
import PayNeeded from "./PayNeeded";
import { MethodDialog } from "./MethodNote";
import StoryPanel from "./StoryPanel";
import { openCheck } from "../pages/Logins";
import NodePanel, { FactChecks, FactPanel, MergedInto, type FactMode } from "./NodePanel";
import NetWorthPicture from "./NetWorthPicture";
import { factLabel, type Sel } from "./RunGraph";
import { ActionButton, Band, ErrorNote, Modal, PageLink, StatusPill, useLoad } from "./ui";
import { cr, factStatus, factSummary, isMerged, readBy, when } from "../format";
import { netWorth } from "../netWorth";
import { runState } from "../runState";
import { factKeyDef, routeLabel, sourceLabel, useRunProcess } from "../process";
import { looking, JOB_LABEL, type EngineResult, type Fact, type ProcessDef, type Run } from "../types";

type Tab = "graph" | "facts" | "evidence" | "compare";

export default function RunView({ runId, initialSel }: { runId: number; initialSel?: Sel | null }) {
  const me = useMe();
  const nav = useNavigate();
  const { data: run, error, reload: reloadRun } = useLoad(
    () => api.get<Run>(`/api/runs/${runId}`),
    [runId],
    (r) => ["collecting", "extracting", "blocked"].includes(r.status) || r.jobs.some((j) => ["queued", "running"].includes(j.state)) || !!r.blanks?.some(looking),
    3000,
  );
  const reload = async () => { await reloadRun(); };
  const proc = useRunProcess(run);
  const [tab, setTab] = useState<Tab>("graph");
  const [sel, setSel] = useState<Sel | null>(initialSel ?? null);
  const [evidence, setEvidence] = useState<{ id: number; quote?: string | null } | null>(null);
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  // The text beside the picture. A calculation box opens its step there; `details` shows the box itself instead.
  const [storyOpen, setStoryOpen] = useState(false);
  const [stepId, setStepId] = useState<string | null>(null);
  const [details, setDetails] = useState(false);
  const [jump, setJump] = useState(0);
  const [method, setMethod] = useState<string | null>(null);
  const pick = (s: Sel | null, from: "graph" | "panel" | "link") => {
    setSel(s);
    setDetails(from === "panel");
    if (from !== "panel" && s?.type === "calc") setJump((n) => n + 1);
    if (from === "link") setTab("graph");
  };

  useEffect(() => {
    setSel(initialSel ?? null);
    setStoryOpen(false);
    setTab("graph");
    setStepId(null);
    setDetails(false);
    setMethod(null);
    if (initialSel?.type === "calc") setJump((n) => n + 1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runId]);

  const model = useMemo(() => (run?.result && proc ? netWorth(run, proc) : null), [run, proc]);

  if (error && !run) return <div className="run-view"><ErrorNote error={error} /></div>;
  if (!run || !proc) return <div className="run-view loading">Loading…</div>;

  const r = run.result;
  const researcher = can(me, "researcher", "head_dr");
  const open = ["awaiting_confirmation", "calculated", "returned"].includes(run.status);
  const pending = run.facts.filter((f) => f.status === "proposed").length;
  const story = run.story ?? [];
  const stepOfSel = sel?.type === "calc" && !details ? story.find((s) => s.nodes.includes(sel.id)) : undefined;
  const reading = stepOfSel || (!sel && storyOpen && story.length > 0);
  const step = stepOfSel ?? story.find((s) => s.id === stepId);
  const mark = stepOfSel && sel?.type === "calc" ? sel.id : null;
  const methodId = r?.headline_note ? story.find((s) => s.method)?.method : undefined;
  const done = !!r; // a result, with or without a figure: the picture says it, so nothing above repeats it
  const top = model?.parts[0];
  const share = model && top ? Math.round((top.value / model.value) * 100) : 0;
  const state = runState(run, proc);
  const busy = ["collecting", "extracting", "blocked"].includes(run.status);

  const pay = r && <PayNeeded run={run} result={r} process={proc} onChanged={reload} onEvidence={(id, quote) => setEvidence({ id, quote })} />;
  // Without a net worth, adding pay is the whole story: the picture shows it instead of saying it twice.
  const needInside = tab === "graph" && !!r?.incomplete && (r.jobs_without_pay?.length ?? 0) > 0;

  return (
    <div className="run-view">
      <header className="run-head">
        <div className="run-title">
          <h1><Link to={`/people/${run.person_id}`} className="plain">{run.person.full_name}</Link>{model ? `: about ${cr(model.value)}` : done ? ": no net worth" : `: ${state.title}`}</h1>
          <div className="muted">
            {[run.person.current_title, run.person.current_company].filter(Boolean).join(", ")}
            {run.person.grad_year ? ` · ${run.person.department ?? ""} ${run.person.grad_year}` : ""}
            {top && `. ${share === 100 ? "All" : `${share}%`} of it is ${top.label.toLowerCase()}.`}
          </div>
          <div className="run-meta">
            <StatusPill status={run.status} incomplete={r?.incomplete} />
            <select
              aria-label="Version"
              value={run.id}
              onChange={(e) => nav(`/research/${e.target.value}`)}
            >
              {run.versions.map((v) => (
                <option key={v.id} value={v.id}>
                  v{v.version} · {v.status.replace(/_/g, " ")}{v.headline_value ? ` · ${cr(v.headline_value)}` : ""}
                </option>
              ))}
            </select>
            <span className="muted small">
              started {when(run.started_at)} by {run.started_by} · {proc.label} v{proc.version}
              {!proc.installed && " (no longer installed)"}
            </span>
          </div>
        </div>
      </header>

      {(busy || !done) && <span className="sr" role="status">{state.phase === "paused" ? state.headline : state.title}</span>}
      {run.status === "blocked" && (done || tab !== "graph") ? <Paused run={run} headline={state.headline} onChanged={reload} /> : (busy || !done) && (
        <div className={`run-now${state.phase === "paused" ? " stopped" : ""}`}>
          <p>{state.headline}{busy && done ? " The net worth below is from before this check." : ""}</p>
          {researcher && !done && state.phase === "person" && pending > 0 && tab !== "facts" && <button className="btn primary" onClick={() => setTab("facts")}>Check {pending} {pending === 1 ? "fact" : "facts"}</button>}
        </div>
      )}

      {!needInside && pay}

      <div className="run-actions">
        <div className="tabs" role="tablist">
          {(["graph", "facts", "evidence", "compare"] as Tab[]).map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>
              {t === "graph" ? "Research picture" : t === "facts" ? `Facts${pending ? ` (${pending} to check)` : ""}` : t === "evidence" ? `Evidence (${run.evidence.length})` : "Compare versions"}
            </button>
          ))}
        </div>
        <div className="btn-row">
          {researcher && open && (
            <ActionButton
              className="btn primary"
              disabled={run.routes.length === 0}
              title={run.routes.length === 0 ? "Confirm the route first" : undefined}
              confirm={pending ? `${pending} ${pending === 1 ? "fact has" : "facts have"} not been checked and will be left out. Calculate anyway?` : undefined}
              onClick={async () => {
                await api.post<EngineResult>(`/api/runs/${run.id}/calculate`, {});
                await reload();
                setTab("graph");
              }}
            >
              {r ? "Recalculate" : "Calculate net worth"}
            </ActionButton>
          )}
          <button className="btn" onClick={() => setFeedbackOpen(true)}>
            Leadership feedback{run.feedback?.n ? ` (${run.feedback.n})` : ""}
          </button>
          {r && (
            <ActionButton className="btn quiet" onClick={() => download(`/api/runs/${run.id}/brief.pdf`, "brief.pdf")}>Download brief</ActionButton>
          )}
        </div>
      </div>

      {run.decision_note && (
        <div className={run.status === "returned" ? "notice warn" : "notice"}>
          {run.status === "returned" ? "Returned" : "Decision"} by {run.decided_by}: {run.decision_note}
        </div>
      )}

      {tab === "graph" && (
        <>
          {!done && (open || run.routes.length > 0 || run.route_suggestion) && <RoutesBar run={run} process={proc} onChanged={reload} />}
          {done && pending > 0 && (
            <p className="notice row"><span>{pending} {pending === 1 ? "fact" : "facts"} still to check.</span><button className="btn small" onClick={() => setTab("facts")}>Check facts</button></p>
          )}
          <NetWorthPicture
            run={run}
            process={proc}
            model={model}
            state={state}
            whatToDo={run.status === "blocked" ? <Paused run={run} onChanged={reload} /> : undefined}
            selected={reading ? null : sel}
            follow={reading && step ? { key: `${step.id}:${mark ?? ""}`, ids: step.nodes, mark } : null}
            mayGraph={researcher}
            onSelect={(s) => { if (!s) setStoryOpen(false); pick(s, "graph"); }}
            onExplain={story.length > 0 && !reading && !sel ? () => { setStoryOpen(true); setJump((n) => n + 1); } : undefined}
            onMethod={methodId ? () => setMethod(methodId) : undefined}
            onRetry={researcher && run.status !== "approved" ? (source) => api.post(`/api/runs/${run.id}/jobs/${source}/retry`).then(reload) : undefined}
            onCheck={me && run.runner === me.email ? (source) => openCheck(run.id, source) : undefined}
            need={needInside ? pay : undefined}
            panel={reading ? (
              <StoryPanel
                steps={story}
                active={step?.id ?? null}
                mark={mark}
                jump={jump ? String(jump) : ""}
                note={r?.headline_note}
                onStep={(id, how) => {
                  setSel(null);
                  setStoryOpen(true);
                  setStepId(id);
                  if (how === "click") setJump((n) => n + 1);
                }}
                onNode={(id) => pick({ type: "calc", id }, "panel")}
                onMethod={setMethod}
                onClose={() => { setSel(null); setStoryOpen(false); }}
              />
            ) : sel ? (
              <NodePanel
                run={run}
                sel={sel}
                process={proc}
                onSelect={(s) => pick(s, "panel")}
                onStory={story.length > 0 ? () => {
                  const back = sel.type === "calc" ? story.find((s) => s.nodes.includes(sel.id))?.id : undefined;
                  if (back) setStepId(back);
                  pick(null, "graph");
                  setStoryOpen(true);
                  setJump((n) => n + 1);
                } : undefined}
                onChanged={reload}
                onEvidence={(eid, quote) => setEvidence({ id: eid, quote })}
              />
            ) : null}
          />
          {r && researcher && <DatabaseUpdate run={run} />}
          {r && (r.flags.some((f) => f.about !== "pay") || (r.sop_gap_rules_used?.length ?? 0) > 0) && (
            <div className="flags">
              {r.flags.filter((f) => f.about !== "pay").map((f, i) => (
                <div key={i} className={`flag sev-${f.severity}`}>
                  {f.node ? <button className="link" onClick={() => pick({ type: "calc", id: f.node! }, "link")}>{f.text}</button> : f.text}
                </div>
              ))}
              {(r.sop_gap_rules_used?.length ?? 0) > 0 && (
                <div className="flag sev-gap">
                  Uses rules the SOP leaves unclear ({r.sop_gap_rules_used.join(", ")}); see Methodology. The result shows the
                  conservative reading.
                </div>
              )}
            </div>
          )}
          {done && <RoutesBar run={run} process={proc} onChanged={reload} />}
        </>
      )}

      {tab === "facts" && <FactsTab run={run} process={proc} onChanged={reload} onEvidence={(eid, quote) => setEvidence({ id: eid, quote })} />}
      {tab === "evidence" && <EvidenceTab run={run} process={proc} onOpen={(eid) => setEvidence({ id: eid })} />}
      {tab === "compare" && <CompareTab run={run} process={proc} />}

      {method && r && <MethodDialog id={method} processId={run.process_id} version={r.ruleset.version} onClose={() => setMethod(null)} />}
      {evidence && <EvidenceViewer id={evidence.id} process={proc} quote={evidence.quote} onClose={() => setEvidence(null)} />}
      {feedbackOpen && (
        <FeedbackDialog personId={run.person_id} name={run.person.full_name} runId={run.id} onClose={() => setFeedbackOpen(false)} onChanged={reload} />
      )}
    </div>
  );
}

function RoutesBar({ run, process, onChanged }: { run: Run; process: ProcessDef; onChanged: () => void }) {
  const me = useMe();
  const sugg = run.route_suggestion?.suggestion;
  const [routes, setRoutes] = useState<string[]>(run.routes.length ? run.routes : sugg?.routes ?? []);
  useEffect(() => setRoutes(run.routes.length ? run.routes : sugg?.routes ?? []), [run.id, run.routes.join(), sugg?.routes.join()]);
  const editable = can(me, "researcher", "head_dr") && ["awaiting_confirmation", "calculated", "returned"].includes(run.status);
  const changed = routes.slice().sort().join() !== run.routes.slice().sort().join();
  if (process.routes.length === 0) return null;
  return (
    <div className="routes-bar">
      <div>
        <strong>Route</strong>{" "}
        <span className="muted small">which calculation applies; Claude suggests, the researcher decides</span>
      </div>
      <div className="route-chips">
        {process.routes.map(({ id: rt, label, description }) => (
          <label key={rt} className={routes.includes(rt) ? "chip on" : "chip"} title={description}>
            <input
              type="checkbox"
              disabled={!editable}
              checked={routes.includes(rt)}
              onChange={() => setRoutes(routes.includes(rt) ? routes.filter((x) => x !== rt) : [...routes, rt])}
            />
            {label}
            {sugg?.routes.includes(rt) && <span className="sugg" title="Suggested by Claude">suggested</span>}
          </label>
        ))}
        {editable && (changed || run.routes.length === 0) && (
          <ActionButton className="btn primary small" disabled={routes.length === 0} onClick={() => api.post(`/api/runs/${run.id}/routes`, { routes }).then(onChanged)}>
            Confirm route
          </ActionButton>
        )}
      </div>
      {sugg && (
        <details className="sugg-why">
          <summary className="small">Why Claude suggested {sugg.routes.map((x) => routeLabel(process, x)).join(" + ") || "no route"}</summary>
          <RichText className="small" text={sugg.reasons} />
          {sugg.ambiguities && (
            <div className="sugg-check">
              <strong>Check before you confirm</strong>
              <RichText className="small" text={sugg.ambiguities} />
            </div>
          )}
        </details>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ Facts tab

function FactsTab({ run, process, onChanged, onEvidence }: { run: Run; process: ProcessDef; onChanged: () => void; onEvidence: (id: number, q?: string | null) => void }) {
  const me = useMe();
  const [open, setOpen] = useState<number | null>(null);
  const [mode, setMode] = useState<FactMode>("read");
  const show = (id: number, m: FactMode = "read") => { setMode(m); setOpen(open === id && m === mode ? null : id); };
  const [adding, setAdding] = useState(false);
  const editable = can(me, "researcher", "head_dr") && ["awaiting_confirmation", "calculated", "returned", "extracting"].includes(run.status);
  const groups = useMemo(() => {
    const m = new Map<string, Fact[]>();
    for (const f of run.facts) {
      const k = factKeyDef(process, f.key)?.key ?? f.key;
      m.set(k, [...(m.get(k) ?? []), f]);
    }
    const order = (k: string) => {
      const i = process.fact_keys.findIndex((x) => x.key === k);
      return i < 0 ? 999 : i;
    };
    return [...m.entries()].sort((a, b) => order(a[0]) - order(b[0]));
  }, [run.facts, process]);
  const waiting = groups.flatMap(([, fs]) => fs.filter((f) => f.status === "proposed"));
  const settled = groups.map(([k, fs]) => [k, fs.filter((f) => f.status !== "proposed")] as const).filter(([, fs]) => fs.length);
  const automatic = run.facts.filter((f) => f.decided_by === "automatic" && f.status === "confirmed").length;
  const merged = run.facts.filter(isMerged).length;
  const decide = (f: Fact, status: string, extra: object = {}) =>
    api.patch(`/api/facts/${f.id}`, { status, ...extra }).then(onChanged);

  const row = (f: Fact) => (
    <Fragment key={f.id}>
      <tr className={`fact-row row-${isMerged(f) ? "merged" : f.status}`} onClick={() => show(f.id, open === f.id ? mode : "read")}>
        <td><span className={`pill fact-${isMerged(f) ? "merged" : f.status}`}>{factStatus(f)}</span></td>
        <td>
          <strong>{factLabel(f, process)}</strong><div className="small">{f.summary || factSummary(f.value)}</div>
          <FactChecks fact={f} />
          <MergedInto run={run} process={process} fact={f} />
        </td>
        <td className="small quote-cell">
          {f.quote ? `“${f.quote.slice(0, 160)}${f.quote.length > 160 ? "…" : ""}”` : <span className="muted">no quote</span>}
          {f.quote && !f.quote_verified && <span className="tag tag-gap">not found in the source</span>}
          {f.validation_error && <span className="tag tag-gap">invalid</span>}
        </td>
        <td className="muted small">
          {sourceOf(f)}<div>{readBy(f.extracted_by)}</div>
          <PageLink url={run.evidence.find((e) => e.id === f.evidence_id)?.url} />
        </td>
        {f.status === "proposed" && editable && (
          <td onClick={(e) => e.stopPropagation()}>
            <div className="btn-row fact-decide">
              <ActionButton className="btn small primary" disabled={!!f.validation_error} title={f.validation_error ? "Correct the value first" : undefined} onClick={() => decide(f, "confirmed")}>Keep</ActionButton>
              <button className="btn small" onClick={() => show(f.id, "correct")}>Correct</button>
              <button className="btn small danger-quiet" onClick={() => show(f.id, "reject")}>Reject</button>
            </div>
          </td>
        )}
      </tr>
      {open === f.id && (
        <tr className="fact-open">
          <td colSpan={5}>
            <FactPanel run={run} process={process} fact={f} start={mode} onClose={() => setOpen(null)} onChanged={onChanged} onEvidence={onEvidence} />
          </td>
        </tr>
      )}
    </Fragment>
  );
  const sourceOf = (f: Fact) => {
    const ev = run.evidence.find((e) => e.id === f.evidence_id);
    return ev ? sourceLabel(process, ev.source) : "";
  };

  return (
    <div className="facts-tab">
      <div className="row">
        <p className="muted">
          Claude compares the sources and merges what is the same. You check only what it could not settle: a job that is
          not on LinkedIn, a pay figure or stake, or a doubt. Everything else stays below, and you can still change it.
        </p>
        <div className="btn-row">
          {editable && <button className="btn" onClick={() => setAdding(true)}>Add a fact</button>}
        </div>
      </div>
      {run.facts.length === 0 && <div className="empty">No facts yet.</div>}
      {waiting.length > 0 && (
        <section className="card fact-group to-check">
          <h3>To check ({waiting.length})</h3>
          <p className="muted small">
            <strong>Keep</strong>: it is right. <strong>Correct</strong>: change a detail, such as adding an end year.{" "}
            <strong>Reject</strong>: leave it out of the net worth.
          </p>
          <table className="table"><tbody>{waiting.map(row)}</tbody></table>
        </section>
      )}
      {run.facts.length > 0 && waiting.length === 0 && (
        <div className="notice">
          No facts left to check.{run.routes.length === 0 ? " Next: confirm the route in the Research picture tab." : ""}
        </div>
      )}
      {can(me, "researcher", "head_dr") && <DatabaseUpdate run={run} />}
      {settled.length > 0 && (
        <h3 className="settled-head">Decided{automatic > 0 && <span className="muted small"> {automatic} accepted automatically{merged > 0 && `, ${merged} merged into another entry`}</span>}</h3>
      )}
      {settled.map(([key, facts]) => (
        <section key={key} className="card fact-group">
          <h3>
            {factKeyDef(process, key)?.label ?? key}{" "}
            <span className="muted small">{factKeyDef(process, key)?.description}</span>
          </h3>
          <table className="table"><tbody>{facts.map(row)}</tbody></table>
        </section>
      ))}
      {adding && <AddFact run={run} process={process} onClose={() => setAdding(false)} onDone={() => { setAdding(false); onChanged(); }} />}
    </div>
  );
}

// ------------------------------------------------------------------ Evidence

function EvidenceTab({ run, process, onOpen }: { run: Run; process: ProcessDef; onOpen: (id: number) => void }) {
  return (
    <div className="card">
      <p className="muted">
        Everything the sources gave, exactly as collected. It is frozen: a new version reuses it unless you
        ask for a source to be collected again. The fingerprint (SHA-256) proves it has not changed.
      </p>
      <table className="table">
        <thead>
          <tr><th>Source</th><th>Title / link</th><th>Collected</th><th>By</th><th>Size</th><th>Fingerprint</th></tr>
        </thead>
        <tbody>
          {run.jobs.map((j) => {
            const ev = run.evidence.filter((e) => e.source === j.source);
            if (ev.length === 0)
              return (
                <tr key={j.source} className="muted">
                  <td>{sourceLabel(process, j.source)}</td>
                  <td colSpan={5}><span className={`pill job-${j.state}`}>{JOB_LABEL[j.state]}</span> {j.detail ?? j.last_error ?? ""}</td>
                </tr>
              );
            return ev.map((e, i) => (
              <tr key={e.id}>
                <td>{i === 0 ? sourceLabel(process, j.source) : ""}</td>
                <td>
                  <button className="link" onClick={() => onOpen(e.id)}>{e.title || e.url || `#${e.id}`}</button>
                  <div className="small"><PageLink url={e.url} full /></div>
                </td>
                <td className="small">{when(e.fetched_at)}</td>
                <td className="small">{e.collector}</td>
                <td className="small">{e.body_chars ? `${e.body_chars.toLocaleString()} chars` : e.content_type}</td>
                <td className="mono small">{e.sha256.slice(0, 12)}</td>
              </tr>
            ));
          })}
        </tbody>
      </table>
    </div>
  );
}

type Block = { heading: string; entries: { title: string; lines: string[] }[] };
type Readable = { blocks: Block[]; left_out: number };
type SavedPage = {
  id: number; source: string; url: string | null; title: string | null; fetched_at: string; body: string | null; payload: unknown;
  readable: Readable | null; can_clean_up: boolean;
};

const plain = (s: string) => s.replace(/\s+/g, " ").trim().toLowerCase();

/** The page without its clutter. Lines that belong to the quote are marked. */
function ReadableBlocks({ blocks, quote }: { blocks: Block[]; quote?: string | null }) {
  const q = quote ? plain(quote) : "";
  const text = (s: string) => {
    const t = plain(s);
    return q && t.length > 2 && (t.includes(q) || q.includes(t)) ? <mark>{s}</mark> : s;
  };
  return (
    <div className="readable">
      {blocks.map((b, i) => (
        <section key={i}>
          <h3>{b.heading}</h3>
          {b.entries.map((e, j) => (
            <div key={j} className="readable-entry">
              {e.title && <strong>{text(e.title)}</strong>}
              {e.lines.map((l, k) => <div key={k}>{text(l)}</div>)}
            </div>
          ))}
        </section>
      ))}
    </div>
  );
}

function EvidenceViewer({ id, process, quote, onClose }: { id: number; process: ProcessDef; quote?: string | null; onClose: () => void }) {
  const me = useMe();
  const { data, error, reload } = useLoad(() => api.get<SavedPage>(`/api/evidence/${id}`), [id]);
  const [original, setOriginal] = useState(false);
  useEffect(() => setOriginal(false), [id]);
  const clean = data?.readable?.blocks.length ? data.readable : null;
  useEffect(() => {
    if (data && quote) document.querySelector(".ev-body mark")?.scrollIntoView({ block: "center" });
  }, [data, quote, original]);
  const body = data?.body ?? "";
  const at = quote ? body.indexOf(quote) : -1;
  return (
    <Modal title={data?.title || data?.source || "Evidence"} onClose={onClose} wide>
      <ErrorNote error={error} />
      {data && (
        <>
          <div className="muted small">
            {sourceLabel(process, data.source)} · collected {when(data.fetched_at)}
          </div>
          <div className="btn-row ev-bar">
            <PageLink url={data.url} full />
            {clean && (
              <div className="seg" role="radiogroup" aria-label="Which text">
                <button role="radio" aria-checked={!original} className={original ? "" : "on"} onClick={() => setOriginal(false)}>Clean</button>
                <button role="radio" aria-checked={original} className={original ? "on" : ""} onClick={() => setOriginal(true)}>As saved</button>
              </div>
            )}
            {data.can_clean_up && can(me, "researcher", "head_dr") && (
              <ActionButton className="btn small" onClick={() => api.post(`/api/evidence/${id}/readable`).then(reload)}>Clean up this page</ActionButton>
            )}
          </div>
          {clean && !original && (
            <p className="muted small">Menus, adverts and other clutter are left out. Every line is copied from the page; "As saved" shows all of it.</p>
          )}
          {data.readable && !clean && <p className="muted small">There was nothing on this page worth picking out, so it is shown as it was saved.</p>}
          {quote && at < 0 && (!clean || original) && <div className="warn-note">The quote was not found word for word in this text.</div>}
          <div className="ev-body">
            {clean && !original ? (
              <ReadableBlocks blocks={clean.blocks} quote={quote} />
            ) : at >= 0 ? (
              <>
                {body.slice(0, at)}
                <mark>{quote}</mark>
                {body.slice(at + quote!.length)}
              </>
            ) : body ? (
              body
            ) : (
              <div className="ev-data">
                <DataView data={data.payload} />
                <details><summary className="muted small">Raw data</summary><pre>{JSON.stringify(data.payload, null, 2)}</pre></details>
              </div>
            )}
          </div>
        </>
      )}
    </Modal>
  );
}

// ------------------------------------------------------------------ Compare

type Diff = {
  facts_added: [string, unknown][];
  facts_removed: [string, unknown][];
  nodes_changed: { id: string; label: string; before: string | null; after: string | null }[];
  before: { headline_value: string | null; classification: string | null; confidence: string | null; ruleset: { version: string } | null };
  after: { headline_value: string | null; classification: string | null; confidence: string | null; ruleset: { version: string } | null };
};

function CompareTab({ run, process }: { run: Run; process: ProcessDef }) {
  const others = run.versions.filter((v) => v.id !== run.id);
  const [other, setOther] = useState<number | null>(others.length ? others[others.length - 1].id : null);
  const rulesets = useLoad(() => api.get<{ version: string; status: string }[]>(`/api/rulesets?process_id=${encodeURIComponent(run.process_id)}`), [run.process_id]);
  const [rv, setRv] = useState("");
  const diff = useLoad(() => (other ? api.get<Diff>(`/api/runs/${run.id}/diff/${other}`) : Promise.resolve(null)), [run.id, other]);
  const preview = useLoad(() => (rv ? api.get<EngineResult>(`/api/runs/${run.id}/preview/${rv}`) : Promise.resolve(null)), [run.id, rv]);
  const d = diff.data;
  return (
    <div className="grid-2">
      <section className="card">
        <h2>Compare with another version</h2>
        {others.length === 0 ? (
          <div className="empty">This is the only version.</div>
        ) : (
          <>
            <select value={other ?? ""} onChange={(e) => setOther(Number(e.target.value))} aria-label="Compare with">
              {others.map((v) => <option key={v.id} value={v.id}>v{v.version} · {v.status.replace(/_/g, " ")}</option>)}
            </select>
            <ErrorNote error={diff.error} />
            {d && (
              <>
                <div className="compare-head">
                  <div><div className="muted small">Other version</div><strong>{cr(d.before.headline_value)}</strong> <Band band={d.before.classification} process={process} /></div>
                  <div className="arrow" aria-hidden>→</div>
                  <div><div className="muted small">This version</div><strong>{cr(d.after.headline_value)}</strong> <Band band={d.after.classification} process={process} /></div>
                </div>
                {d.nodes_changed.length === 0 && d.facts_added.length === 0 && d.facts_removed.length === 0 && (
                  <div className="notice">Identical: same confirmed facts and the same result.</div>
                )}
                {(d.facts_added.length > 0 || d.facts_removed.length > 0) && <h3>Facts that changed</h3>}
                <ul className="diff-list">
                  {d.facts_removed.map(([k, v], i) => <li key={`r${i}`} className="removed">− {factKeyDef(process, k)?.label ?? k}: {factSummary(v)}</li>)}
                  {d.facts_added.map(([k, v], i) => <li key={`a${i}`} className="added">+ {factKeyDef(process, k)?.label ?? k}: {factSummary(v)}</li>)}
                </ul>
                {d.nodes_changed.length > 0 && <h3>Steps whose result moved</h3>}
                <table className="table compact">
                  <tbody>
                    {d.nodes_changed.map((n) => (
                      <tr key={n.id}><td>{n.label}</td><td className="num muted">{n.before ?? "—"}</td><td className="num">{n.after ?? "—"}</td></tr>
                    ))}
                  </tbody>
                </table>
              </>
            )}
          </>
        )}
      </section>
      <section className="card">
        <h2>What if the rules were different?</h2>
        <p className="muted small">
          Recalculate this version's confirmed facts under another version of the rules. Nothing is saved.
        </p>
        <select value={rv} onChange={(e) => setRv(e.target.value)} aria-label="Version of the rules">
          <option value="">Choose a version of the rules</option>
          {(rulesets.data ?? []).map((r) => <option key={r.version} value={r.version}>v{r.version} ({r.status})</option>)}
        </select>
        <ErrorNote error={preview.error} />
        {preview.data && (
          <div className="compare-head">
            <div><div className="muted small">Saved (v{run.result?.ruleset.version ?? "—"})</div><strong>{cr(run.result?.headline_value)}</strong> <Band band={run.result?.classification} process={process} /></div>
            <div className="arrow" aria-hidden>→</div>
            <div><div className="muted small">Under v{preview.data.ruleset.version}</div><strong>{cr(preview.data.headline_value)}</strong> <Band band={preview.data.classification} process={process} /></div>
          </div>
        )}
      </section>
    </div>
  );
}

// ------------------------------------------------------------------ Head of DR decision
