// The jobs the salary calculation had to leave out: why each is blank, and what to do about it. Claude looks for one job's
// pay when a researcher asks; what it finds is only a suggestion until they keep it.
import { useId, useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { can, useMe } from "../App";
import { cr, factSummary } from "../format";
import { looking, type Blank, type EngineResult, type Fact, type Lookup, type ProcessDef, type Run } from "../types";
import AddFact from "./AddFact";
import LookupTrail from "./LookupTrail";
import { FactChecks, FactPanel, type FactMode } from "./NodePanel";
import { ActionButton, PageLink, useLoad } from "./ui";

const CURRENCY: Record<string, string> = { India: "INR", "United States": "USD", "United Kingdom": "GBP", Singapore: "SGD", Canada: "CAD", Australia: "AUD", "United Arab Emirates": "AED", Switzerland: "CHF", Germany: "EUR", France: "EUR", Netherlands: "EUR", Ireland: "EUR" };

type Props = { run: Run; result: EngineResult; process: ProcessDef; onChanged: () => void; onEvidence: (id: number, quote?: string | null) => void };

export default function PayNeeded({ run, result, process, onChanged, onEvidence }: Props) {
  const me = useMe();
  const [adding, setAdding] = useState<Blank | null>(null);
  const jobs = [...(run.blanks ?? [])].sort((a, b) => Number(!!b.suggested_fact_id) - Number(!!a.suggested_fact_id)); // what waits for a decision first
  if (jobs.length === 0) return null;
  const editable = can(me, "researcher", "head_dr") && ["awaiting_confirmation", "calculated", "returned"].includes(run.status);
  const count = (f: (b: Blank) => boolean) => jobs.filter(f).length;
  const suggested = count((b) => !!b.suggested_fact_id);
  const accepted = count((b) => b.needs === "recalculate");
  const busy = count(looking);
  const next = [
    busy ? `Claude is looking for ${busy === 1 ? "one" : busy}.` : "",
    suggested ? `${suggested} ${suggested === 1 ? "has a suggested figure" : "have suggested figures"} to check.` : "",
    accepted ? "Press Recalculate to count the pay you added." : "",
  ].filter(Boolean).join(" ")
    || (result.incomplete ? "Ask Claude to find it, or add it yourself, then press Recalculate. If no figure can be found, the SOP says to ask the Batch Leader (§7.3)."
      : "You can leave them blank, but adding even an old job can change the net worth a lot.");
  const list = (
    <ul className="pay-jobs">
      {jobs.map((b) => (
        <Row key={b.fact_id} b={b} run={run} process={process} editable={editable} onChanged={onChanged} onEvidence={onEvidence} onAdd={() => setAdding(b)} />
      ))}
    </ul>
  );
  return (
    <section className="card pay-needed" aria-label="Jobs without pay">
      {result.incomplete ? (
        <><h3>Salary figure missing</h3><p>There is no net worth yet, because no job has a pay figure. {next}</p>{list}</>
      ) : (
        <details>
          <summary><strong>{jobs.length === 1 ? "1 job has" : `${jobs.length} jobs have`} no pay figure</strong> and {jobs.length === 1 ? "is" : "are"} left out of the net worth. {next}</summary>
          {list}
        </details>
      )}
      {adding && (
        <AddFact
          run={run} process={process}
          title={adding.needs === "rate" ? `Add an exchange rate: ${adding.currency}` : `Add pay: ${adding.title}, ${adding.employer}`}
          preset={adding.needs === "rate" ? { key: "fx", currency: adding.currency }
            : { key: "pay", value: { employer: adding.employer, job_start_year: adding.start_year, annual_pay: { amount: "", currency: CURRENCY[adding.country] ?? "USD" } } }}
          onClose={() => setAdding(null)} onDone={() => { setAdding(null); onChanged(); }}
        />
      )}
    </section>
  );
}

function Row({ b, run, process, editable, onChanged, onEvidence, onAdd }: {
  b: Blank; run: Run; process: ProcessDef; editable: boolean; onChanged: () => void; onEvidence: Props["onEvidence"]; onAdd: () => void;
}) {
  const me = useMe();
  const l = b.lookup;
  const mine = l?.asked_by === me?.email;
  const fact = b.suggested_fact_id ? run.facts.find((f) => f.id === b.suggested_fact_id) : undefined;
  const [guiding, setGuiding] = useState(false);
  const asked = (run.lookups ?? []).filter((x) => x.fact_id === b.fact_id);
  const words = l?.instruction ?? "";
  const send = (instruction: string) => api.post(`/api/runs/${run.id}/facts/${b.fact_id}/lookup`, { instruction: instruction || null }).then(() => { setGuiding(false); onChanged(); });
  const ask = (label: string) => <ActionButton className="btn small" onClick={() => send(l?.state === "failed" ? words : "")}>{label}</ActionButton>;
  const guide = <button className={`btn small${l?.state === "none" ? "" : " quiet"}`} aria-expanded={guiding} onClick={() => setGuiding(!guiding)}>Give instructions</button>;
  const add = <button className="btn small quiet" onClick={onAdd}>Add pay</button>;
  let say: ReactNode = b.why;
  let act: ReactNode = <>{ask("Ask Claude to find it")}{guide}{add}</>;
  if (fact) act = null;
  else if (looking(b)) {
    say = <><span className="looking" aria-hidden />{l!.state === "reading" ? "Claude found a page and is reading it." : "Claude is looking. You can carry on or leave this page."}</>;
    act = null;
  } else if (b.needs === "rate") act = <button className="btn small" onClick={onAdd}>Add a rate</button>;
  else if (b.needs === "recalculate") act = null;
  else if (l?.state === "none") {
    say = <>Claude looked and found no figure to use. {l.detail} Tell it where else to look, or what to use instead.</>;
    act = <>{guide}{add}</>;
  } else if (l?.state === "failed") {
    say = <><span className="pay-stop">Claude could not look.</span> {!mine && `${l.asked_by} asked. `}{l.error} {mine && l.error?.includes("My logins") && <Link to="/logins">Open My logins</Link>}</>;
    act = <>{ask("Try again")}{guide}{add}</>;
  }
  return (
    <li className={fact ? "has-figure" : undefined}>
      <div>
        <strong>{b.employer}</strong> <span className="pay-job">{b.title}, {b.start_year}–{b.end_year ?? "now"}</span>
        <div className="pay-why" aria-live="polite">{say}</div>
      </div>
      {editable && act && <div className="pay-act">{act}</div>}
      {editable && act && guiding && <Guide words={words} onSend={send} onCancel={() => setGuiding(false)} />}
      {editable && !fact && <div className="pay-trail"><LookupTrail asked={asked} run={run} onEvidence={onEvidence} live={looking(b)} /></div>}
      {fact && <Suggestion b={b} asked={editable ? asked : []} fact={fact} run={run} process={process} editable={editable} onChanged={onChanged} onEvidence={onEvidence} />}
    </li>
  );
}

/** The researcher's own words to Claude: a place to look, another angle, or what may stand in for the job's pay. */
function Guide({ words, onSend, onCancel }: { words: string; onSend: (words: string) => Promise<unknown>; onCancel: () => void }) {
  const id = useId();
  const [text, setText] = useState(words);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    onSend(text.trim()).catch((x) => { setErr(x instanceof Error ? x.message : String(x)); setBusy(false); });
  };
  return (
    <form className="pay-guide" onSubmit={submit}>
      <label htmlFor={id}>What should Claude look for, and where?</label>
      <textarea id={id} rows={3} maxLength={1000} autoFocus value={text} onChange={(e) => setText(e.target.value)} aria-describedby={`${id}-help`} />
      <p id={`${id}-help`} className="pay-why">
        For example: “Use the median pay in the technology sector in the United States around 1998”, or a web address to read first.
        If you ask for similar work, the figure is marked as a stand-in. Leave the person's name out.
      </p>
      {err && <div className="error">{err}</div>}
      <div className="btn-row">
        <button className="btn small primary" disabled={busy || !text.trim()}>Ask Claude</button>
        <button type="button" className="btn small" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

type Effect = { before: Figure; after: Figure; why: string | null; other_changes: boolean };
type Figure = { value: string | null; classification: string | null };

function Suggestion({ b, asked, fact, run, process, editable, onChanged, onEvidence }: {
  b: Blank; asked: Lookup[]; fact: Fact; run: Run; process: ProcessDef; editable: boolean; onChanged: () => void; onEvidence: Props["onEvidence"];
}) {
  const [mode, setMode] = useState<FactMode>("read");
  const page = run.evidence.find((e) => e.id === fact.evidence_id);
  const words = asked.find((x) => x.result_fact_id === fact.id)?.instruction;
  const pay = fact.value as { comp_basis?: string; proxy?: boolean };
  if (mode !== "read")
    return <div className="pay-figure"><FactPanel run={run} process={process} fact={fact} start={mode} onClose={() => setMode("read")} onChanged={onChanged} onEvidence={onEvidence} /></div>;
  return (
    <div className="pay-figure">
      {words && <p className="pay-why">Claude was asked to: {words}</p>}
      <p className="pay-amount">{fact.summary || factSummary(fact.value)}</p>
      <FactChecks fact={fact} />
      {b.end_year && pay.comp_basis === "current_published" && <p className="pay-why">This is what {pay.proxy ? "such work" : "the job"} pays today, not what it paid in {b.start_year}–{b.end_year}.</p>}
      {fact.quote_verified === false && <p className="pay-why">The words Claude quoted were not found on the page. Read the page before you keep this.</p>}
      {fact.note && <p className="pay-why">Claude's note: {fact.note}</p>}
      <p className="pay-links">
        {page && <button className="link" onClick={() => onEvidence(page.id, fact.quote)}>See the saved page</button>}
        <PageLink url={page?.url} />
      </p>
      <LookupTrail asked={asked} run={run} onEvidence={onEvidence} />
      {editable && <IfKept fact={fact} run={run} process={process} />}
      {editable && (
        <div className="btn-row">
          <ActionButton className="btn small primary" onClick={() => api.patch(`/api/facts/${fact.id}`, { status: "confirmed" }).then(onChanged)}>Keep</ActionButton>
          <button className="btn small" onClick={() => setMode("correct")}>Correct</button>
          <button className="btn small danger-quiet" onClick={() => setMode("reject")}>Reject</button>
        </div>
      )}
    </div>
  );
}

/** What keeping the figure does to the net worth, before anyone decides. */
function IfKept({ fact, run, process }: { fact: Fact; run: Run; process: ProcessDef }) {
  const { data: e } = useLoad(() => api.get<Effect>(`/api/facts/${fact.id}/effect`), [fact.id, run.result?.result_hash, run.facts.filter((f) => f.status !== "proposed").length]);
  if (!e || e.after.value === null) return null;
  const band = (f: Figure) => (f.classification ? process.result_classes.find((c) => c.id === f.classification)?.label ?? f.classification : "no band");
  return (
    <p className="if-kept">
      <strong>If you keep this:</strong>{" "}
      {e.before.value === null ? <>there will be a net worth of <b>{cr(e.after.value)}</b>, {band(e.after)}.</>
        : <><b>{cr(e.before.value)}</b> becomes <b>{cr(e.after.value)}</b>, {band(e.before) === band(e.after) ? `still ${band(e.after)}` : <b>{band(e.before)} becomes {band(e.after)}</b>}.</>}
      {e.why && ` ${e.why}`}
      {e.other_changes && " This also counts other changes made since the last calculation."}
      {" "}Nothing changes until you press Recalculate.
    </p>
  );
}
