import { createContext, useContext, useEffect, useState } from "react";
import { Link, Navigate, NavLink, Route, Routes, useLocation, useParams } from "react-router-dom";
import { api } from "./api";
import { theme, toggleTheme } from "./theme";
import { authMode, DEV_USERS, devUser, setDevUser, signOut } from "./auth";
import type { Me } from "./types";
import { ProcessProvider } from "./process";
import SourceHealth from "./components/SourceHealth";
import Overview from "./pages/Overview";
import PipelineTab from "./pages/Pipeline";
import ResearchTab from "./pages/Research";
import BandingTab from "./pages/Banding";
import PersonPage from "./pages/Person";
import Sources from "./pages/Sources";
import Methodology from "./pages/Methodology";
import LoginsPage from "./pages/Logins";
import { NewRequestPage, RequestPage, RequestsPage } from "./pages/Requests";

const MeCtx = createContext<Me | null>(null);
export const useMe = () => useContext(MeCtx);
export function can(me: Me | null, ...roles: string[]) {
  return !!me && (me.roles.includes("admin") || roles.some((r) => me.roles.includes(r)));
}

/** "/" was the alumni list before the overview: an address with filters still opens it. */
function Home() {
  const loc = useLocation();
  return loc.search || loc.hash === "#sources" ? <Navigate to={`/alumni${loc.search}${loc.hash}`} replace /> : <Overview />;
}

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api.get<Me>("/api/me").then(setMe, (e) => setErr(e.message));
  }, []);

  if (err) return <div className="fatal">{err}</div>;
  if (!me) return <div className="loading-page">Loading…</div>;

  return (
    <MeCtx.Provider value={me}>
      <ProcessProvider>
        <Shell me={me} />
      </ProcessProvider>
    </MeCtx.Provider>
  );
}

function Shell({ me }: { me: Me }) {
  const loc = useLocation();
  const [look, setLook] = useState(theme);
  return (
      <div className="shell">
        <header className="topbar">
          <Link to="/" className="brand">
            <svg className="brand-mark" viewBox="0 0 24 24" width="22" height="22" aria-hidden>
              <path d="M2 12h9M11 12 22 4M11 12h11M11 12l11 8" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
            </svg>
            <span>Donor Research Hub</span>
          </Link>
          <nav className="tabs-main" aria-label="Main">
            <NavLink to="/" end>Overview</NavLink>
            <NavLink to="/alumni" className={({ isActive }) => (isActive || loc.pathname.startsWith("/people") ? "active" : "")}>Alumni</NavLink>
            <NavLink to="/research">Net worth research</NavLink>
            <NavLink to="/banding">Results</NavLink>
          </nav>
          <div className="who">
            <SourceHealth />
            <NavLink to="/requests" className="quiet-link">Research requests</NavLink>
            {can(me, "researcher", "head_dr") && <NavLink to="/logins" className="quiet-link">My logins</NavLink>}
            <NavLink to="/methodology" className="quiet-link">Methodology</NavLink>
            <button className="btn small" onClick={() => setLook(toggleTheme())}>{look === "light" ? "Dark" : "Light"}</button>
            {authMode() === "dev" ? (
              <label className="viewing-as">
                <span className="muted">Viewing as</span>
              <select
                aria-label="Viewing as"
                value={devUser()}
                onChange={(e) => {
                  setDevUser(e.target.value);
                  window.location.reload();
                }}
              >
                {DEV_USERS.map((u) => (
                  <option key={u} value={u}>{u.split("|")[1]}</option>
                ))}
              </select>
              </label>
            ) : (
              <>
                <span title={`${me.email} · ${me.roles.join(", ")}`}>{me.name || me.email}</span>
                <button className="link" onClick={() => signOut()}>Sign out</button>
              </>
            )}
          </div>
        </header>
        <main>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/alumni" element={<PipelineTab />} />
            <Route path="/people/:id" element={<PersonPage />} />
            <Route path="/research" element={<ResearchTab />} />
            <Route path="/research/:runId" element={<ResearchTab />} />
            <Route path="/banding" element={<BandingTab />} />
            <Route path="/sources" element={<Sources />} />
            <Route path="/logins" element={<LoginsPage />} />
            <Route path="/methodology" element={<Methodology />} />
            <Route path="/requests" element={<RequestsPage />} />
            <Route path="/requests/new" element={<NewRequestPage />} />
            <Route path="/requests/:id" element={<RequestPage />} />
            {/* old links */}
            <Route path="/pipeline" element={<Navigate to="/alumni" replace />} />
            <Route path="/runs/:id" element={<RunRedirect />} />
            <Route path="*" element={<div className="page"><h1>Not found</h1></div>} />
          </Routes>
        </main>
      </div>
  );
}

function RunRedirect() {
  const { id } = useParams();
  return <Navigate to={`/research/${id}`} replace />;
}
