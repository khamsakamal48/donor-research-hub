// Research requests: a fundraiser's list of alumni to research.
//   /requests          every list and where it stands
//   /requests/new      upload a file, say which column is which
//   /requests/:id      before submitting: what will happen to each person, in plain words, with choices;
//                      after: how many were already researched / under way / queued / ready — each number opens
//                      the people behind it with their result, so work can start from what is already known.
import { Fragment, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { useMe } from "../App";
import { ActionButton, Band, ErrorNote, FilePicker, PageHead, State, StatusPill, useLoad } from "../components/ui";
import { cr, num, when } from "../format";

type Person = {
  id: number; full_name: string; grad_year: number | null; department: string | null; current_company: string | null;
  city: string | null; salesforce_account_id: string | null; alma_id: string | null; re_lookup_id: string | null;
  account_owner: string | null; classification: string | null;
};

type Row = {
  id: number; row_no: number; input: Record<string, string | number>; match_how: string | null; grp: string;
  note: string | null; person_id: number | null; rerun: boolean; skip: boolean; outcome: string | null;
  outcome_note: string | null; person_name: string | null; person_grad_year: number | null;
  person_company: string | null; person_owner: string | null; latest_run_id: number | null; run_status: string | null; incomplete: string | null;
  classification: string | null; headline_value: string | null; confidence: string | null; run_at: string | null;
  bucket: string; candidate_people: Person[];
};

type Req = {
  request: { id: number; label: string; file_name: string; status: string; created_by: string; created_at: string; submitted_at: string | null; source_id: string | null };
  rows: Row[];
  summary: Record<string, number>;
  can_edit: boolean;
};

type ListItem = { id: number; label: string; file_name: string; status: string; created_by: string; created_at: string; submitted_at: string | null; rows: number; summary: Record<string, number> };

const FIELDS: [string, string][] = [
  ["full_name", "Name"],
  ["salesforce_account_id", "Salesforce account ID"],
  ["alma_id", "Alma ID"],
  ["re_lookup_id", "RE ID"],
  ["linkedin_url", "LinkedIn URL"],
  ["grad_year", "Batch / graduation year"],
  ["department", "Department"],
  ["current_company", "Company"],
  ["account_owner", "SPOC (account owner)"],
];
const ID_FIELDS = ["salesforce_account_id", "alma_id", "re_lookup_id", "linkedin_url"];

/** Before submitting: what will happen to each group. Order = the order shown. */
const DRAFT_GROUPS: { key: string; title: string; what: string; tone: string }[] = [
  { key: "pick", title: "Need you to choose who is meant", tone: "warn",
    what: "Only a name was given (or an ID the hub does not know yet), and people with this name are already in the hub. Many alumni share a name, so the hub does not guess: pick the right person, or mark them as new." },
  { key: "new", title: "New to the hub", tone: "",
    what: "Added to the hub under this list's name, and research is queued for them when you submit." },
  { key: "not_researched", title: "Already in the hub, never researched", tone: "",
    what: "No duplicate is created. They are tagged with this list, and research is queued for them when you submit." },
  { key: "in_progress", title: "Research already under way", tone: "",
    what: "Someone already started researching them. It is not started twice; their result will show here when it is ready." },
  { key: "researched_recent", title: "Already researched in the last 6 months", tone: "ok",
    what: "Nothing is redone: you get the existing result straight away. Tick “Research again” only if you know something has changed." },
  { key: "researched_stale", title: "Researched more than 6 months ago", tone: "",
    what: "Researched again as a new version, building on what was found before. Untick to keep the old result instead." },
  { key: "duplicate", title: "Listed twice in this file", tone: "muted", what: "Counted once." },
  { key: "invalid", title: "No name and no ID", tone: "muted", what: "Left out; there is nothing to look them up by." },
  { key: "skipped", title: "Left out by you", tone: "muted", what: "Not added and not researched." },
];

/** After submitting: where things stand now. */
const LIVE: { key: string; title: string; what: string; tone: string }[] = [
  { key: "already_researched", title: "Already researched", tone: "ok", what: "Results from earlier research; start from these." },
  { key: "under_way_elsewhere", title: "Already under way", tone: "", what: "Research someone started before this request." },
  { key: "queued", title: "Queued by this request", tone: "", what: "Being researched now." },
  { key: "ready", title: "Ready", tone: "ok", what: "Researched for this request; result available." },
  { key: "failed", title: "Could not start", tone: "bad", what: "Ask a researcher to look at these." },
  { key: "skipped", title: "Left out", tone: "muted", what: "Duplicates, blank lines or people you left out." },
];

// ------------------------------------------------------------------ list

export function RequestsPage() {
  const me = useMe();
  const [sp, setSp] = useSearchParams();
  const mine = sp.get("all") !== "1";
  const { data, error } = useLoad(() => api.get<ListItem[]>(`/api/requests${mine ? "?mine=true" : ""}`), [mine]);
  const canUpload = !!me && ["fundraiser", "researcher", "head_dr", "admin"].some((r) => me.roles.includes(r));

  return (
    <div className="page">
      <PageHead title="Research requests" action={canUpload && <Link to="/requests/new" className="btn primary">Send a new list</Link>}>
        Send a list of alumni to research. Before anything starts you see who is new, who already has a result, and whose
        research is under way.
      </PageHead>
      <div className="seg" role="radiogroup" aria-label="Whose lists">
        <button role="radio" aria-checked={mine} className={mine ? "on" : ""} onClick={() => setSp({})}>My lists</button>
        <button role="radio" aria-checked={!mine} className={!mine ? "on" : ""} onClick={() => setSp({ all: "1" })}>Everyone's</button>
      </div>
      <ErrorNote error={error} />
      {!data ? (
        <div className="loading">Loading…</div>
      ) : data.length === 0 ? (
        <div className="empty">No lists yet.{canUpload && <> <Link to="/requests/new">Send one</Link>.</>}</div>
      ) : (
        <ul className="req-list">
          {data.map((r) => (
            <li key={r.id} className="req-item">
              <div className="row">
                <div>
                  <Link to={`/requests/${r.id}`} className="strong">{r.label}</Link>
                  <div className="muted small">
                    {num(r.rows)} people · {r.file_name} · {r.created_by.split("@")[0]} · {when(r.submitted_at ?? r.created_at)}
                  </div>
                </div>
                <State kind={r.status === "draft" ? "waiting" : "done"}>{r.status === "draft" ? "Not submitted yet" : "Submitted"}</State>
              </div>
              <div className="req-counts">
                {(r.status === "draft" ? DRAFT_GROUPS : LIVE).filter((g) => r.summary[g.key]).map((g) => (
                  <Link key={g.key} to={`/requests/${r.id}?show=${g.key}`} className={`req-count tone-${g.tone || "plain"}`}>
                    <strong>{num(r.summary[g.key])}</strong> {g.title.toLowerCase()}
                  </Link>
                ))}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ new list

export function NewRequestPage() {
  const nav = useNavigate();
  const [file, setFile] = useState<File | null>(null);
  const [sheet, setSheet] = useState("");
  const [headerRow, setHeaderRow] = useState(1);
  const [pv, setPv] = useState<{ sheets: string[]; columns: string[]; rows: number; suggested_map: Record<string, string> } | null>(null);
  const [map, setMap] = useState<Record<string, string>>({});
  const [label, setLabel] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const load = async (f: File, sh = sheet, hr = headerRow) => {
    setErr(null);
    const fd = new FormData();
    fd.append("file", f);
    if (sh) fd.append("sheet", sh);
    fd.append("header_row", String(hr));
    try {
      const p = await api.form<typeof pv & object>("/api/requests/preview", fd);
      setPv(p);
      setMap(p.suggested_map);
    } catch (e) {
      setPv(null);
      setErr((e as Error).message);
    }
  };
  const hasKey = !!map.full_name || ID_FIELDS.some((f) => map[f]);
  const hasId = ID_FIELDS.some((f) => map[f]);

  return (
    <div className="page narrow">
      <PageHead title="Send a list to research" crumbs={<><Link to="/requests">Research requests</Link> / New list</>}>
        Any layout works. Nothing is added or started yet: next you see what will happen to each person, and can change it.
      </PageHead>

      <section className="sec">
        <h2>1. The file</h2>
        <FilePicker
          file={file}
          accept=".xlsx,.xls,.csv"
          onFile={(f) => {
            setFile(f);
            setSheet("");
            setHeaderRow(1);
            setPv(null);
            if (f) {
              setLabel((l) => l || f.name.replace(/\.(xlsx|xls|csv)$/i, ""));
              load(f, "", 1);
            }
          }}
        />
        <ErrorNote error={err} />
        {pv && file && (
          <div className="row" style={{ marginTop: 10, justifyContent: "flex-start" }}>
            {pv.sheets.length > 1 && (
              <label className="field inline">
                <span>Sheet</span>
                <select value={sheet} onChange={(e) => { setSheet(e.target.value); load(file, e.target.value, headerRow); }}>
                  {pv.sheets.map((s) => <option key={s}>{s}</option>)}
                </select>
              </label>
            )}
            <label className="field inline">
              <span>Headings are on row</span>
              <input type="number" min={1} value={headerRow} onChange={(e) => { const n = Number(e.target.value) || 1; setHeaderRow(n); load(file, sheet, n); }} />
            </label>
            <span className="muted small">{num(pv.rows)} people · {pv.columns.length} columns</span>
          </div>
        )}
      </section>

      {pv && file && (
        <>
          <section className="sec">
            <h2>2. Which column is which</h2>
            <p className="small muted">
              We guessed from the headings; check them. People are matched by ID only: Salesforce account ID first, then
              Alma ID, then RE ID. A name alone is never matched automatically, because many alumni share a name. If
              you only have names, you will be asked to choose the right person where there is more than one.
            </p>
            <div className="map-grid">
              {FIELDS.map(([f, lbl]) => (
                <label key={f} className="field inline">
                  <span>{lbl}</span>
                  <select value={map[f] ?? ""} onChange={(e) => setMap({ ...map, [f]: e.target.value })}>
                    <option value="">(not in this file)</option>
                    {pv.columns.map((c) => <option key={c}>{c}</option>)}
                  </select>
                </label>
              ))}
            </div>
            {!hasId && map.full_name && (
              <p className="warn-note small">
                This file has names but no IDs. Every person whose name is already in the hub will need you to choose
                who is meant, and anyone new is added on their name alone.
              </p>
            )}
          </section>

          <section className="sec">
            <h2>3. Name this list</h2>
            <label className="field">
              <span>So you and the researchers can find it later</span>
              <input value={label} placeholder="e.g. Delhi donor dinner, Jan 2027" onChange={(e) => setLabel(e.target.value)} />
            </label>
            <ActionButton
              className="btn primary"
              disabled={!hasKey || !label.trim()}
              title={!hasKey ? "Say which column holds the name or an ID" : undefined}
              onClick={async () => {
                const fd = new FormData();
                fd.append("file", file);
                fd.append("label", label.trim());
                fd.append("column_map", JSON.stringify(Object.fromEntries(Object.entries(map).filter(([, v]) => v))));
                if (sheet) fd.append("sheet", sheet);
                fd.append("header_row", String(headerRow));
                const r = await api.form<{ id: number }>("/api/requests", fd);
                nav(`/requests/${r.id}`);
              }}
            >
              Check this list
            </ActionButton>
          </section>
        </>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ one list

export function RequestPage() {
  const { id } = useParams();
  const nav = useNavigate();
  const [sp, setSp] = useSearchParams();
  const { data, error, reload } = useLoad(
    () => api.get<Req>(`/api/requests/${id}`),
    [id],
    (d) => d.request.status === "submitted" && !!d.summary.queued,
    15000,
  );
  const show = sp.get("show");
  const rows = useMemo(() => (data?.rows ?? []).filter((r) => !show || r.bucket === show), [data, show]);
  if (error && !data) return <div className="page"><ErrorNote error={error} /></div>;
  if (!data) return <div className="page loading">Loading…</div>;

  const req = data.request;
  const draft = req.status === "draft";
  const s = data.summary;
  const groups = draft ? DRAFT_GROUPS : LIVE;
  const toQueue = data.rows.filter((r) => !r.skip && (["new", "not_researched"].includes(r.grp) || (r.rerun && r.person_id))).length;
  const existing = data.rows.filter((r) => !r.skip && r.grp.startsWith("researched") && !r.rerun).length;
  const editable = draft && data.can_edit;
  const setShow = (k: string | null) => setSp(k && k !== show ? { show: k } : {});

  return (
    <div className="page">
      <PageHead
        title={req.label}
        crumbs={<><Link to="/requests">Research requests</Link> / {req.label}</>}
        action={
        editable && (
          <>
            <ActionButton
              className="btn quiet"
              confirm="Discard this list? Nothing has been added or started."
              onClick={async () => { await api.post(`/api/requests/${req.id}/cancel`); nav("/requests"); }}
            >
              Discard
            </ActionButton>
            <ActionButton
              className="btn primary"
              disabled={!!s.pick}
              title={s.pick ? "Choose who is meant on the highlighted lines first" : undefined}
              confirm={`Submit this list?\n\n• ${toQueue} will be researched\n• ${existing} already researched: you get their result now\n• ${s.in_progress ?? 0} already under way: linked, not started twice`}
              onClick={async () => { await api.post(`/api/requests/${req.id}/submit`); setSp({}); await reload(); }}
            >
              {toQueue ? `Submit and research ${toQueue}` : "Submit"}
            </ActionButton>
          </>
        )}
      >
        {num(data.rows.length)} lines from {req.file_name}, sent by {req.created_by.split("@")[0]}.{" "}
        {draft ? `Checked ${when(req.created_at)}, not submitted yet.` : `Submitted ${when(req.submitted_at)}.`}
      </PageHead>

      {draft ? (
        <div className="notice">
          Nothing has happened yet. Below is what will happen to each person when you submit.
          {s.pick ? <strong> {s.pick} {s.pick === 1 ? "line needs" : "lines need"} you to choose who is meant first.</strong> : null}
        </div>
      ) : (
        <div className="notice">
          This list was submitted. Each number below opens the people behind it with their latest result, so you can start
          from what is already known.
        </div>
      )}

      <div className="req-summary" role="group" aria-label={draft ? "What will happen" : "Where it stands"}>
        {groups.filter((g) => s[g.key]).map((g) => (
          <button key={g.key} className={`req-tile tone-${g.tone || "plain"}${show === g.key ? " on" : ""}`} aria-pressed={show === g.key} onClick={() => setShow(g.key)}>
            <span className="req-tile-n">{num(s[g.key])}</span>
            <span className="req-tile-t">{g.title}</span>
            {!draft && <span className="req-tile-w">{g.what}</span>}
          </button>
        ))}
      </div>
      {show && (
        <p className="small">
          Showing {num(rows.length)}: {groups.find((g) => g.key === show)?.title.toLowerCase()}.{" "}
          <button className="link" onClick={() => setShow(null)}>Show everyone</button>
        </p>
      )}

      {draft ? (
        groups.filter((g) => (!show || g.key === show) && rows.some((r) => r.bucket === g.key)).map((g) => (
          <section key={g.key} className={`sec req-group tone-${g.tone || "plain"}`}>
            <h2>{g.title} <span className="muted">({rows.filter((r) => r.bucket === g.key).length})</span></h2>
            <p className="small muted">{g.what}</p>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr><th className="num">Line</th><th>In the file</th><th>In the hub</th><th>What will happen</th>{editable && <th>Your choice</th>}</tr>
                </thead>
                <tbody>
                  {rows.filter((r) => r.bucket === g.key).map((r) => (
                    <DraftRow key={r.id} r={r} requestId={req.id} editable={editable} onChanged={reload} />
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        ))
      ) : (
        <section>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr><th className="num">Line</th><th>Alum</th><th>SPOC</th><th>Where it stands</th><th>Result</th><th className="num">Net worth</th><th>Confidence</th><th>As of</th><th /></tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id}>
                    <td className="num muted">{r.row_no}</td>
                    <td>
                      {r.person_id ? <Link to={`/people/${r.person_id}`} className="strong">{r.person_name}</Link> : <span>{String(r.input.full_name ?? "—")}</span>}
                      <div className="muted small">{[r.person_grad_year, r.person_company].filter(Boolean).join(" · ")}</div>
                    </td>
                    <td className="small">{r.person_owner ?? (r.input.account_owner as string) ?? "—"}</td>
                    <td>
                      <State kind={r.bucket === "failed" ? "waiting" : r.bucket === "queued" || r.bucket === "under_way_elsewhere" ? "none" : "done"}>{LIVE.find((g) => g.key === r.bucket)?.title ?? r.bucket}</State>
                      {r.run_status && r.bucket !== "skipped" && <div className="small"><StatusPill status={r.run_status} incomplete={r.incomplete} /></div>}
                      {r.outcome_note && <div className="muted small">{r.outcome_note}</div>}
                    </td>
                    <td><Band band={r.classification} /></td>
                    <td className="num">{r.headline_value ? cr(r.headline_value) : "—"}</td>
                    <td className="small">{r.confidence ?? "—"}</td>
                    <td className="small muted">{r.run_at ? when(r.run_at) : "—"}</td>
                    <td>{r.latest_run_id && r.bucket !== "skipped" && <Link to={`/research/${r.latest_run_id}`} className="small">Open research →</Link>}</td>
                  </tr>
                ))}
                {rows.length === 0 && <tr><td colSpan={9} className="empty">Nobody here.</td></tr>}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}

function Given({ input }: { input: Row["input"] }) {
  const ids = ID_FIELDS.filter((f) => input[f]).map((f) => `${FIELDS.find(([k]) => k === f)?.[1]}: ${input[f]}`);
  return (
    <>
      <div>{String(input.full_name ?? "(no name)")}{input.grad_year ? <span className="muted"> · {input.grad_year}</span> : null}</div>
      {ids.length > 0 && <div className="muted small mono-ish">{ids.join(" · ")}</div>}
      {input.account_owner && <div className="muted small">SPOC: {String(input.account_owner)}</div>}
    </>
  );
}

function DraftRow({ r, requestId, editable, onChanged }: { r: Row; requestId: number; editable: boolean; onChanged: () => void }) {
  const change = (body: object) => api.patch(`/api/requests/${requestId}/rows/${r.id}`, body).then(onChanged);
  const [picking, setPicking] = useState(r.grp === "pick");
  const researched = r.grp === "researched_recent" || r.grp === "researched_stale";
  return (
    <Fragment>
      <tr className={r.skip ? "dim" : ""}>
        <td className="num muted">{r.row_no}</td>
        <td><Given input={r.input} /></td>
        <td>
          {r.person_id && r.grp !== "pick" ? (
            <>
              <Link to={`/people/${r.person_id}`}>{r.person_name}</Link>
              <div className="muted small">{[r.person_grad_year, r.person_company].filter(Boolean).join(" · ")}</div>
              {r.latest_run_id && (
                <div className="small">
                  <Band band={r.classification} /> {r.headline_value ? cr(r.headline_value) : ""}{" "}
                  <Link to={`/research/${r.latest_run_id}`}>{r.run_at ? when(r.run_at) : "open"}</Link>
                </div>
              )}
            </>
          ) : r.grp === "pick" ? (
            <span className="muted small">{r.candidate_people.length} with this name</span>
          ) : (
            <span className="muted small">Not in the hub</span>
          )}
        </td>
        <td className="small">{r.note}</td>
        {editable && (
          <td className="req-choice">
            {researched && (
              <label className="check">
                <input type="checkbox" checked={r.rerun} onChange={(e) => change({ rerun: e.target.checked })} /> Research again
              </label>
            )}
            {r.candidate_people.length > 0 && r.grp !== "pick" && (
              <button className="link small" onClick={() => setPicking(!picking)}>{picking ? "Hide the people" : "Wrong person?"}</button>
            )}
            {!["duplicate", "invalid"].includes(r.grp) && (
              <label className="check">
                <input type="checkbox" checked={r.skip} onChange={(e) => change({ skip: e.target.checked })} /> Leave out
              </label>
            )}
          </td>
        )}
      </tr>
      {editable && picking && r.candidate_people.length > 0 && !r.skip && (
        <tr className="req-pick">
          <td />
          <td colSpan={4}>
            <div className="small strong">Who is line {r.row_no}?</div>
            <div className="req-cands">
              {r.candidate_people.map((c) => (
                <div key={c.id} className={`req-cand${r.person_id === c.id ? " suggested" : ""}`}>
                  <div>
                    <strong>{c.full_name}</strong> {r.person_id === c.id && r.grp === "pick" && <span className="tag">same batch</span>}
                    <div className="muted small">
                      {[c.grad_year, c.department, c.current_company, c.city].filter(Boolean).join(" · ") || "No details"}
                    </div>
                    <div className="muted small">
                      {[c.salesforce_account_id && `SF ${c.salesforce_account_id}`, c.alma_id && `Alma ${c.alma_id}`, c.re_lookup_id && `RE ${c.re_lookup_id}`, c.account_owner && `SPOC ${c.account_owner}`].filter(Boolean).join(" · ") || "No IDs on record"}
                      {c.classification ? " · researched" : ""}
                    </div>
                  </div>
                  <ActionButton className="btn small" onClick={() => change({ person_id: c.id }).then(() => setPicking(false))}>This one</ActionButton>
                </div>
              ))}
              <div className="req-cand">
                <div><strong>None of these</strong><div className="muted small">Add them as a new person.</div></div>
                <ActionButton className="btn small" onClick={() => change({ as_new: true }).then(() => setPicking(false))}>New person</ActionButton>
              </div>
            </div>
          </td>
        </tr>
      )}
    </Fragment>
  );
}
