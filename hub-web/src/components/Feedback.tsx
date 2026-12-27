// Feedback from leadership (CEO, VPs, vertical heads) on one alum's result. Anyone signed in can record it, whether
// leadership themselves or a researcher relaying what was said in the weekly review. It is kept against the person
// and the research version it was given on, so it is never lost; Claude reads it when the process is next changed.
import { useState } from "react";
import { api } from "../api";
import { can, useMe } from "../App";
import { when } from "../format";
import { ActionButton, ErrorNote, Modal, useLoad } from "./ui";

export type FeedbackItem = {
  id: number;
  person_id: number;
  run_id: number | null;
  given_by: string;
  given_by_role: "ceo" | "vp" | "vertical_head" | "other";
  kind: "agree" | "too_high" | "too_low" | "missing_info" | "comment";
  body: string;
  status: "open" | "addressed";
  entered_by: string;
  created_at: string;
  addressed_by: string | null;
  addressed_at: string | null;
  addressed_note: string | null;
};

export const ROLE_LABEL: Record<FeedbackItem["given_by_role"], string> = {
  ceo: "CEO",
  vp: "VP",
  vertical_head: "Vertical head",
  other: "Other",
};

export const KIND_LABEL: Record<FeedbackItem["kind"], string> = {
  comment: "Comment",
  agree: "Agrees with the result",
  too_high: "Result looks too high",
  too_low: "Result looks too low",
  missing_info: "Something is missing",
};

export function FeedbackPanel({
  personId,
  runId,
  versions,
  onChanged,
}: {
  personId: number;
  runId?: number;
  versions?: { id: number; version: number }[];
  onChanged?: () => void;
}) {
  const me = useMe();
  const { data, error, reload } = useLoad(() => api.get<FeedbackItem[]>(`/api/people/${personId}/feedback`), [personId]);
  const leadership = !!me && me.roles.includes("viewer") && !can(me, "researcher", "head_dr");
  const [role, setRole] = useState<FeedbackItem["given_by_role"]>("ceo");
  const [givenBy, setGivenBy] = useState(leadership ? me!.name || me!.email : "");
  const [kind, setKind] = useState<FeedbackItem["kind"]>("comment");
  const [body, setBody] = useState("");
  const [closing, setClosing] = useState<number | null>(null);
  const [note, setNote] = useState("");
  const canWrite = can(me, "researcher", "head_dr", "viewer");
  const canClose = can(me, "researcher", "head_dr");
  const vLabel = (id: number | null) => {
    const v = versions?.find((x) => x.id === id);
    return v ? `on v${v.version}` : "";
  };

  const changed = async () => {
    await reload();
    onChanged?.();
  };

  return (
    <div className="feedback">
      {canWrite && (
        <form className="feedback-form" onSubmit={(e) => e.preventDefault()}>
          <div className="feedback-form-row">
            <label className="field">
              <span>From</span>
              <select value={role} onChange={(e) => setRole(e.target.value as FeedbackItem["given_by_role"])}>
                {Object.entries(ROLE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </label>
            <label className="field grow">
              <span>Name</span>
              <input value={givenBy} placeholder="Who said it" onChange={(e) => setGivenBy(e.target.value)} />
            </label>
            <label className="field">
              <span>About the result</span>
              <select value={kind} onChange={(e) => setKind(e.target.value as FeedbackItem["kind"])}>
                {Object.entries(KIND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </label>
          </div>
          <label className="field">
            <span>Feedback</span>
            <textarea
              rows={3}
              value={body}
              placeholder="What they said, in their words: what looks wrong, what to check, what data to add."
              onChange={(e) => setBody(e.target.value)}
            />
          </label>
          <ActionButton
            className="btn primary"
            disabled={!body.trim() || !givenBy.trim()}
            onClick={async () => {
              await api.post(`/api/people/${personId}/feedback`, { given_by: givenBy, given_by_role: role, kind, body, run_id: runId ?? null });
              setBody("");
              setKind("comment");
              await changed();
            }}
          >
            Save feedback
          </ActionButton>
        </form>
      )}

      <ErrorNote error={error} />
      <h3>{data?.length ? `Feedback so far (${data.length})` : "No feedback yet"}</h3>
      <ul className="feedback-list">
        {(data ?? []).map((f) => (
          <li key={f.id} className={`feedback-item ${f.status}`}>
            <div className="feedback-meta">
              <strong>{f.given_by}</strong>
              <span className="tag">{ROLE_LABEL[f.given_by_role]}</span>
              {f.status === "open" && <span className="caution small">To act on</span>}
              {f.kind !== "comment" && <span className={`tag kind-${f.kind}`}>{KIND_LABEL[f.kind]}</span>}
              <span className="muted small">
                {when(f.created_at)} {vLabel(f.run_id)}
                {f.entered_by && f.entered_by.split("@")[0] !== f.given_by ? ` · recorded by ${f.entered_by.split("@")[0]}` : ""}
              </span>
            </div>
            <p className="pre">{f.body}</p>
            {f.status === "addressed" ? (
              <p className="small muted">
                Acted on by {f.addressed_by?.split("@")[0]}, {when(f.addressed_at)}{f.addressed_note ? `: ${f.addressed_note}` : ""}
              </p>
            ) : canClose && closing !== f.id ? (
              <button className="link small" onClick={() => { setClosing(f.id); setNote(""); }}>Mark as acted on</button>
            ) : null}
            {closing === f.id && (
              <div className="feedback-close">
                <input value={note} placeholder="What was done (optional)" onChange={(e) => setNote(e.target.value)} aria-label="What was done" />
                <ActionButton
                  className="btn small"
                  onClick={async () => {
                    await api.post(`/api/feedback/${f.id}/addressed`, { note: note || null });
                    setClosing(null);
                    await changed();
                  }}
                >
                  Save
                </ActionButton>
                <button className="btn small quiet" onClick={() => setClosing(null)}>Cancel</button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function FeedbackDialog({ personId, name, runId, onClose, onChanged }: { personId: number; name: string; runId?: number; onClose: () => void; onChanged?: () => void }) {
  return (
    <Modal title={`Leadership feedback: ${name}`} onClose={onClose} wide>
      <FeedbackPanel personId={personId} runId={runId} onChanged={onChanged} />
    </Modal>
  );
}
