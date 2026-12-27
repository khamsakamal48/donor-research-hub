export type Me = { email: string; name: string; roles: string[] };

export type RunStatus =
  | "collecting"
  | "blocked"
  | "extracting"
  | "awaiting_confirmation"
  | "calculated"
  | "awaiting_approval"
  | "approved"
  | "returned";

export type JobState =
  | "waiting"
  | "switched_off"
  | "queued"
  | "running"
  | "done"
  | "empty"
  | "needs_login"
  | "needs_human"
  | "failed"
  | "manual"
  | "not_applicable";

export type Rule = { id: string; value: unknown; tag: "SOP" | "PROPOSED" | "SOP-GAP"; ref: string; text: string };

export type CalcNode = {
  id: string;
  kind: "input" | "calc" | "result" | "check" | "flag" | string;
  label: string;
  group: string;
  stage: string;
  value: string | number | null;
  unit: string;
  display: string;
  formula: string;
  working: string;
  inputs: string[];
  rules: Rule[];
  evidence: string[];
  liquidity: string | null;
  notes: string[];
};

/** The calculation result. The generic keys come from the research-process contract; the rest are the
 *  HNI process's own and are read only where a summary field or the process says so. */
export type EngineResult = {
  classification: string | null;
  headline_value: string | null;
  explains?: Record<string, string>;
  process?: { id: string; version: string };
  [k: string]: unknown;
  engine_version: string;
  ruleset: { version: string; hash: string; status: string };
  facts_hash: string;
  routes: string[];
  net_worth_cr: string | null;
  primary_estimate_cr: string | null;
  basis: string;
  band: string;
  band_dual: string | null;
  ask_band: string;
  heuristic_bands: unknown[];
  liquidity: string | null;
  confidence: string;
  confidence_reasons: string[];
  capacity_cr: string | null;
  clears_major_donor_bar: boolean | null;
  flags: { severity: string; text: string; node: string | null; about?: string }[];
  incomplete?: string | null;
  headline_note?: string | null;
  jobs_without_pay?: { fact_id: number; employer: string; title: string; start_year: number; end_year: number | null; country: string }[];
  missing_inputs: string[];
  unchecked_sources: string[];
  proposed_rules_used: string[];
  sop_gap_rules_used: string[];
  result_hash: string;
  nodes: CalcNode[];
};

/** One step of the calculation in plain words. `nodes` are the boxes it is about: calculation step ids and "fact:<id>". */
export type StoryStep = {
  id: string;
  title: string;
  text: string;
  lines: { label: string; how: string; value: string; node: string }[];
  notes: string[];
  nodes: string[];
  method?: string;
};

export type MethodNoteDef = {
  id: string;
  title: string;
  status: string;
  approved: boolean;
  summary: string;
  sections: { id?: string; title: string; tag?: string; text: string; table?: { head: string[]; rows: string[][] }; after?: string }[];
};

export type Job = {
  id: number;
  source: string;
  required: boolean;
  state: JobState;
  attempts: number;
  last_error: string | null;
  detail: string | null;
  reused_from_run: number | null;
  started_at: string | null;
  finished_at: string | null;
  not_before: string | null; // a failed source waits until then before it is tried again
  steps: Step[]; // what Claude did, as it happened; empty for people who do not check research
};

/** One thing Claude did: a web search, or a page it opened. */
export type Step = { kind: "search" | "page"; text: string; url: string | null; problem: string | null; saved: boolean; at?: string | null };

export type Evidence = {
  id: number;
  source: string;
  url: string | null;
  title: string | null;
  fetched_at: string;
  content_type: string;
  collector: string;
  sha256: string;
  body_chars: number | null;
  lookup_id: number | null; // saved when a researcher asked Claude for one detail
  has_file: boolean;
};

export type Fact = {
  id: number;
  key: string;
  value: unknown;
  evidence_id: number | null;
  quote: string | null;
  quote_verified: boolean | null;
  validation_error: string | null;
  note: string | null;
  extracted_by: string;
  prompt_version: string | null;
  status: "proposed" | "confirmed" | "corrected" | "rejected";
  original_value: unknown;
  decided_by: string | null;
  reason: string | null;
  same_as: number[] | null; // merged automatically: the facts that cover this one
  merge_note: string | null;
  summary?: string | null;
  updated_at: string;
  checks?: string[]; // what the researcher should look at: duplicates, contradictions, doubts
};

export type Thread = {
  id: number;
  node_id: string;
  kind: "ask" | "challenge" | "rule_wrong";
  status: string;
  created_by: string;
  messages: { author: string; body: string; at: string }[] | null;
};

export type Person = {
  id: number;
  full_name: string;
  grad_year: number | null;
  department: string | null;
  current_title: string | null;
  current_company: string | null;
  country: string | null;
  re_lookup_id: string | null;
  linkedin_url: string | null;
  [k: string]: unknown;
};

/** One detail Claude was asked to find: the pay of a job. */
export type Lookup = {
  id: number;
  state: "queued" | "running" | "reading" | "found" | "none" | "failed";
  detail: string | null;
  error: string | null;
  asked_by: string;
  fact_id: number;
  result_fact_id: number | null;
  created_at: string;
  instruction: string | null;          // the researcher's own words to Claude
  told: string | null;                 // everything Claude was told
  steps: Step[];
};

