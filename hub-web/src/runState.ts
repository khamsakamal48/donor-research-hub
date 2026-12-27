// The one reading of research that has no net worth yet: how far it is, what is being read now, and why it stopped.
// The headline, the picture and the footer all come from here, so they cannot disagree.
import { shortSource, sourceNames } from "./netWorth";
import type { Job, ProcessDef, Run, Step } from "./types";

export type Phase = "reading" | "retry" | "starting" | "evidence" | "paused" | "person";
export type SourceRow = {
  source: string; label: string; job: Job; note: string;
  kind: "found" | "none" | "reading" | "waiting" | "stuck";
  /** Something is being read from it at this moment. Only then does anything move. */
  moving: boolean;
};
export type RunState = {
  phase: Phase; title: string; headline: string; next: string;
  rows: SourceRow[]; done: number; pages: number; facts: number;
  /** Switched off, or not applicable to this person: said once, and not counted. */
  aside: { source: string; why: string }[];
  doing: { sources: string[]; label: string; step: Step }[];
};

export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
export function listed(names: string[], most = 2): string {
  const shown = names.length > most + 1 ? names.slice(0, most) : names;
  const rest = names.length - shown.length;
  if (rest) return `${shown.join(", ")} and ${rest} more`;
  return shown.length < 2 ? shown[0] ?? "" : `${shown.slice(0, -1).join(", ")} and ${shown[shown.length - 1]}`;
}
const clock = (at: string) => new Date(at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false });
const DONE = ["done", "empty", "manual"];
const again = (j: Job) => j.state === "queued" && !!j.not_before && !!j.last_error;

/** Why research stopped, in one line. The box below it says what to do. */
function pausedBecause(run: Run): string {
  const names = run.blocked_on.map((id, i) => ({ id, label: shortSource((run.blocked_labels[i] ?? id).replace(/ \(.*\)$/, "")) }));
  const has = (id: string) => run.blocked_on.includes(id);
  const pick = (start: string) => listed(names.filter((n) => n.id.startsWith(start)).map((n) => n.label));
  const limit = /usage limit/i;
  if (has("runner")) return "nobody has taken this research yet";
  if (has("connector")) return "the campus database connection is offline";
  if (has("agent")) return "the research service is offline";
  if (limit.test(run.blocked_reason ?? "") || (has("claude") && run.jobs.some((j) => limit.test(j.last_error ?? "")))) return "Claude's usage limit is reached";
  const logins = names.filter((n) => !/^(source|check):/.test(n.id) && n.id !== "reading").map((n) => n.label);
  if (logins.length) return `${listed(logins)} ${logins.length === 1 ? "is" : "are"} signed out`;
  if (pick("check:")) return `${pick("check:")} wants proof that a person is there`;
  if (pick("source:")) return `${pick("source:")} could not be opened`;
  return "Claude could not read the saved pages";
}

