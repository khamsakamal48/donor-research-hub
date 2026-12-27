// How a net worth is worked out: the bands and the rules in plain words, straight from the rules in force. Codes and exact
// values are one click away, for whoever checks or changes them.
import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { can, useMe } from "../App";
import { MethodSheet } from "../components/MethodNote";
import { ActionButton, Band, ErrorNote, Modal, PageHead, Tag, TAG_LABEL, useLoad } from "../components/ui";
import { day, when } from "../format";
import { useProcess } from "../process";
import type { MethodNoteDef, Rule } from "../types";

type Ruleset = {
  version: string;
  hash: string;
  status: "draft" | "approved" | "retired";
  notes: string | null;
  approved_by: string | null;
  approved_at: string | null;
  created_at: string;
  rules: Record<string, Rule>;
  method_notes: MethodNoteDef[];
  runs: number;
};

type ReviewItem = {
  id: number;
  kind: string;
  rule_id: string | null;
  title: string;
  body: string;
  evidence: { run_id?: number; node_id?: string; thread_id?: number }[];
  proposed_change: { rule_id: string; from: unknown; to: unknown; rationale: string } | null;
  status: "open" | "proposed" | "accepted" | "rejected";
  decided_by: string | null;
  decision_note: string | null;
  created_by: string;
  created_at: string;
};

const SECTION: Record<string, string> = {
  band: "Bands",
  salaried: "Salaried career savings",
  partner: "Consulting and banking partners",
  founder: "Founders",
  investor: "Investors and fund partners",
  listed_exec: "Listed-company executives",
  crosscheck: "Cross-checks",
  capacity: "Gift capacity",
  liquidity: "Liquidity",
  confidence: "Confidence",
};

