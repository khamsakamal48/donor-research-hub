// Shown on a paused run: the one thing to do about it. It stands in the picture, or above the page as a box with its headline.
import { Link } from "react-router-dom";
import { api } from "../api";
import { can, useMe } from "../App";
import { openCheck, openLogin } from "../pages/Logins";
import type { Run } from "../types";
import { ActionButton } from "./ui";

export default function Paused({ run, headline, onChanged }: { run: Run; headline?: string; onChanged: () => Promise<void> }) {
  const me = useMe();
  const researcher = can(me, "researcher", "head_dr");
  const mine = !!me && run.runner === me.email;
  const names = run.blocked_on.map((id, i) => ({ id, label: run.blocked_labels[i] }));
  const special = (id: string) => id.startsWith("source:") || id.startsWith("check:") || ["connector", "agent", "runner", "reading"].includes(id);
  const logins = names.filter((n) => !special(n.id));
  const has = (id: string) => run.blocked_on.includes(id);
  const sources = names.filter((n) => n.id.startsWith("source:"));
  const checks = names.filter((n) => n.id.startsWith("check:")).map((n) => ({ source: n.id.slice(6), label: n.label.replace(/ \(.*\)$/, "") }));
  // Sources that did not open are not about signing in, so the way there (also in the header) stays out of it.
  const onlySources = sources.length > 0 && sources.length === names.length;
  const retry = !onlySources ? "Try again" : sources.length === 1 ? `Try ${sources[0].label.replace(/ \(.*\)$/, "")} again` : `Try all ${sources.length} again`;

  return (
    <section className={headline ? "paused" : "paused-in"} aria-label="What to do">
      {headline && <h2>{headline}</h2>}
      {has("runner") ? (
        <p>Nobody has taken this research yet. It runs with the logins of the researcher who takes it.</p>
      ) : (
        <p>{has("reading") && `${run.blocked_reason} `}Everything read so far is saved. Only what failed is checked again.</p>
      )}
      {logins.length > 0 && !mine && run.runner && (
        <p><b>{run.runner}</b> needs to sign in to {logins.map((l) => l.label).join(", ")} under My logins.{researcher && " Or continue with your own logins."}</p>
      )}
      {logins.length > 0 && mine && (
        <p>Sign in below and it carries on by itself. If signing in does not work, tell the hub admin.</p>
      )}
      {has("connector") && <p>The campus database connection is offline. It carries on by itself once that is back. Tell the hub admin if it stays like this.</p>}
      {has("agent") && <p>The research service is offline. Tell the hub admin.</p>}
      {checks.length > 0 && (
        <p>
          {checks.map((c) => c.label).join(", ")} {checks.length === 1 ? "wants" : "want"} proof that a person is there.{" "}
          {mine ? "Open it below and complete the check. The research then carries on by itself." : <><b>{run.runner}</b> can pass it, because the research uses their browser.</>}
        </p>
      )}
      {sources.length > 0 && <p>{sources.map((s) => s.label).join(", ")} could not be opened or read. Try again. If it keeps failing, tell the hub admin.</p>}
      <div className="btn-row">
        {mine && logins.map((l) => (
          <ActionButton key={l.id} className="btn primary" onClick={() => openLogin(l.id)}>Sign in to {l.label}</ActionButton>
        ))}
        {mine && checks.map((c) => (
          <ActionButton key={c.source} className="btn primary" onClick={() => openCheck(run.id, c.source)}>Pass the check on {c.label}</ActionButton>
        ))}
        {researcher && !has("runner") && (
          <ActionButton className={onlySources ? "btn primary" : "btn"} onClick={() => api.post(`/api/runs/${run.id}/resume`).then(onChanged)}>{retry}</ActionButton>
        )}
        {researcher && !mine && (
          <ActionButton className={has("runner") ? "btn primary" : "btn"} onClick={() => api.post(`/api/runs/${run.id}/take`).then(onChanged)}>Use my logins</ActionButton>
        )}
        {researcher && !onlySources && <Link className="btn" to="/logins">My logins</Link>}
      </div>
    </section>
  );
}