/** A job the calculation had to leave out: why, what would settle it, and what became of the last lookup. */
export type Blank = {
  fact_id: number;
  employer: string;
  title: string;
  start_year: number;
  end_year: number | null;
  country: string;
  why: string;
  needs: "pay" | "rate" | "recalculate";
  currency?: string;
  suggested_fact_id: number | null;
  lookup: Lookup | null;
};

export const looking = (b: Blank) => !!b.lookup && ["queued", "running", "reading"].includes(b.lookup.state);

export type Run = {
  blanks?: Blank[];
  lookups?: Lookup[];
  runner: string | null;
  stage: number;
  blocked_on: string[];
  blocked_labels: string[];
  blocked_reason: string | null;
  id: number;
  person_id: number;
  version: number;
  status: RunStatus;
  ruleset_version: string | null;
  routes: string[];
  route_suggestion: {
    suggestion: { routes: string[]; reasons: string; ambiguities: string } | null;
    extraction_errors: unknown[];
  } | null;
  started_by: string;
  started_at: string;
  calculated_at: string | null;
  result: EngineResult | null;
  process_id: string;
  process_version: string;
  headline_value: string | null;
  classification: string | null;
  confidence: string | null;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  person: Person;
  jobs: Job[];
  evidence: Evidence[];
  facts: Fact[];
  threads: Thread[];
  story: StoryStep[];
  feedback?: { n: number; open: number };
  versions: { id: number; version: number; status: RunStatus; classification: string | null; headline_value: string | null; result_hash: string | null; process_id: string; process_version: string; ruleset_version: string | null }[];
};

export type Login = { service: string; label: string; state: "ok" | "needs_login" | "limited" | "unknown"; detail: string | null; last_check: string | null };
export type Workspace = { slot: number | null; online: boolean; logins: Login[] };
export type SourceSwitch = { source: string; reason: string; off_by: string; off_at: string };

// ------------------------------------------------------------------ the research process (from /api/process)

export type StageKind = "person" | "sources" | "facts" | "source_summary" | "calc" | "result";

export type ProcessSource = {
  id: string;
  label: string;
  collector: "onprem" | "browser" | "web" | "agent";
  stage?: number;
  what: string;
  lane: string;
  always_required: boolean;
  required_for: string[];
  browser_account: string | null;
  paste_fields: string[];
};

export type FactField = {
  name: string;
  label: string;
  kind: "text" | "long" | "year" | "whole" | "number" | "percent" | "money" | "date" | "yes_no" | "choice" | "lines";
  help: string;
  required: boolean;
  options: [string, string][];
  more: boolean;
};

export type FactKeyDef = {
  key: string;
  kind: "list" | "one" | "dict";
  label: string;
  description: string;
  example: unknown;
  example_key: string;
  used_in_calculation: boolean;
  needs_review?: boolean;
  fields?: FactField[];
  schema: unknown;
};

export type ProcessDef = {
  id: string;
  version: string;
  label: string;
  description: string;
  installed: boolean;
  ruleset_version?: string | null;
  stages: { id: string; label: string; kind: StageKind; description: string; routes: string[] }[];
  sources: ProcessSource[];
  fact_keys: FactKeyDef[];
  routes: { id: string; label: string; description: string }[];
  result_classes: { id: string; label: string; description: string; tone: string }[];
  summary_fields: { key: string; label: string; format: "crore" | "text" | "class" | "number" | "bool"; primary: boolean; note: string }[];
  rule_tags: { approved: string[]; proposed: string[]; open_question: string[] };
};

/** /api/funnel: where every alum is, and what each source still has to be researched. */
export type Funnel = {
  sources: { id: string; label: string; kind: string; as_of: string | null; people: number; researched: number; under_way: number }[];
  counts: { in_pipeline: number; not_started: number; under_way: number; calculated: number; ready: number; with_feedback: number; feedback_open: number };
  by_class: { classification: string; ready: boolean; n: number }[];
};

export const STATUS_LABEL: Record<string, string> = {
  not_started: "Not started",
  collecting: "Reading sources",
  blocked: "Paused: needs attention",
  extracting: "Claude is reading what it found",
  awaiting_confirmation: "Researcher to check",
  calculated: "Result ready",
  awaiting_approval: "Result ready",
  approved: "Result ready",
  returned: "Sent back to be researched again",
};

/** What is missing when a calculation gives no figure, in words that cannot be read as a bill to pay. */
export const MISSING_LABEL: Record<string, string> = { "Pay needed": "Salary figure missing", "More data needed": "More facts needed" };

/** What someone has to do, for each state in which research waits for a person. */
export const WAITS_FOR: Record<string, string> = {
  blocked: "A site could not be opened. Open it to see which one, and carry on from there.",
  awaiting_confirmation: "Facts to check, then the way to estimate the net worth to confirm.",
  returned: "Read why it was sent back, then start again.",
};

export const JOB_LABEL: Record<JobState, string> = {
  waiting: "Not started",
  switched_off: "Switched off",
  queued: "Queued",
  running: "Running",
  done: "Found data",
  empty: "Checked, not found",
  needs_login: "Needs login",
  needs_human: "Stopped by a human check",
  failed: "Could not access",
  manual: "Pasted manually",
  not_applicable: "Not applicable",
};
