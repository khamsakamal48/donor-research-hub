import { useCallback, useEffect, useRef, useState, type KeyboardEvent as KeyboardEventOf, type ReactNode } from "react";
import { MISSING_LABEL, STATUS_LABEL, type ProcessDef } from "../types";
import { cr, num, pageUrl, siteName } from "../format";
import { classColor, classLabel, useProcess } from "../process";

/** Load data, reload on demand, optionally poll while `poll(data)` is true. */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[], poll?: (d: T) => boolean, everyMs = 4000) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [turn, setTurn] = useState(0); // counts answers, so one missed answer does not end the watching
  const last = useRef<string | null>(null);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const asked = useRef(0);
  const reload = useCallback(() => {
    const mine = ++asked.current; // a slow answer to an older question must not replace a newer one
    return fnRef.current().then(
      (d) => {
        if (mine !== asked.current) return d;
        const text = JSON.stringify(d);
        if (text !== last.current) setData(d); // the same answer again: nothing to draw
        last.current = text;
        setError(null);
        setTurn((n) => n + 1);
        return d;
      },
      (e) => {
        if (mine !== asked.current) return null;
        setError(e.message);
        setTurn((n) => n + 1);
        return null;
      },
    );
  }, []);
  useEffect(() => {
    last.current = null;
    setData(null);
    reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  const watching = !!poll && data !== null && poll(data);
  useEffect(() => {
    if (!watching) return;
    const t = setTimeout(reload, everyMs);
    return () => clearTimeout(t);
  }, [data, turn, watching, reload, everyMs]);
  const put = useCallback((d: T) => { last.current = null; setData(d); }, []);
  return { data, error, reload, setData: put };
}

const MOVING = ["collecting", "extracting"], WAITING = ["blocked", "awaiting_confirmation", "returned"];

/** Where research stands, in words. Colour is kept for results: a short line of dashes means it is running now, and a bar
 *  in front means it waits for someone. */
export function StatusPill({ status, incomplete }: { status: string | null | undefined; incomplete?: string | null }) {
  const s = status || "not_started";
  // calculated without a figure: say what is missing, never "Result ready"
  const text = incomplete && s === "awaiting_confirmation" ? MISSING_LABEL[incomplete] ?? incomplete : STATUS_LABEL[s] ?? s;
  return <State kind={MOVING.includes(s) ? "running" : WAITING.includes(s) ? "waiting" : s === "not_started" ? "none" : "done"}>{text}</State>;
}

export function State({ kind, children }: { kind: "running" | "waiting" | "done" | "none"; children: ReactNode }) {
  return <span className={`state state-${kind}`}>{kind === "running" && <i aria-hidden><b /><b /><b /></i>}{children}</span>;
}

/** The top of every page: what it says, one sentence, and the main action at the right. */
export function PageHead({ title, crumbs, action, children }: { title: ReactNode; crumbs?: ReactNode; action?: ReactNode; children?: ReactNode }) {
  return (
    <header className="page-head">
      <div>
        {crumbs && <div className="crumbs">{crumbs}</div>}
        <h1>{title}</h1>
        {children && <p className="lede">{children}</p>}
      </div>
      {action && <div className="head-actions">{action}</div>}
    </header>
  );
}

/** The browser's own file button cannot be styled and says "No file chosen" in its own words. */
export function FilePicker({ file, accept, onFile }: { file: File | null; accept: string; onFile: (f: File | null) => void }) {
  return (
    <div className="file-pick">
      <label className={file ? "btn" : "btn primary"}>
        {file ? "Choose another file" : "Choose a file"}
        <input type="file" className="sr" accept={accept} onChange={(e) => onFile(e.target.files?.[0] ?? null)} />
      </label>
      <span className="muted">{file ? file.name : "Excel or CSV"}</span>
    </div>
  );
}

/** A result class (band) badge, coloured by the tone the research process gives it. */
export function Band({ band, process }: { band: string | null | undefined; process?: ProcessDef | null }) {
  const active = useProcess();
  if (!band) return <span className="muted">—</span>;
  const p = process ?? active;
  const label = p.result_classes.find((c) => c.id === band)?.description;
  return <span className="band" style={{ borderColor: classColor(p, band) }} title={label}>{classLabel(p, band)}</span>;
}

/** One summary field of a result, formatted as the research process declares. */
export function FieldValue({ format, value, process }: { format: string; value: unknown; process?: ProcessDef | null }) {
  if (value === null || value === undefined || value === "") return <span className="muted">—</span>;
  if (format === "crore") return <>{cr(value as string)}</>;
  if (format === "class") return <Band band={String(value)} process={process} />;
  if (format === "number") return <>{num(value as number)}</>;
  if (format === "bool") return <>{value ? "Yes" : "No"}</>;
  const s = String(value);
  // Engine codes such as PAPER or SEMI_LIQUID read as "Paper", "Semi liquid".
  if (/^[A-Z][A-Z_]+$/.test(s)) return <>{s.charAt(0) + s.slice(1).toLowerCase().replace(/_/g, " ")}</>;
  return <>{s}</>;
}

export function Tag({ tag }: { tag: string }) {
  const cls = tag === "SOP" ? "tag tag-sop" : tag === "SOP-GAP" ? "tag tag-gap" : "tag tag-proposed";
  const title =
    tag === "SOP"
      ? "Written in the SOP"
      : tag === "SOP-GAP"
        ? "The SOP is unclear or contradicts itself here; awaiting a Head of DR ruling"
        : "Not in the SOP; proposed to fill a gap; can be changed on the Methodology page";
  return <span className={cls} title={title}>{TAG_LABEL[tag] ?? tag}</span>;
}
/** Where a rule comes from. The SOP is the team's written method. */
export const TAG_LABEL: Record<string, string> = { SOP: "From the SOP", PROPOSED: "Our proposal", "SOP-GAP": "SOP unclear" };

export function ErrorNote({ error }: { error: string | null | undefined }) {
  if (!error) return null;
  return <div className="error" role="alert">{error}</div>;
}

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  // The keyboard stays inside the window while it is open, and goes back to where it was afterwards.
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    if (!box.current?.contains(before)) box.current?.focus();
    return () => before?.focus?.();
  }, []);
  const keepInside = (e: KeyboardEventOf) => {
    if (e.key !== "Tab" || !box.current) return;
    const all = [...box.current.querySelectorAll<HTMLElement>("a[href], button, input, select, textarea, summary, [tabindex='0']")].filter((x) => !x.matches(":disabled") && x.checkVisibility());
    const first = all[0], last = all[all.length - 1], at = document.activeElement;
    if (e.shiftKey ? at === first || at === box.current : at === last) {
      e.preventDefault();
      (e.shiftKey ? last : first)?.focus();
    }
  };
  return (
    <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={wide ? "modal wide" : "modal"} role="dialog" aria-modal="true" aria-label={title} ref={box} tabIndex={-1} onKeyDown={keepInside}>
        <div className="modal-head">
          <h2>{title}</h2>
          <button className="icon-btn" aria-label="Close" onClick={onClose}>×</button>
        </div>
        <div className="modal-body">{children}</div>
      </div>
    </div>
  );
}

/** A button that runs an async action, disables itself meanwhile and shows the error underneath. */
export function ActionButton({
  onClick,
  children,
  className = "btn",
  disabled,
  confirm,
  title,
}: {
  onClick: () => Promise<unknown>;
  children: ReactNode;
  className?: string;
  disabled?: boolean;
  confirm?: string;
  title?: string;
}) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  return (
    <span className="action">
      <button
        className={className}
        disabled={disabled || busy}
        title={title}
        onClick={async () => {
          if (confirm && !window.confirm(confirm)) return;
          setBusy(true);
          setErr(null);
          try {
            await onClick();
          } catch (e) {
            setErr((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? "Working…" : children}
      </button>
      {err && <span className="error inline">{err}</span>}
    </span>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

/** Opens the page a source was read from, in a new tab. The address is visible, so it is clear where it leads. */
export function PageLink({ url, full }: { url: string | null | undefined; full?: boolean }) {
  const to = pageUrl(url);
  if (!to) return null;
  return (
    <a className="page-link" href={to} title={to} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>
      Open on {siteName(to)} ↗{full && <span className="muted small page-address">{to}</span>}
    </a>
  );
}
