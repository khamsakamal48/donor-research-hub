"""The research brief, generated from the run (output-template.md structure). Nothing here is written by
Claude: every line comes from confirmed facts, source jobs and the engine's graph."""
from __future__ import annotations

import json
from collections import defaultdict

from research_process import BriefInput

from .sources import BY_ID

SECTIONS = [("professional", "Professional background"), ("education", "Educational background"),
            ("iitb_relationship", "IIT Bombay relationship"), ("philanthropy", "Philanthropic profile"),
            ("media", "Media and online presence"), ("company", "Sector and company information")]
STATE_WORDS = {"done": "checked", "empty": "checked — nothing found", "manual": "pasted by researcher",
               "needs_login": "NOT CHECKED (login needed)", "failed": "NOT CHECKED (failed)",
               "queued": "not run", "running": "still running", "not_applicable": "not applicable",
               "waiting": "not run", "switched_off": "switched off by the admin, not checked"}


def filename(person: dict, run: dict) -> str:
    parts = person["full_name"].split()
    sur, first = (parts[-1], "-".join(parts[:-1])) if len(parts) > 1 else (parts[0], "")
    d = (run["calculated_at"] or run["started_at"]).date().isoformat()
    return f"Donor-Research_{sur}-{first}_{d}.md".replace(" ", "")


def render(b: BriefInput, process=None) -> tuple[str, str]:
    """The brief, from data the hub gathers (BriefInput). Pure: no database access."""
    run, p, facts, jobs, log = b.run, b.person, b.facts, b.jobs, b.log
    res = run["result"] or {}
    L: list[str] = []
    w = L.append
    w(f"# Donor Research Brief — {p['full_name']}")
    w(f"**Researched:** {(run['calculated_at'] or run['started_at']):%Y-%m-%d} · **Run:** v{run['version']} "
      f"· **Ruleset:** v{res.get('ruleset', {}).get('version', run['ruleset_version'])} "
      f"({res.get('ruleset', {}).get('status', '')}) · **Status:** {run['status'].replace('_', ' ')}")
    w(f"**Result hash:** `{run['result_hash'] or '—'}` (same facts + same ruleset always give this hash)\n")
    w("## 1. Identity")
    w(f"- **IITB:** {p.get('grad_year') or '?'} {p.get('degree') or ''} {p.get('department') or ''}".rstrip())
    w(f"- **Currently:** {p.get('current_title') or '?'} at {p.get('current_company') or '?'}, "
      f"{p.get('city') or ''} {p.get('country') or ''}".rstrip())
    w(f"- **LinkedIn:** {p.get('linkedin_url') or '—'}")
    w(f"- **Salesforce ID:** {p.get('salesforce_account_id') or '—'} · **RE ID:** {p.get('re_lookup_id') or '—'}\n")
    w("## 2. Stage 1 — Profile research")
    prof = defaultdict(list)
    for f in facts:
        if f["key"] == "profile" and isinstance(f["value"], dict):
            prof[f["value"].get("section", "professional")].append(f)
    for key, title in SECTIONS:
        w(f"### {title}")
        items = prof.get(key, [])
        w("\n".join(f"- {f['value'].get('text')} _(source: {f['title'] or f['source']}{', ' + f['url'] if f['url'] else ''})_"
                    for f in items) or "- Nothing confirmed.")
        w("")
    w("## 3. Route")
    w(f"**{', '.join(run['routes']) or '—'}**" + (" — dual role, summed (SOP §15.2)" if len(run["routes"]) > 1 else ""))
    sugg = (run["route_suggestion"] or {}).get("suggestion") or {}
    if sugg.get("reasons"):
        w(f"\nClaude suggested: {', '.join(sugg.get('routes', []))} — {sugg['reasons']}")
    w("\n## 4. Stage 2 — Net worth working\n")
    w("| Step | Working | Rule | Evidence |")
    w("|---|---|---|---|")
    for n in res.get("nodes", []):
        if n["kind"] in ("calc", "input", "result", "heuristic", "missing") and n.get("group") not in ("sources",):
            rules = ", ".join(f"`{r['id']}` [{r['tag']}]" for r in n["rules"])
            w(f"| {n['label']} | {(n['working'] or n['display'] or '').replace('|', '/')} | {rules} | "
              f"{', '.join(n['evidence'])} |")
    w(f"\n**Banded figure: ₹{res.get('net_worth_cr') or '—'} Cr** (liquid / financial wealth only; basis: {res.get('basis')})"
      + (f" — **{res['headline_note']}**" if res.get("headline_note") else "") + "\n")
    w("## 5. Recommendation")
    w(f"- **Band (recommended, pending Head of Donor Relations):** {res.get('band')}"
      + (f" — boundary {res['band_dual']}, ask on {res['ask_band']}" if res.get("band_dual") else ""))
    w(f"- **Liquidity:** {res.get('liquidity')} · **Confidence:** {res.get('confidence')}")
    for c in res.get("confidence_reasons", []):
        w(f"  - {c}")
    if res.get("capacity_cr"):
        w(f"- **Indicative 5-year gift capacity [PROPOSED]:** ₹{res['capacity_cr']} Cr")
    if run["status"] == "approved" and run.get("decided_at"):
        w(f"- **Decision:** approved by {run['decided_by']} on {run['decided_at']:%Y-%m-%d}"
          + (f" — {run['decision_note']}" if run["decision_note"] else ""))
    w("\n## 6. Asset signals (not banded)")
    sig = [n for n in res.get("nodes", []) if n.get("group") == "signals"]
    w("\n".join(f"- {n['label']}: {n['display'] or ''}" for n in sig) or "- None recorded.")
    w("\n## 7. Red flags and gaps")
    for f in res.get("flags", []):
        w(f"- **{f['severity'].replace('_', ' ')}:** {f['text']}")
    if not res.get("flags"):
        w("- None.")
    w("\n## 8. Assumptions — rules outside the approved SOP that moved the figure")
    w("\n".join(f"- `{r}` [PROPOSED]" for r in res.get("proposed_rules_used", [])) or "- None.")
    w("\n".join(f"- `{r}` [SOP-GAP] — awaiting Head of Donor Relations ruling" for r in res.get("sop_gap_rules_used", [])))
    w("\n## 9. Sources checked")
    w("| Source | Result | Detail |")
    w("|---|---|---|")
    for j in jobs:
        s = BY_ID.get(j["source"])
        w(f"| {s.label if s else j['source']} | {STATE_WORDS.get(j['state'], j['state'])}"
          f"{' (reused from v' + str(j['reused_from_run']) + ')' if j.get('reused_from_run') else ''} | "
          f"{(j['detail'] or j['last_error'] or '').replace('|', '/')[:200]} |")
    if log:        # left out of the PDF, which is for reading
        w("\n## 10. Research activity log")
    for e in log:
        d = {k: v for k, v in (e["detail"] or {}).items() if v not in (None, "", [], {})}
        w(f"- {e['at']:%Y-%m-%d %H:%M} · {e['actor']} · {e['action']}" + (f" · {json.dumps(d, default=str)[:200]}" if d else ""))
    w(f"\n## {11 if log else 10}. Worksheet row")
    row = [p["full_name"], str(p.get("grad_year") or ""), p.get("department") or "", p.get("current_title") or "",
           p.get("current_company") or "", str(res.get("net_worth_cr") or ""), str(res.get("band") or ""),
           str(res.get("liquidity") or ""), str(res.get("confidence") or ""), filename(p, run)]
    w("```\n" + "\t".join(row) + "\n```")
    return filename(p, run), "\n".join(L) + "\n"