export default function Methodology() {
  const me = useMe();
  const proc = useProcess();
  const [exact, setExact] = useState(false);
  const [opened, setOpened] = useState<Record<string, boolean>>({}); // groups the reader opened or closed
  const sets = useLoad(() => api.get<Ruleset[]>("/api/rulesets"), []);
  const review = useLoad(() => api.get<ReviewItem[]>("/api/review"), []);
  const [version, setVersion] = useState<string | null>(null);
  const [filter, setFilter] = useState<"all" | "SOP" | "PROPOSED" | "SOP-GAP">("all");
  const [publishing, setPublishing] = useState<ReviewItem | null | "blank">(null);

  const list = sets.data ?? [];
  const current = list.find((r) => r.version === version) ?? list.find((r) => r.status === "approved") ?? list[list.length - 1];
  const grouped = useMemo(() => {
    const g = new Map<string, Rule[]>();
    for (const r of Object.values(current?.rules ?? {})) {
      if (filter !== "all" && r.tag !== filter) continue;
      const s = r.id.split(".")[0];
      g.set(s, [...(g.get(s) ?? []), r]);
    }
    return [...g.entries()];
  }, [current, filter]);
  const counts = useMemo(() => {
    const c = { SOP: 0, PROPOSED: 0, "SOP-GAP": 0 } as Record<string, number>;
    Object.values(current?.rules ?? {}).forEach((r) => (c[r.tag] = (c[r.tag] ?? 0) + 1));
    return c;
  }, [current]);
  const openItems = (review.data ?? []).filter((i) => i.status === "open" || i.status === "proposed");
  const flaggedRules = [...new Set(openItems.filter((i) => i.status === "open" && i.rule_id).map((i) => i.rule_id!))]
    .filter((id) => current?.rules[id]); // a comment on a whole method names no single rule to change

  const isClass = (r: Rule) => proc.result_classes.find((c) => c.id === r.id.split(".").pop());
  const approved = current?.status === "approved";

  // A shared link names the summary to open.
  const loaded = !!current;
  useEffect(() => {
    const id = window.location.hash.slice(1);
    if (loaded && id) document.getElementById(id)?.scrollIntoView({ block: "start" });
  }, [loaded]);

  return (
    <div className="page">
      <PageHead title="How a net worth is worked out">
        Every figure comes from the rules below. They are applied by code, never by Claude, and change only when the Head of
        Donor Relations approves a new version. Past results keep the version they used.
      </PageHead>
      <ErrorNote error={sets.error} />

      {(current?.method_notes ?? []).map((n) => (
        <details key={n.id} id={n.id} className="sec method-card" open={window.location.hash === `#${n.id}` || undefined}>
          <summary><strong>{n.title}</strong> <span className={n.approved ? "muted small" : "caution small"}>{n.status}</span> <span className="muted small">one page</span></summary>
          <MethodSheet note={n} onSent={review.reload} />
        </details>
      ))}

      <section className="sec">
          <div className="row">
            <h2>
              The rules, version {current?.version}{" "}
              {current && <span className={approved ? "muted" : "caution"}>{approved ? "approved" : current.status === "draft" ? "draft, not approved yet" : current.status}</span>}
            </h2>
            <div className="btn-row">
              <div className="seg" role="radiogroup" aria-label="Which rules">
                {(["all", "SOP", "PROPOSED", "SOP-GAP"] as const).map((f) => (
                  <button key={f} role="radio" aria-checked={filter === f} className={filter === f ? "on" : ""} onClick={() => setFilter(f)}>
                    {f === "all" ? "All" : TAG_LABEL[f]} {f !== "all" && <span className="muted">{counts[f] ?? 0}</span>}
                  </button>
                ))}
              </div>
              <button className="btn small" aria-pressed={exact} onClick={() => setExact(!exact)}>{exact ? "Hide exact values" : "Exact values"}</button>
            </div>
          </div>
          {current && (
            <p className="muted small">
              The SOP is the team's written method. Our proposals fill its gaps until they are approved. Used in {current.runs} {current.runs === 1 ? "calculation" : "calculations"}
              {current.approved_by ? ` · approved by ${current.approved_by} on ${day(current.approved_at)}` : ""}
              {exact ? ` · fingerprint ${current.hash}` : ""}
              {current.notes ? ` · ${current.notes}` : ""}
            </p>
          )}
          {grouped.map(([sec, rules]) => {
            const open = opened[sec] ?? (sec === "band" || filter !== "all" || exact);
            return (
            <details key={sec} className="rule-group" open={open}>
              <summary onClick={(e) => { e.preventDefault(); setOpened({ ...opened, [sec]: !open }); }}>
                <strong>{SECTION[sec] ?? sec}</strong>{" "}
                <span className="muted small">
                  {rules.length} {rules.length === 1 ? "rule" : "rules"}
                  {rules.some((r) => r.tag === "PROPOSED") && `, ${rules.filter((r) => r.tag === "PROPOSED").length} our proposal`}
                  {rules.some((r) => r.tag === "SOP-GAP") && `, ${rules.filter((r) => r.tag === "SOP-GAP").length} unclear in the SOP`}
                </span>
              </summary>
              <ul className="rule-list">
                {rules.map((r) => (
                  <li key={r.id} id={r.id}>
                    <div>
                      {isClass(r) && <Band band={isClass(r)!.id} />} {r.text}
                      {exact && <div className="small muted"><code>{r.id}</code> = <code>{JSON.stringify(r.value)}</code></div>}
                    </div>
                    <div className="small"><Tag tag={r.tag} /> <span className="muted">{r.ref}</span></div>
                  </li>
                ))}
              </ul>
            </details>
            );
          })}
      </section>

      <div className="grid-2">
          <section className="sec">
            <h2>Versions of the rules</h2>
            <ul className="ev-list">
              {list.map((r) => (
                <li key={r.version}>
                  <button className={r.version === current?.version ? "link strong" : "link"} onClick={() => setVersion(r.version)}>v{r.version}</button>{" "}
                  <span className={r.status === "draft" ? "caution small" : "muted small"}>{r.status}</span>
                  <div className="muted small">{day(r.created_at)} · used in {r.runs} {r.runs === 1 ? "calculation" : "calculations"}{r.notes ? ` · ${r.notes}` : ""}</div>
                  {r.status === "draft" && can(me, "head_dr") && (
                    <ActionButton
                      className="btn small"
                      confirm={`Approve rules v${r.version}? New calculations will use it; past results keep their version.`}
                      onClick={() => api.post(`/api/rulesets/${r.version}/approve`).then(sets.reload)}
                    >
                      Approve v{r.version}
                    </ActionButton>
                  )}
                </li>
              ))}
            </ul>
            {can(me, "head_dr") && <button className="btn" onClick={() => setPublishing("blank")}>Draft a new version</button>}
          </section>

          <section className="sec">
            <h2>Questions waiting for a decision{openItems.length ? ` (${openItems.length})` : ""}</h2>
            <p className="muted small">
              Rules a researcher marked as wrong, and points the SOP leaves open. Claude can turn the notes on a rule into a
              proposed change; only the Head of Donor Relations can make it a new version.
            </p>
            <ErrorNote error={review.error} />
            {flaggedRules.length > 0 && can(me, "researcher", "head_dr") && (
              <div className="btn-row">
                {flaggedRules.map((rid) => (
                  <ActionButton key={rid} className="btn small" title={current?.rules[rid]?.text} onClick={() => api.post(`/api/review/propose/${rid}`).then(review.reload)}>
                    Ask Claude for a proposal on {rid}
                  </ActionButton>
                ))}
              </div>
            )}
            {openItems.length === 0 && <div className="empty">Nothing waiting.</div>}
            {openItems.map((i) => (
              <ReviewCard key={i.id} item={i} onChanged={review.reload} onPublish={() => setPublishing(i)} />
            ))}
            {(review.data ?? []).some((i) => i.status === "accepted" || i.status === "rejected") && (
              <details>
                <summary className="small">Decided items</summary>
                {(review.data ?? []).filter((i) => i.status === "accepted" || i.status === "rejected").map((i) => (
                  <div key={i.id} className="review-item done">
                    <strong>{i.title}</strong> <span className="muted small">{i.status} by {i.decided_by}</span>
                    {i.decision_note && <div className="small">{i.decision_note}</div>}
                  </div>
                ))}
              </details>
            )}
          </section>
      </div>

      {publishing && current && (
        <PublishDialog
          base={current}
          item={publishing === "blank" ? null : publishing}
          existing={list.map((r) => r.version)}
          onClose={() => setPublishing(null)}
          onDone={() => {
            setPublishing(null);
            sets.reload();
            review.reload();
          }}
        />
      )}
    </div>
  );
}

