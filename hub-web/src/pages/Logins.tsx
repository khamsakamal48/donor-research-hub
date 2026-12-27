// My logins: a researcher signs in to Claude and the research sites once, in a private browser on the server.
// Written for people who do not think about browsers: one row per site, one button, plain words.
import { useState } from "react";
import { api } from "../api";
import { can, useMe } from "../App";
import { ActionButton, ErrorNote, PageHead, State, useLoad } from "../components/ui";
import { when } from "../format";
import { useProcess } from "../process";
import type { Login, SourceSwitch, Workspace } from "../types";

const WORDS: Record<Login["state"], string> = {
  ok: "Signed in",
  needs_login: "Needs signing in",
  limited: "Usage limit reached",
  unknown: "Not signed in yet",
};

export const openLogin = (service: string) => openWindow("/api/workspace/open", { service });

/** The page where a site asked for proof of a person. Once passed, the source is checked again by itself. */
export const openCheck = (runId: number, source: string) => openWindow(`/api/runs/${runId}/jobs/${source}/human-check`, {});

async function openWindow(path: string, body: object) {
  // opened before the request, or the browser treats it as an unwanted pop-up
  const w = window.open("about:blank", "hub-login");
  try {
    const r = await api.post<{ url: string }>(path, body);
    if (w) {
      w.opener = null;
      w.location.href = r.url;
    } else window.location.href = r.url;
  } catch (e) {
    w?.close();
    throw e;
  }
}

export default function LoginsPage() {
  const me = useMe();
  const { data, error, setData } = useLoad(() => api.get<Workspace>("/api/workspace"), [], () => true, 5000);
  if (error && !data) return <div className="page"><h1>My logins</h1><ErrorNote error={error} /></div>;
  if (!data) return <div className="page">Loading…</div>;
  const left = data.logins.filter((l) => l.state !== "ok").length;

  return (
    <div className="page logins">
      <PageHead title={left ? `${left} of ${data.logins.length} logins need you` : "All your logins work"}>
        Research you start uses your own accounts. Sign in to each one once. If a site signs you out later, research stops
        and this page shows which one to fix.
      </PageHead>
      {!data.online && (
        <div className="error" role="alert">The research service is not running. Tell the hub admin; nothing here will work until it is back.</div>
      )}
      <p className="sr" role="status">{left ? `${left} of ${data.logins.length} still to sign in.` : "All signed in. Research can start."}</p>
      <ul className="login-list">
        {data.logins.map((l) => (
          <li key={l.service}>
            <div>
              <strong>{l.label}</strong>
              <State kind={l.state === "ok" ? "done" : "waiting"}>{WORDS[l.state]}</State>
              <div className="muted small">
                {l.state === "limited"
                  ? "Your Claude plan has reached its limit. Research carries on by itself once it resets."
                  : [l.state === "needs_login" ? l.detail : null, l.last_check ? `checked ${when(l.last_check)}` : null].filter(Boolean).join(" · ")}
              </div>
            </div>
            {l.state !== "limited" && (
              <ActionButton className={l.state === "ok" ? "btn" : "btn primary"} disabled={!data.online} onClick={() => openLogin(l.service)}>
                {l.state === "ok" ? "Open" : "Sign in"}
              </ActionButton>
            )}
          </li>
        ))}
      </ul>
      <h2>How to sign in</h2>
      <ol className="login-how">
        <li>Press <b>Sign in</b>. A new tab shows a browser that runs on the server.</li>
        <li>Sign in there as you normally would, including any code sent to your phone.</li>
        <li>Come back to this page. The row turns to “Signed in” within a few seconds. You can then close the tab.</li>
      </ol>
      <p className="muted small">Only you can open your window. The hub sees whether a login works, not your password.</p>
      <ActionButton disabled={!data.online || !data.slot} onClick={async () => setData(await api.post<Workspace>("/api/workspace/check"))}>
        Check all logins now
      </ActionButton>
      {can(me, "admin") && me?.roles.includes("admin") && <Admin />}
    </div>
  );
}

function Admin() {
  const process = useProcess();
  const people = useLoad(() => api.get<{ user_email: string; logins: Record<string, Login["state"]> }[]>("/api/workspaces"), [], () => true, 15000);
  const off = useLoad(() => api.get<SourceSwitch[]>("/api/source-switches"), []);
  const [source, setSource] = useState("");
  const [reason, setReason] = useState("");
  const label = (id: string) => (id === "claude" ? "Claude" : process.sources.find((s) => s.id === id)?.label ?? id);
  return (
    <section className="login-admin">
      <h2>For the admin</h2>
      <h3>Everyone's logins</h3>
      {(people.data ?? []).length === 0 && <p className="muted small">Nobody has signed in yet.</p>}
      <ul className="ev-list">
        {(people.data ?? []).map((p) => {
          const bad = Object.entries(p.logins).filter(([, s]) => s !== "ok").map(([k, s]) => `${label(k)}${s === "limited" ? " (limit)" : ""}`);
          return <li key={p.user_email}>{p.user_email}: {bad.length ? <span className="warn-text">needs {bad.join(", ")}</span> : Object.keys(p.logins).length ? "all signed in" : "not checked yet"}</li>;
        })}
      </ul>
      <h3>Switch a source off for everyone</h3>
      <p className="muted small">
        Use this only when a source will be out for some time. Research goes on without it, every result says it was not
        checked, and confidence is lower where the source is required.
      </p>
      {(off.data ?? []).map((s) => (
        <p key={s.source}>
          <b>{label(s.source)}</b> is off: {s.reason} <span className="muted small">({s.off_by}, {when(s.off_at)})</span>{" "}
          <ActionButton onClick={() => api.post(`/api/source-switches/${s.source}`, { off: false }).then(off.reload)}>Switch on</ActionButton>
        </p>
      ))}
      <div className="switch-form">
        <label className="field"><span>Source</span>
          <select value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="">Choose…</option>
            {process.sources.filter((s) => !(off.data ?? []).some((o) => o.source === s.id)).map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
          </select>
        </label>
        <label className="field"><span>Reason (shown on results)</span><input value={reason} onChange={(e) => setReason(e.target.value)} /></label>
        <ActionButton disabled={!source || !reason.trim()} onClick={async () => {
          await api.post(`/api/source-switches/${source}`, { off: true, reason });
          setSource(""); setReason("");
          await off.reload();
        }}>Switch off</ActionButton>
      </div>
    </section>
  );
}
