// Structured evidence (a Salesforce record, exchange rates) as headings, lists and tables instead of raw JSON.
import type { ReactNode } from "react";

// The database does not keep the order of keys, so the ones people look for first are named here.
const FIRST = ["matched_by", "to_check", "name", "date", "title", "subject", "company", "school", "event", "award", "cause", "person",
  "education", "employment", "giving", "lifetime_giving_inr", "gift_count", "latest_gift", "first_gift", "by_cause", "latest_gifts",
  "pledges", "opportunities", "conversations", "notes", "meetings", "iitb_awards", "possible_introducers"];
const LAST = ["text", "how_counted", "checked_and_empty", "read_on"];
const rank = (k: string) => (FIRST.includes(k) ? FIRST.indexOf(k) : LAST.includes(k) ? 1000 + LAST.indexOf(k) : 500);
const byRank = (a: string, b: string) => rank(a) - rank(b);

type Obj = Record<string, unknown>;
const isObj = (v: unknown): v is Obj => typeof v === "object" && v !== null && !Array.isArray(v);
const flat = (v: unknown) => !isObj(v) && !(Array.isArray(v) && v.some((x) => typeof x === "object" && x !== null));

function label(k: string): string {
  if (k === "inr") return "Amount (INR)";
  const s = k.replace(/_/g, " ").replace(/\binr\b/g, "(INR)").replace(/\bre id\b/g, "RE ID").replace(/\biitb\b/g, "IITB").replace(/\bspoc\b/g, "(SPOC)");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function show(k: string, v: unknown): ReactNode {
  if (v === null || v === undefined || v === "") return "—";
  if (Array.isArray(v)) return v.map(String).join("; ");
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "number") return /year|count|gifts$/.test(k) ? String(v) : v.toLocaleString("en-IN");
  const s = String(v);
  return /^https?:\/\/\S+$/.test(s) ? <a href={s} target="_blank" rel="noreferrer">{s}</a> : s;
}

export default function DataView({ data }: { data: unknown }) {
  if (Array.isArray(data)) {
    if (!data.every(isObj)) return <>{show("", data)}</>;
    const cols = [...new Set((data as Obj[]).flatMap((r) => Object.keys(r)))].sort(byRank);
    return (
      <div className="table-wrap">
        <table className="table compact">
          <thead><tr>{cols.map((c) => <th key={c}>{label(c)}</th>)}</tr></thead>
          <tbody>
            {(data as Obj[]).map((r, i) => (
              <tr key={i}>{cols.map((c) => <td key={c} className={typeof r[c] === "number" || /^\d{4}-\d\d-\d\d$/.test(String(r[c])) ? "nowrap" : undefined}>{flat(r[c]) ? show(c, r[c]) : <DataView data={r[c]} />}</td>)}</tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  if (!isObj(data)) return <>{show("", data)}</>;
  const keys = Object.keys(data).sort(byRank);
  const plain = keys.filter((k) => flat(data[k]));
  return (
    <>
      {plain.length > 0 && (
        <dl className="kv">{plain.map((k) => [<dt key={k}>{label(k)}</dt>, <dd key={`${k}-v`}>{show(k, data[k])}</dd>])}</dl>
      )}
      {keys.filter((k) => !flat(data[k])).map((k) => (
        <section key={k}>
          <h3>{label(k)}</h3>
          <DataView data={data[k]} />
        </section>
      ))}
    </>
  );
}
