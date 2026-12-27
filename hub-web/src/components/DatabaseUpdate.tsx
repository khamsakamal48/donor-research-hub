// What the database team should change in Salesforce after this research. The researcher reads the list and sends it; n8n
// emails the team, which opens a ticket.
import { useState } from "react";
import { api } from "../api";
import { day } from "../format";
import type { Run } from "../types";
import { ActionButton, ErrorNote, Modal, useLoad } from "./ui";

type Item = {
  key: string;
  kind: "change" | "add" | "remove";
  subject: string;
  changes: { field: string; now: string; change_to: string }[];
  source: string;
  reason: string;
  sent: { at: string; by: string } | null;
};
type Preview = {
  items: Item[];
  wait: string | null;
  to: string;
  history: { id: number; status: "sending" | "sent" | "failed"; error: string | null; sent_by: string; created_at: string; n: number }[];
};
const KIND = { change: "Change", add: "Add", remove: "Remove or correct" };
const entries = (n: number) => `${n} ${n === 1 ? "update" : "updates"}`;

export default function DatabaseUpdate({ run }: { run: Run }) {
  const stamp = run.facts.map((f) => `${f.id}${f.status}${f.updated_at}`).join();
  const { data, error, reload } = useLoad(() => api.get<Preview>(`/api/runs/${run.id}/database-update`), [run.id, run.status, stamp]);
  const [open, setOpen] = useState(false);
  if (error) return <ErrorNote error={error} />;
  if (!data || (data.items.length === 0 && data.history.length === 0)) return null;
  const fresh = data.items.filter((i) => !i.sent);
  const last = data.history[0];
  return (
    <>
      <div className={fresh.length ? "notice warn" : "notice"}>
        <span>
          {fresh.length > 0
            ? <><strong>Salesforce needs {entries(fresh.length)}.</strong> {data.wait ? `${data.wait}.` : "Send them to the database team, or the next research will find the old details again."}</>
            : <>All Salesforce updates from this research have been sent to the database team{last ? ` (${day(last.created_at)}, ${last.sent_by})` : ""}.</>}
          {last?.status === "failed" && <span className="error inline"> Last try: {last.error}</span>}
        </span>
        <button className={fresh.length && !data.wait ? "btn primary" : "btn"} onClick={() => setOpen(true)}>
          {fresh.length && !data.wait ? "Review and send" : "See the list"}
        </button>
      </div>
      {open && <Review runId={run.id} data={data} onClose={() => setOpen(false)} onDone={reload} />}
    </>
  );
}

function Review({ runId, data, onClose, onDone }: { runId: number; data: Preview; onClose: () => void; onDone: () => Promise<unknown> | void }) {
  const [on, setOn] = useState(() => new Set(data.items.filter((i) => !i.sent).map((i) => i.key)));
  const [note, setNote] = useState("");
  const [done, setDone] = useState<number | null>(null);
  const flip = (k: string) => setOn((s) => { const n = new Set(s); if (!n.delete(k)) n.add(k); return n; });
  if (done !== null)
    return (
      <Modal title="Sent" onClose={onClose}>
        <p>{entries(done)} sent to {data.to}. The database team will see a ticket for it.</p>
        <div className="modal-actions"><button className="btn primary" onClick={onClose}>Close</button></div>
      </Modal>
    );
  return (
    <Modal title="Salesforce updates for the database team" onClose={onClose} wide>
      <p className="muted">
        This sends one email to {data.to}, which opens a ticket. The team makes the changes; nothing is changed in Salesforce
        from here. Untick anything they should not get.
      </p>
      <div className="table-scroll">
        <table className="table">
          <thead><tr><th /><th>Entry</th><th>In Salesforce now</th><th>Should be</th><th>From</th></tr></thead>
          <tbody>
            {data.items.map((i) => (
              <tr key={i.key}>
                <td><input type="checkbox" aria-label={`Send: ${i.subject}`} disabled={!!data.wait} checked={on.has(i.key)} onChange={() => flip(i.key)} /></td>
                <td>
                  <strong>{i.subject}</strong>
                  <div className="muted small">{KIND[i.kind]}{i.sent && ` · already sent ${day(i.sent.at)}`}</div>
                </td>
                <td className="small">{i.changes.map((c) => <div key={c.field}>{c.field}: {c.now || <em>empty</em>}</div>)}</td>
                <td className="small">{i.changes.map((c) => <div key={c.field}>{c.field}: <strong>{c.change_to}</strong></div>)}</td>
                <td className="small">{i.source}{i.reason && <div className="muted">{i.reason}</div>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {data.wait ? <p className="notice warn">{data.wait}.</p> : (
        <label className="field"><span>Note to the database team (optional)</span><textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></label>
      )}
      <div className="modal-actions">
        <button className="btn" onClick={onClose}>Close</button>
        {!data.wait && (
          <ActionButton className="btn primary" disabled={on.size === 0} onClick={async () => {
            try {
              const r = await api.post<{ sent: number }>(`/api/runs/${runId}/database-update`, { keys: [...on], note: note.trim() || null });
              setDone(r.sent);
            } finally {
              await onDone();
            }
          }}>
            Send {entries(on.size)}
          </ActionButton>
        )}
      </div>
    </Modal>
  );
}
