// The form a researcher corrects or adds a fact with. Its boxes come from the research process (fact_keys[].fields), so
// nobody has to read or edit JSON.
import { useState } from "react";
import type { FactField, FactKeyDef } from "../types";
import { ActionButton } from "./ui";

type Values = Record<string, unknown>;
const EMPTY = new Set<unknown>([undefined, null, ""]);
const CURRENCIES = ["INR", "USD", "GBP", "EUR", "SGD", "AED", "AUD", "CAD", "CHF", "HKD", "JPY"];

/** A fact's value as rows of label and text, for reading. */
export function factRows(def: FactKeyDef | undefined, value: unknown): [string, string][] {
  if (!def?.fields?.length) return typeof value === "object" && value ? Object.entries(value).filter(([k, v]) => k !== "ref" && !EMPTY.has(v)).map(([k, v]) => [k.replace(/_/g, " "), typeof v === "object" ? JSON.stringify(v) : String(v)]) : [["Value", String(value)]];
  return def.fields.flatMap((f): [string, string][] => {
    const v = f.name ? (value as Values)?.[f.name] : value;
    if (EMPTY.has(v) || (f.more && (v === false || Number(v) === 0 || f.kind === "choice"))) return [];
    if (f.kind === "money") {
      const m = v as { amount: string; currency?: string };
      return [[f.label, `${m.currency ?? "INR"} ${Number(m.amount).toLocaleString("en-IN")}`]];
    }
    if (f.kind === "percent") return [[f.label, `${percent(v)}%`]];
    if (f.kind === "yes_no") return [[f.label, v ? "Yes" : "No"]];
    if (f.kind === "choice") return [[f.label, f.options.find(([id]) => id === v)?.[1] ?? String(v)]];
    return [[f.label, Array.isArray(v) ? v.join(", ") : String(v)]];
  });
}

const percent = (v: unknown) => (EMPTY.has(v) ? "" : String(Number((Number(v) * 100).toPrecision(12))));

/** What is typed → the value the hub stores. Boxes left empty are left out. */
function build(fields: FactField[], boxes: Record<string, string>, start: unknown): unknown {
  const out: Values = typeof start === "object" && start ? { ...(start as Values) } : {};
  delete out.ref;
  for (const f of fields) {
    const raw = (boxes[f.name] ?? "").trim();
    if (f.required && !raw) throw new Error(`Fill in "${f.label}".`);
    const num = () => {
      const n = raw.replace(/,/g, "");
      if (!/^\d+(\.\d+)?$/.test(n)) throw new Error(`"${f.label}" must be a number.`);
      return n;
    };
    let v: unknown;
    if (!raw) v = undefined;
    else if (f.kind === "yes_no") v = raw === "yes";
    else if (f.kind === "year") {
      if (!/^(19|20)\d{2}$/.test(raw)) throw new Error(`"${f.label}" must be a year, such as 2015.`);
      v = Number(raw);
    } else if (f.kind === "whole") {
      if (!/^\d+$/.test(raw)) throw new Error(`"${f.label}" must be a whole number.`);
      v = Number(raw);
    } else if (f.kind === "number") v = num();
    else if (f.kind === "percent") v = String(Number((Number(num()) / 100).toPrecision(12)));
    else if (f.kind === "money") v = { amount: num(), currency: boxes[`${f.name}|currency`] || "INR" };
    else if (f.kind === "lines") v = raw.split("\n").map((x) => x.trim()).filter(Boolean);
    else v = raw;
    if (!f.name) return v ?? false;
    if (v === undefined) delete out[f.name];
    else out[f.name] = v;
  }
  const { start_year: a, end_year: b } = out as { start_year?: number; end_year?: number };
  if (a && b && b < a) throw new Error("The end year is before the start year.");
  return out;
}

function boxesFor(fields: FactField[], value: unknown): Record<string, string> {
  const out: Record<string, string> = {};
  for (const f of fields) {
    const v = f.name ? (value as Values | undefined)?.[f.name] : value;
    if (EMPTY.has(v)) continue;
    if (f.kind === "money") {
      const m = v as { amount: unknown; currency?: string };
      out[f.name] = String(m.amount);
      out[`${f.name}|currency`] = m.currency ?? "INR";
    } else if (f.kind === "yes_no") out[f.name] = v ? "yes" : "no";
    else if (f.kind === "percent") out[f.name] = percent(v);
    else out[f.name] = Array.isArray(v) ? v.join("\n") : String(v);
  }
  return out;
}

