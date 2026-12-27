// The one-page summary of a calculation method. The process writes it from the rules in force, so its figures are always
// the ones the calculation uses. Shown beside a result and on the Methodology page.
import { useState } from "react";
import { api } from "../api";
import { can, useMe } from "../App";
import type { MethodNoteDef } from "../types";
import RichText from "./RichText";
import { ActionButton, ErrorNote, Modal, useLoad } from "./ui";

export function MethodSheet({ note, processId, onSent }: { note: MethodNoteDef; processId?: string; onSent?: () => void }) {
  const me = useMe();
  const [body, setBody] = useState("");
  const [sent, setSent] = useState(false);
  const [copied, setCopied] = useState(false);
  const link = `${window.location.origin}/methodology#${note.id}`;
  return (
    <div className="method">
      <p><span className={note.approved ? "muted" : "caution"}>{note.status}</span></p>
      <p>{note.summary}</p>
      {note.sections.map((s) => (
        <section key={s.title} className={s.tag ? "method-proposed" : ""}>
          <h3>{s.title}</h3>
          {s.tag && <p><span className="caution">{s.tag}</span></p>}
          <RichText text={s.text} />
          {s.table && (
            <div className="table-wrap">
              <table className="table">
                <thead><tr>{s.table.head.map((h, i) => <th key={i}>{h}</th>)}</tr></thead>
                <tbody>{s.table.rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>)}</tbody>
              </table>
            </div>
          )}
          {s.after && <RichText text={s.after} />}
        </section>
      ))}
      {can(me, "researcher", "head_dr") && (
        <section>
          <h3>Comment on this method</h3>
          <p className="muted small">Your comment goes to the questions on the Methodology page, where the Head of Donor Relations decides. No email is sent.</p>
          <textarea rows={2} aria-label="Comment on this method" value={body} onChange={(e) => { setBody(e.target.value); setSent(false); }} />
          <div className="btn-row">
            <ActionButton className="btn primary" disabled={!body.trim()} onClick={async () => {
              await api.post("/api/review", { rule_id: `${note.id}.method`, title: `Comment: ${note.title}`, body: body.trim(), process_id: processId });
              setBody("");
              setSent(true);
              onSent?.();
            }}>Add to the questions</ActionButton>
            <button className="btn" onClick={() => navigator.clipboard?.writeText(link).then(() => setCopied(true), () => setCopied(false))}>
              {copied ? "Link copied" : "Copy a link to this page"}
            </button>
            {sent && <span className="small" role="status">Added.</span>}
          </div>
        </section>
      )}
    </div>
  );
}

/** The summary for the rules a result was calculated with. */
export function MethodDialog({ id, processId, version, onClose }: { id: string; processId: string; version: string; onClose: () => void }) {
  const sets = useLoad(() => api.get<{ version: string; method_notes: MethodNoteDef[] }[]>(`/api/rulesets?process_id=${encodeURIComponent(processId)}`), [processId]);
  const note = sets.data?.find((r) => r.version === version)?.method_notes.find((n) => n.id === id);
  return (
    <Modal title={note?.title ?? "The method"} onClose={onClose} wide>
      <ErrorNote error={sets.error} />
      {note ? <MethodSheet note={note} processId={processId} /> : sets.data ? <p>There is no summary for rules v{version}.</p> : !sets.error && <p>Loading…</p>}
    </Modal>
  );
}
