import { Fragment, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { can, useMe } from "../App";
import { ActionButton, ErrorNote, FilePicker, PageHead, useLoad } from "../components/ui";
import { day, num, when } from "../format";

type Source = {
  id: string;
  label: string;
  description: string;
  kind: "feed" | "excel";
  as_of: string | null;
  uploaded_at: string | null;
  generator: string | null;
  row_count: number | null;
  active_people: number;
  versions: number;
};

type Preview = {
  sheets: string[];
  columns: string[];
  rows: number;
  suggested_map: Record<string, string>;
  matching_templates: string[];
};

type LoadResult = { rows: number; new_people: number; matched: Record<string, number>; needs_review: number; dropped_from_source: number; duplicate?: boolean };

const FIELDS: [string, string, boolean][] = [
  ["full_name", "Full name", true],
  ["re_lookup_id", "RE lookup ID", false],
  ["re_constituent_id", "RE constituent ID", false],
  ["linkedin_url", "LinkedIn URL", false],
  ["grad_year", "Graduation year", false],
  ["department", "Department", false],
  ["degree", "Degree", false],
  ["current_title", "Current title", false],
  ["current_company", "Current company", false],
  ["city", "City", false],
  ["country", "Country", false],
];

export default function Sources() {
  const me = useMe();
  const { data, error, reload } = useLoad(() => api.get<Source[]>("/api/sources"), []);
  const [open, setOpen] = useState<string | null>(null);

  return (
    <div className="page">
      <PageHead title={data ? `Alumni come from ${data.length || "no"} ${data.length === 1 ? "source" : "sources"}` : "Sources"}>
        Each source is a list of alumni worth researching. Open one to see its people, or its versions to see when it was loaded.
      </PageHead>
      <ErrorNote error={error} />
      <section className="table-wrap">
        <table className="table">
          <thead>
            <tr><th>Source</th><th>Kind</th><th>Data as of</th><th>Last loaded</th><th className="num">Rows</th><th className="num">Alumni now</th><th className="num">Versions</th></tr>
          </thead>
          <tbody>
            {(data ?? []).map((s) => (
              <Fragment key={s.id}>
                <tr>
                  <td>
                    <Link to={`/alumni?source=${encodeURIComponent(s.id)}`} className="strong">{s.label}</Link>
                    <div className="muted small">{s.description}</div>
                  </td>
                  <td>{s.kind === "feed" ? "Analytics project" : "Offline file"}</td>
                  <td>{day(s.as_of)}</td>
                  <td className="small">{when(s.uploaded_at)}<div className="muted">{s.generator}</div></td>
                  <td className="num">{num(s.row_count)}</td>
                  <td className="num">{num(s.active_people)}</td>
                  <td className="num"><button className="link" aria-expanded={open === s.id} aria-label={`${s.versions} versions of ${s.label}`} onClick={() => setOpen(open === s.id ? null : s.id)}>{s.versions}</button></td>
                </tr>
                {open === s.id && (
                  <tr><td colSpan={7}><Versions key={s.versions} id={s.id} /></td></tr>
                )}
              </Fragment>
            ))}
            {data && data.length === 0 && (
              <tr><td colSpan={7} className="empty">No sources loaded yet.</td></tr>
            )}
          </tbody>
        </table>
      </section>

      {can(me, "researcher", "head_dr") && <Upload onLoaded={reload} />}
      <details className="sec tech">
        <summary><h2>For the technical team: refresh an analytics project</h2></summary>
          <p className="small">
            After Prominent Alums or Propensity Scoring is re-run in its own folder, publish its snapshot from a machine
            on the IIT Bombay network:
          </p>
          <pre className="mono small code-block">{`export HUB_URL=<this hub's address> HUB_FEED_TOKEN=<feed token>
hub-feed prominent-alums      # or: hub-feed propensity
hub-push <the folder it printed>`}</pre>
          <p className="muted small">
            People are matched on RE lookup ID, then RE constituent ID, then LinkedIn, then name and batch (flagged for
            a check). Someone who drops out of a list stays in the hub, marked as no longer listed.
          </p>
      </details>
    </div>
  );
}

function Versions({ id }: { id: string }) {
  const { data } = useLoad(
    () => api.get<{ id: number; as_of: string; generator: string; row_count: number; uploaded_by: string; uploaded_at: string }[]>(`/api/sources/${encodeURIComponent(id)}/versions`),
    [id],
  );
  return (
    <table className="table compact">
      <tbody>
        {(data ?? []).map((v) => (
          <tr key={v.id}>
            <td>as of {day(v.as_of)}</td>
            <td className="num">{num(v.row_count)} rows</td>
            <td className="small">{v.generator}</td>
            <td className="small">{v.uploaded_by} · {when(v.uploaded_at)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function Upload({ onLoaded, bare }: { onLoaded: () => void; bare?: boolean }) {
  const [file, setFile] = useState<File | null>(null);
  const [sheet, setSheet] = useState("");
  const [headerRow, setHeaderRow] = useState(1);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [map, setMap] = useState<Record<string, string>>({});
  const [label, setLabel] = useState("");
  const [description, setDescription] = useState("");
  const [reasonCols, setReasonCols] = useState<string[]>([]);
  const [scoreCol, setScoreCol] = useState("");
  const [result, setResult] = useState<LoadResult | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const doPreview = async (f: File, sh = sheet, hr = headerRow) => {
    setErr(null);
    setResult(null);
    const fd = new FormData();
    fd.append("file", f);
    if (sh) fd.append("sheet", sh);
    fd.append("header_row", String(hr));
    try {
      const p = await api.form<Preview>("/api/excel/preview", fd);
      setPreview(p);
      setMap(p.suggested_map);
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const upload = async (sourceId: string) => {
    const fd = new FormData();
    fd.append("source_id", sourceId);
    fd.append("file", file!);
    const r = await api.form<LoadResult>("/api/excel/upload", fd);
    setResult(r);
    onLoaded();
  };

  return (
    <section className={bare ? "" : "sec"}>
      {!bare && <h2>Add a list from a file</h2>}
      <p className="small muted">
        The first time you load a new kind of file you say which column is which; that mapping is saved,
        so the next file in the same layout loads in one click. Only the mapped columns and the ones you pick as
        "why they are listed" are kept.
      </p>
      <FilePicker
        file={file}
        accept=".xlsx,.xls,.csv"
        onFile={(f) => {
          setFile(f);
          setSheet("");
          setHeaderRow(1);
          setPreview(null);
          if (f) doPreview(f, "", 1);
        }}
      />
      <ErrorNote error={err} />
      {preview && file && (
        <div className="upload-map">
          <div className="row">
            {preview.sheets.length > 1 && (
              <label className="field inline">
                <span>Sheet</span>
                <select value={sheet} onChange={(e) => { setSheet(e.target.value); doPreview(file, e.target.value, headerRow); }}>
                  {preview.sheets.map((s) => <option key={s}>{s}</option>)}
                </select>
              </label>
            )}
            <label className="field inline">
              <span>Headings are on row</span>
              <input type="number" min={1} value={headerRow} onChange={(e) => { const n = Number(e.target.value) || 1; setHeaderRow(n); doPreview(file, sheet, n); }} />
            </label>
            <span className="muted small">{num(preview.rows)} rows · {preview.columns.length} columns</span>
          </div>

          {preview.matching_templates.length > 0 && (
            <div className="notice">
              This file matches a saved layout.{" "}
              {preview.matching_templates.map((t) => (
                <ActionButton key={t} className="btn primary small" onClick={() => upload(t)}>Load as {t.replace(/^excel:/, "")}</ActionButton>
              ))}
            </div>
          )}

          <h3>New layout: map the columns</h3>
          <div className="map-grid">
            {FIELDS.map(([f, lbl, req]) => (
              <label key={f} className="field inline">
                <span>{lbl}{req ? " *" : ""}</span>
                <select value={map[f] ?? ""} onChange={(e) => setMap({ ...map, [f]: e.target.value })}>
                  <option value="">(not in this file)</option>
                  {preview.columns.map((c) => <option key={c}>{c}</option>)}
                </select>
              </label>
            ))}
          </div>
          <label className="field">
            <span>Columns that say why each person is listed (shown in the alumni list)</span>
            <select multiple size={Math.min(6, preview.columns.length)} value={reasonCols} onChange={(e) => setReasonCols([...e.target.selectedOptions].map((o) => o.value))}>
              {preview.columns.map((c) => <option key={c}>{c}</option>)}
            </select>
          </label>
          <label className="field">
            <span>Score column for sorting (optional)</span>
            <select value={scoreCol} onChange={(e) => setScoreCol(e.target.value)}>
              <option value="">None</option>
              {preview.columns.map((c) => <option key={c}>{c}</option>)}
            </select>
          </label>
          <label className="field">
            <span>Name for this source *</span>
            <input value={label} placeholder="e.g. Hyderabad chapter list" onChange={(e) => setLabel(e.target.value)} />
          </label>
          <label className="field">
            <span>Description</span>
            <input value={description} onChange={(e) => setDescription(e.target.value)} />
          </label>
          <ActionButton
            className="btn primary"
            disabled={!label.trim() || !map.full_name}
            onClick={async () => {
              const cm = Object.fromEntries(Object.entries(map).filter(([, v]) => v));
              const keys = [cm.re_lookup_id, cm.linkedin_url, cm.full_name].filter(Boolean).slice(0, 1);
              const t = await api.post<{ source_id: string }>("/api/excel/templates", {
                label, description, sheet: sheet || null, header_row: headerRow, column_map: cm,
                key_columns: cm.re_lookup_id || cm.linkedin_url ? keys : [cm.full_name, cm.grad_year].filter(Boolean),
                reason_columns: reasonCols, score_column: scoreCol || null,
              });
              await upload(t.source_id);
            }}
          >
            Save layout and load file
          </ActionButton>
        </div>
      )}
      {result && (
        <div className="notice">
          {result.duplicate
            ? "This exact file was loaded before; nothing changed."
            : `Loaded ${num(result.rows)} rows: ${num(result.new_people)} new people, ${num(Object.values(result.matched).reduce((a, b) => a + b, 0))} matched to people already in the hub, ${num(result.needs_review)} to check.`}
        </div>
      )}
    </section>
  );
}