export default function FactForm({ def, value, askWhy, submit, onSubmit, onCancel }: {
  def: FactKeyDef | undefined;
  value?: unknown;
  askWhy?: boolean;
  submit: string;
  onSubmit: (value: unknown, why: string) => Promise<unknown>;
  onCancel: () => void;
}) {
  const fields = def?.fields ?? [];
  const [boxes, setBoxes] = useState(() => boxesFor(fields, value));
  const [json, setJson] = useState(() => JSON.stringify(value ?? def?.example ?? {}, null, 2));
  const [why, setWhy] = useState("");
  const set = (k: string, v: string) => setBoxes((b) => ({ ...b, [k]: v }));

  const box = (f: FactField) => (
    <label className={`field${f.kind === "long" || f.kind === "lines" ? " span" : ""}`} key={f.name}>
      <span>{f.label}{f.required && " *"}</span>
      {f.kind === "long" || f.kind === "lines" ? (
        <textarea rows={3} value={boxes[f.name] ?? ""} onChange={(e) => set(f.name, e.target.value)} />
      ) : f.kind === "choice" || f.kind === "yes_no" ? (
        <select value={boxes[f.name] ?? ""} onChange={(e) => set(f.name, e.target.value)}>
          <option value="">Not known</option>
          {(f.kind === "yes_no" ? [["yes", "Yes"], ["no", "No"]] : f.options).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
      ) : f.kind === "money" ? (
        <span className="money">
          <select aria-label={`${f.label}: currency`} value={boxes[`${f.name}|currency`] ?? "INR"} onChange={(e) => set(`${f.name}|currency`, e.target.value)}>
            {[...new Set([...CURRENCIES, boxes[`${f.name}|currency`] ?? "INR"])].map((c) => <option key={c}>{c}</option>)}
          </select>
          <input inputMode="decimal" value={boxes[f.name] ?? ""} onChange={(e) => set(f.name, e.target.value)} />
        </span>
      ) : f.kind === "date" ? (
        <input type="date" value={boxes[f.name] ?? ""} onChange={(e) => set(f.name, e.target.value)} />
      ) : (
        <input
          inputMode={["year", "whole"].includes(f.kind) ? "numeric" : ["number", "percent"].includes(f.kind) ? "decimal" : undefined}
          placeholder={f.kind === "year" ? "YYYY" : f.kind === "percent" ? "%" : undefined}
          value={boxes[f.name] ?? ""}
          onChange={(e) => set(f.name, e.target.value)}
        />
      )}
      {f.help && <small className="muted">{f.help}</small>}
    </label>
  );

  return (
    <div className="fact-form">
      {fields.length > 0 ? (
        <>
          <div className="fact-form-grid">{fields.filter((f) => !f.more).map(box)}</div>
          {fields.some((f) => f.more) && (
            <details>
              <summary className="small">More details</summary>
              <div className="fact-form-grid">{fields.filter((f) => f.more).map(box)}</div>
            </details>
          )}
        </>
      ) : (
        <label className="field"><span>Value</span><textarea rows={8} className="mono" value={json} onChange={(e) => setJson(e.target.value)} /></label>
      )}
      {askWhy && (
        <label className="field">
          <span>How do you know? *</span>
          <input value={why} placeholder="For example: LinkedIn shows they left in 2015" onChange={(e) => setWhy(e.target.value)} />
          <small className="muted">The database team sees this, and Claude learns from it.</small>
        </label>
      )}
      <div className="btn-row">
        <ActionButton
          className="btn primary"
          onClick={async () => {
            const v = fields.length ? build(fields, boxes, value) : JSON.parse(json);
            if (askWhy && !why.trim()) throw new Error('Fill in "How do you know?".');
            await onSubmit(v, why.trim());
          }}
        >
          {submit}
        </ActionButton>
        <button className="btn" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}

const REASONS = [
  ["duplicate", "Same as another entry", "Nothing is wrong with it; it is only listed twice"],
  ["wrong", "Wrong or out of date", "If it came from Salesforce, the database team is asked to fix it"],
  ["other_person", "About a different person", "If it came from Salesforce, the database team is asked to fix it"],
  ["not_needed", "Not needed for this research", ""],
] as const;

export function RejectForm({ onReject, onCancel }: { onReject: (kind: string, reason: string) => Promise<unknown>; onCancel: () => void }) {
  const [kind, setKind] = useState<string>("");
  const [note, setNote] = useState("");
  return (
    <div className="fact-form">
      <fieldset className="field">
        <legend>Why leave it out?</legend>
        {REASONS.map(([id, label, help]) => (
          <label key={id} className="reason">
            <input type="radio" name="reject-reason" checked={kind === id} onChange={() => setKind(id)} />
            <span>{label}{help && <small className="muted"> {help}</small>}</span>
          </label>
        ))}
      </fieldset>
      <label className="field"><span>Anything to add? (optional)</span><input value={note} onChange={(e) => setNote(e.target.value)} /></label>
      <div className="btn-row">
        <ActionButton className="btn primary" disabled={!kind} onClick={() => onReject(kind, note.trim() || REASONS.find(([id]) => id === kind)![1])}>Leave it out</ActionButton>
        <button className="btn" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}
