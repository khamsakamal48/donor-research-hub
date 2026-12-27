// The first page everyone sees: where alumni come from, how many are researched, what was found, and what is
// happening now. Nothing here needs explaining by a presenter.
import { Link } from "react-router-dom";
import { api } from "../api";
import { can, useMe } from "../App";
import SourceFlow from "../components/SourceFlow";
import { Band, ErrorNote, useLoad } from "../components/ui";
import { cr, num } from "../format";
import { sourceLabel, useProcess } from "../process";
import type { Funnel } from "../types";

type Active = {
  run_id: number; full_name: string; status: string; paused: string | null; needs: string[]; sign_in: boolean;
  sources: number; read: number; reading: string[];
};
type Now = { total: number; rows: Active[]; sources_checked: number; method_approved: boolean };
type Result = {
  id: number; run_id: number; full_name: string; current_title: string | null; current_company: string | null;
  classification: string | null; headline_value: string | null; confidence: string | null;
};

const EVERY = 10000; // while the page is open, so it is right when research is started elsewhere

export default function Overview() {
  const p = useProcess();
  const me = useMe();
  const funnel = useLoad(() => api.get<Funnel>("/api/funnel"), [], () => true, EVERY);
  const now = useLoad(() => api.get<Now>("/api/research/now"), [], () => true, EVERY);
  const latest = useLoad(() => api.get<{ rows: Result[] }>("/api/people?stage=ready&sort=recent&limit=5"), [], () => true, EVERY);
  const asks = can(me, "researcher", "head_dr", "fundraiser");
  const error = funnel.error || now.error || latest.error;

  if (!funnel.data || !now.data) return error ? <div className="page"><ErrorNote error={`The overview could not be loaded: ${error}`} /></div> : <div className="loading">Loading…</div>;
  const c = funnel.data.counts;
  return (
    <div className="ov">
      <div className="ov-head">
        <div>
          <h1>{num(c.ready)} of {num(c.in_pipeline)} alumni researched</h1>
          <p className="lede">
            For the fundraising team and its leadership: each alum is looked up in {now.data.sources_checked} sources to
            estimate their net worth and how much they could give.
          </p>
        </div>
        {asks && <Link className="btn" to="/requests/new">Send a list to research</Link>}
      </div>
      {error && <div className="ov-pad"><ErrorNote error={`These numbers may be out of date: ${error}`} /></div>}
      <SourceFlow data={funnel.data} process={p} />
      <div className="ov-below">
        <section aria-labelledby="ov-now">
          <h2 id="ov-now">Alumni being researched now</h2>
          <InResearch now={now.data} canSignIn={can(me, "researcher", "head_dr")} />
        </section>
        <section aria-labelledby="ov-latest">
          <h2 id="ov-latest">Latest results</h2>
          {!now.data.method_approved && c.ready > 0 && <p className="ov-caution">Estimates. The method is not approved yet.</p>}
          <Latest rows={latest.data?.rows ?? []} />
          {c.feedback_open > 0 && (
            <p className="ov-more"><Link to="/banding?feedback=open">{num(c.feedback_open)} {c.feedback_open === 1 ? "note" : "notes"} from leadership to act on</Link></p>
          )}
        </section>
      </div>
    </div>
  );
}

function InResearch({ now, canSignIn }: { now: Now; canSignIn: boolean }) {
  const p = useProcess();
  if (!now.total) return <p className="ov-empty">Nobody right now. Pick people in <Link to="/alumni">Alumni</Link> and start research; their progress shows here.</p>;
  const doing = (r: Active) => {
    if (r.status === "extracting") return "Reading the evidence and working out facts";
    if (r.status === "awaiting_confirmation") return "Waiting for a researcher to check";
    if (r.status === "returned") return "Sent back to be researched again";
    const names = r.reading.map((id) => sourceLabel(p, id).split(" / ")[0]);
    return names.length ? `Reading ${names.length > 2 ? `${names.length} sources` : names.join(" and ")}` : "Waiting for the next source";
  };
  return (
    <>
      {now.rows.filter((r) => r.paused).map((r) => (
        <div key={r.run_id} className="ov-paused">
          <p>Research on <Link to={`/research/${r.run_id}`}><strong>{r.full_name}</strong></Link> is paused: {r.sign_in ? `signed out of ${r.needs.join(", ")}` : `could not open ${r.needs.join(", ")}`}.</p>
          {r.sign_in && canSignIn
            ? <Link className="btn primary" to="/logins">Sign in to {r.needs.length === 1 ? r.needs[0].split(" / ")[0] : `${r.needs.length} sites`}</Link>
            : <Link className="btn" to={`/research/${r.run_id}`}>See what it needs</Link>}
        </div>
      ))}
      <ul className="ov-running">
        {now.rows.filter((r) => !r.paused).map((r) => (
          <li key={r.run_id}>
            <Link to={`/research/${r.run_id}`}>
              <strong>{r.full_name}</strong>
              <span>{doing(r)}</span>
              <span className="ov-count">{r.read} of {r.sources}<span className="sr"> sources read</span></span>
              <span className="ov-bar" aria-hidden style={{ gridTemplateColumns: `repeat(${Math.max(1, r.sources)}, 1fr)` }}>
                {Array.from({ length: r.sources }, (_, i) => <i key={i} className={i < r.read ? "on" : ""} />)}
              </span>
            </Link>
          </li>
        ))}
      </ul>
      {now.total > now.rows.length && <p className="ov-more"><Link to="/research?stage=under_way">All {num(now.total)} in research</Link></p>}
    </>
  );
}

function Latest({ rows }: { rows: Result[] }) {
  if (!rows.length) return <p className="ov-empty">No results yet.</p>;
  return (
    <div className="ov-scroll">
      <table className="ov-table">
        <thead><tr><th>Alum</th><th className="num">Net worth</th><th>Band</th><th>Confidence</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td><Link to={`/research/${r.run_id}`}>{r.full_name}</Link><span>{[r.current_title, r.current_company].filter(Boolean).join(", ")}</span></td>
              <td className="num">{r.headline_value == null ? "No figure yet" : cr(r.headline_value)}</td>
              <td>{r.classification === "Insufficient data" ? "Not enough data" : <Band band={r.classification} />}</td>
              <td>{r.headline_value == null ? "" : r.confidence}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