export function runState(run: Run, p: ProcessDef): RunState {
  const { short, sourceOf } = sourceNames(run, p);
  const about = (id: string) => p.sources.find((s) => s.id === id);
  const off = run.jobs.filter((j) => ["switched_off", "not_applicable"].includes(j.state));
  const jobs = run.jobs.filter((j) => !off.includes(j));
  const paused = run.status === "blocked";
  const kept = run.facts.filter((f) => f.status !== "rejected");
  const saved = run.evidence.filter((e) => e.lookup_id == null && e.content_type !== "application/x-search");
  const rows = jobs.map((job): SourceRow => {
    const s = job.source, label = about(s)?.label ?? s;
    const row = (kind: SourceRow["kind"], note: string, moving = false): SourceRow => ({ source: s, label, job, kind, note, moving });
    const facts = kept.filter((f) => sourceOf(f) === s).length, pages = saved.filter((e) => e.source === s).length;
    if (job.state === "needs_login") return row("stuck", /usage limit/i.test(job.last_error ?? "") ? "Claude's limit is reached" : "Signed out");
    if (job.state === "needs_human") return row("stuck", "Wants a human check");
    if (job.state === "failed") return row("stuck", "Did not open");
    if (job.state === "running") return row("reading", "Reading now", !paused);
    if (again(job)) return row("waiting", `Did not open. Tried again at ${clock(job.not_before!)}`);
    if (!DONE.includes(job.state)) return paused && run.blocked_on.includes(about(s)?.browser_account ?? "-") ? row("stuck", "Signed out") : row("waiting", "Waiting");
    if (job.state === "empty") return row("none", "Nothing found");
    const from = job.reused_from_run ? " from before" : job.state === "manual" ? " pasted in" : "";
    if (facts) return row("found", `${plural(facts, "fact")}${from}`);
    const being = run.status === "extracting" && pages > 0;
    return row("found", being ? "Claude is reading it" : pages ? `${plural(pages, "page")} ${from.trim() || "saved"}` : "Read", being);
  });
  const done = rows.filter((r) => DONE.includes(r.job.state)).length;
  const now = rows.filter((r) => r.job.state === "running"), later = rows.filter((r) => again(r.job));
  const pending = run.facts.filter((f) => f.status === "proposed").length;
  const count = `${done} of ${rows.length} sources done.`;
  const retry = later.map((r) => `${short(r.source)} did not open. It is tried again at ${clock(r.job.not_before!)}.`).join(" ");
  const phase: Phase = paused ? "paused" : run.status === "extracting" ? "evidence" : run.status !== "collecting" ? "person" : now.length ? "reading" : later.length ? "retry" : "starting";
  const unread = rows.filter((r) => r.moving).length;
  const headline = {
    paused: `Paused: ${pausedBecause(run)}`,
    evidence: `All sources done. Claude is ${unread ? `reading ${plural(saved.filter((e) => rows.some((r) => r.moving && r.source === e.source)).length, "saved page")}` : "comparing what it found"}.`,
    person: `All sources read. ${pending ? `${plural(pending, "fact")} to check, then ${run.routes.length ? "calculate" : "confirm the route"}.` : run.routes.length ? "The net worth can be calculated." : "Confirm the route, then calculate."}`,
    reading: `Reading ${listed(now.map((r) => short(r.source)))}. ${count}${retry ? ` ${retry}` : ""}`,
    retry: `${retry} ${count}`,
    starting: done ? `Moving on to the next sources. ${count}` : "Starting. The first sources open in a moment.",
  }[phase];
  // A source that stopped while the others carry on: said now, not only once research pauses for it.
  const stuck = paused ? [] : rows.filter((r) => r.kind === "stuck");
  const trouble = !stuck.length ? "" : ` ${listed(stuck.map((r) => short(r.source)))} needs attention. The other sources carry on, then research pauses for it.`
    .replace("needs", stuck.length > 1 ? "need" : "needs").replace(/for it\.$/, stuck.length > 1 ? "for them." : "for it.");
  const next = {
    paused: "Everything read so far is saved. Research carries on from here.",
    evidence: "No net worth yet. Claude is picking the facts out of the saved pages.",
    person: "No net worth yet. A researcher settles the doubtful facts, then it is calculated.",
    reading: "No net worth yet. It is worked out after every source is read and the doubtful facts are checked.",
    retry: "No net worth yet. Research waits for the source that did not open.",
    starting: "No net worth yet. It is worked out after every source is read and the doubtful facts are checked.",
  }[phase];
  const title = { paused: "research paused", person: "waiting for a researcher", evidence: "research under way", reading: "research under way", retry: "research under way", starting: "research under way" }[phase];

  // Sources that share one Claude session carry the same steps: the session is said once, with all their names.
  const doing: RunState["doing"] = [];
  for (const r of now) {
    const step = r.job.steps?.at(-1);
    if (!step) continue;
    const same = doing.find((d) => d.step.at === step.at && d.step.text === step.text && d.step.url === step.url);
    if (same) same.sources.push(r.source);
    else doing.push({ sources: [r.source], label: "", step });
  }
  doing.forEach((d) => { d.label = listed(d.sources.map(short)); });
  doing.sort((a, b) => (b.step.at ?? "").localeCompare(a.step.at ?? ""));
  return {
    phase, title, headline, next: next + trouble, rows, done, pages: saved.length, facts: kept.length, doing,
    aside: off.map((j) => ({ source: j.source, why: j.state })),
  };
}

export function ago(at: string | null | undefined): string {
  if (!at) return "";
  const s = Math.max(0, Math.round((Date.now() - new Date(at).getTime()) / 1000));
  return s < 10 ? "just now" : s < 90 ? `${Math.round(s / 10) * 10} seconds ago` : `${Math.round(s / 60)} minutes ago`;
}