function ReviewCard({ item, onChanged, onPublish }: { item: ReviewItem; onChanged: () => void; onPublish: () => void }) {
  const me = useMe();
  const [note, setNote] = useState("");
  return (
    <details className="review-item">
      <summary><strong>{item.title}</strong></summary>
      {item.rule_id && <div className="small"><code>{item.rule_id}</code></div>}
      <p className="small pre">{item.body}</p>
      {item.proposed_change && (
        <div className="proposal small">
          Proposed: <code>{JSON.stringify(item.proposed_change.from)}</code> → <code>{JSON.stringify(item.proposed_change.to)}</code>
          <div>{item.proposed_change.rationale}</div>
        </div>
      )}
      {item.evidence.length > 0 && (
        <div className="small muted">
          From {item.evidence.map((e, i) => e.run_id ? <a key={i} href={`/research/${e.run_id}`}>research {e.run_id}{e.node_id ? ` (${e.node_id})` : ""} </a> : null)}
        </div>
      )}
      <div className="muted small">Raised by {item.created_by} · {when(item.created_at)}</div>
      {can(me, "head_dr") && (
        <div className="reply">
          <input placeholder="Decision note" value={note} onChange={(e) => setNote(e.target.value)} />
          {item.proposed_change && <button className="btn small primary" onClick={onPublish}>Accept into a new version</button>}
          <ActionButton className="btn small" onClick={() => api.post(`/api/review/${item.id}/decide`, { accept: true, note: note || null }).then(onChanged)}>
            Mark accepted
          </ActionButton>
          <ActionButton className="btn small quiet" onClick={() => api.post(`/api/review/${item.id}/decide`, { accept: false, note: note || null }).then(onChanged)}>
            Reject
          </ActionButton>
        </div>
      )}
    </details>
  );
}

function bump(v: string, existing: string[]) {
  const [maj, min] = v.split(".").map(Number);
  let n = `${maj}.${(min || 0) + 1}`;
  let i = 1;
  while (existing.includes(n)) n = `${maj}.${(min || 0) + 1 + i++}`;
  return n;
}

function PublishDialog({ base, item, existing, onClose, onDone }: { base: Ruleset; item: ReviewItem | null; existing: string[]; onClose: () => void; onDone: () => void }) {
  const [version, setVersion] = useState(bump(base.version, existing));
  const [notes, setNotes] = useState(item ? item.title : "");
  const [changes, setChanges] = useState<{ rule: string; value: string }[]>(
    item?.proposed_change ? [{ rule: item.proposed_change.rule_id, value: JSON.stringify(item.proposed_change.to) }] : [{ rule: "", value: "" }],
  );
  return (
    <Modal title={`Draft rules v${version}`} onClose={onClose} wide>
      <p className="muted small">
        Based on v{base.version}. The new version starts as a draft: preview it on real research under Compare
        versions, then approve it here.
      </p>
      <label className="field inline"><span>Version</span><input value={version} onChange={(e) => setVersion(e.target.value)} /></label>
      <label className="field"><span>What changes and why</span><input value={notes} onChange={(e) => setNotes(e.target.value)} /></label>
      {changes.map((c, i) => (
        <div key={i} className="row change-row">
          <select value={c.rule} onChange={(e) => setChanges(changes.map((x, j) => (j === i ? { rule: e.target.value, value: JSON.stringify(base.rules[e.target.value]?.value) } : x)))}>
            <option value="">Choose a rule</option>
            {Object.keys(base.rules).map((r) => <option key={r}>{r}</option>)}
          </select>
          <input className="mono" value={c.value} placeholder="New value (JSON)" onChange={(e) => setChanges(changes.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)))} />
          {c.rule && <span className="muted small">now {JSON.stringify(base.rules[c.rule]?.value)}</span>}
        </div>
      ))}
      <button className="btn small" onClick={() => setChanges([...changes, { rule: "", value: "" }])}>Add another change</button>
      <div className="modal-actions">
        <button className="btn" onClick={onClose}>Cancel</button>
        <ActionButton
          className="btn primary"
          disabled={!notes.trim() || !changes.some((c) => c.rule)}
          onClick={async () => {
            const ch: Record<string, unknown> = {};
            for (const c of changes.filter((x) => x.rule)) {
              try {
                ch[c.rule] = JSON.parse(c.value);
              } catch {
                throw new Error(`The value for ${c.rule} is not valid JSON.`);
              }
            }
            await api.post("/api/rulesets", { base_version: base.version, new_version: version, changes: ch, notes, review_items: item ? [item.id] : [] });
            onDone();
          }}
        >
          Create draft
        </ActionButton>
      </div>
    </Modal>
  );
}
