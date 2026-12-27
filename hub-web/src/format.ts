export function cr(v: string | number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  if (!isFinite(n)) return String(v);
  return "₹" + n.toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits }) + " Cr";
}

export function when(v: string | null | undefined): string {
  if (!v) return "—";
  const d = new Date(v);
  return d.toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function day(v: string | null | undefined): string {
  if (!v) return "—";
  return new Date(v).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

export function num(v: number | string | null | undefined): string {
  if (v === null || v === undefined) return "—";
  return Number(v).toLocaleString("en-IN");
}

/** A short, readable rendering of a fact value (an object becomes "field: value · field: value"). */
export function factSummary(v: unknown): string {
  if (v === null || v === undefined) return "—";
  if (typeof v !== "object") return String(v);
  const parts: string[] = [];
  for (const [k, val] of Object.entries(v as Record<string, unknown>)) {
    // Leave out references and default/empty values so the summary shows what was actually found.
    if (k === "ref" || val === null || val === undefined || val === "" || val === false) continue;
    if ((val === 0 || val === "0" || (k === "vested_fraction" && String(val) === "1")) && k !== "stake_pct") continue;
    if (typeof val === "object" && val && "amount" in (val as object)) {
      const m = val as { amount: string | number; currency: string };
      parts.push(`${k}: ${m.currency} ${Number(m.amount).toLocaleString("en-IN")}`);
    } else if (typeof val === "object") parts.push(`${k}: ${JSON.stringify(val)}`);
    else parts.push(`${k}: ${val}`);
  }
  return parts.join(" · ");
}

/** Who put a fact on the run, in words: Claude reading evidence, a researcher, an agent over the API, a connector. */
export function readBy(extractedBy: string): string {
  const [kind, who = ""] = extractedBy.split(/:(.*)/s);
  if (kind === "claude") return "Claude (read from evidence)";
  if (kind === "researcher") return "researcher";
  if (kind === "agent") return `Claude agent (${who})`;
  if (kind === "connector") return `connector (${who})`;
  return extractedBy;
}

/** Where a person can see what a source showed. Two sources are read through an address meant for programs. */
export function pageUrl(url: string | null | undefined): string | null {
  if (!url || !/^https?:\/\//.test(url)) return null;
  if (url.startsWith("https://efts.sec.gov/LATEST/search-index?")) return url.replace("https://efts.sec.gov/LATEST/search-index?", "https://www.sec.gov/edgar/search/#/");
  if (/^https:\/\/www\.levels\.fyi\/.+\.md$/.test(url)) return url.slice(0, -3);
  return url;
}

export function siteName(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/** Counted together with the same thing from another source. */
export function isMerged(f: { status: string; decided_by: string | null }): boolean {
  return f.status === "rejected" && f.decided_by === "automatic";
}

/** A fact's status in the researcher's words. */
export function factStatus(f: { status: string; decided_by: string | null }): string {
  if (isMerged(f)) return "merged";
  if (f.status === "proposed") return "to check";
  if (f.status === "confirmed") return f.decided_by === "automatic" ? "accepted automatically" : "confirmed";
  return f.status;
}
