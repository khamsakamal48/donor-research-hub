// What Claude did when a researcher asked it to find something: the words it was given, each search and page, and the outcome.
import { useState } from "react";
import { pageUrl, siteName, when } from "../format";
import type { Lookup, Run, Step } from "../types";

const ENDED: Record<Lookup["state"], string> = { queued: "Waiting to start", running: "Looking now", reading: "Reading the page it saved", found: "Found a figure", none: "Found no figure to use", failed: "Could not look" };
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** `asked`: every time Claude was asked for this one thing, oldest first. */
export default function LookupTrail({ asked, run, onEvidence, live }: { asked: Lookup[]; run: Run; onEvidence: (id: number) => void; live?: boolean }) {
  if (asked.length === 0) return null;
  const last = asked[asked.length - 1];
  const searches = last.steps.filter((s) => s.kind === "search").length;
  const pages = last.steps.length - searches;
  if (live) return <Steps l={last} />;
  return (
    <details className="trail">
      <summary>How Claude looked{last.steps.length > 0 && <>: {[searches && plural(searches, "search", "searches"), pages && plural(pages, "page", "pages")].filter(Boolean).join(", ")}</>}{asked.length > 1 && <>, asked {asked.length} times</>}</summary>
      {[...asked].reverse().map((l) => <Once key={l.id} l={l} run={run} onEvidence={onEvidence} />)}
    </details>
  );
}

function Once({ l, run, onEvidence }: { l: Lookup; run: Run; onEvidence: (id: number) => void }) {
  const [told, setTold] = useState(false);
  const results = run.evidence.find((e) => e.lookup_id === l.id && e.content_type === "application/x-search");
  return (
    <section className="trail-once">
      <p><strong>{ENDED[l.state]}</strong> <span className="muted">{l.asked_by} asked, {when(l.created_at)}</span></p>
      {(l.detail || l.error) && <p>{l.detail || l.error}</p>}
      {l.instruction && <p className="trail-words"><span className="muted">Instructions:</span> {l.instruction}</p>}
      <Steps l={l} />
      <p className="trail-links">
        {results && <button className="link" onClick={() => onEvidence(results.id)}>See what the searches returned</button>}
        {l.told && <button className="link" aria-expanded={told} onClick={() => setTold(!told)}>{told ? "Hide what Claude was told" : "See what Claude was told"}</button>}
      </p>
      {told && <pre className="trail-told" tabIndex={0}>{l.told}</pre>}
    </section>
  );
}

function Steps({ l }: { l: Lookup }) {
  if (l.steps.length === 0) return ["queued", "running", "reading"].includes(l.state) ? null : <p className="muted">No search was made.</p>;
  return <StepList steps={l.steps} />;
}

export function StepList({ steps }: { steps: Step[] }) {
  return <ol className="trail-steps">{steps.map((s, i) => <li key={i}><StepLine step={s} /></li>)}</ol>;
}

export function StepLine({ step: s }: { step: Step }) {
  if (s.kind === "search") return <>Searched the web for “{s.text}”</>;
  const to = pageUrl(s.url);
  return (
    <>
      {s.problem ? "Tried " : "Read "}
      {to ? <a href={to} target="_blank" rel="noreferrer" title={to}>{siteName(to)} ↗</a> : "a page"}
      {s.text && <span className="muted"> {s.text}</span>}
      {s.problem && <span className="pay-stop"> {s.problem}.</span>}
      {s.saved && <strong> Saved this page.</strong>}
    </>
  );
}
