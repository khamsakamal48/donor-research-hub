"""collector-web: Salesforce (through n8n), exchange rates and other look-ups that need nobody's login.

The hub posts a job to POST /collect. The collector searches, fetches the pages, and posts each page's
text to the hub as evidence, then the job's final state. It never interprets what it fetched — that is
the extraction step's job — so a rerun on the same pages gives the same evidence.

Search provider (SEARCH_PROVIDER): "brave" (BRAVE_API_KEY), "google" (GOOGLE_CSE_KEY + GOOGLE_CSE_ID) or
"claude" (Claude's web search tool, ANTHROPIC_API_KEY). Results are capped at MAX_PAGES per query.
"""
from __future__ import annotations

import io
import logging
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote_plus

import httpx
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import Job, Reporter  # noqa: E402
import database_update  # noqa: E402
import salesforce as sfdc  # noqa: E402

log = logging.getLogger("collector-web")
app = FastAPI(title="collector-web")
NAME = os.environ.get("COLLECTOR_NAME", "collector-web")
PROVIDER = os.environ.get("SEARCH_PROVIDER", "brave")
MAX_PAGES = int(os.environ.get("MAX_PAGES", "5"))
SHARED_SECRET = os.environ.get("COLLECTOR_SHARED_SECRET", "")
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
http = httpx.Client(headers={"User-Agent": UA}, timeout=45, follow_redirects=True)


class Empty(Exception):
    pass


# ------------------------------------------------------------------ search providers

def search(q: str, n: int = MAX_PAGES) -> list[dict]:
    if PROVIDER == "brave":
        r = http.get("https://api.search.brave.com/res/v1/web/search", params={"q": q, "count": n},
                     headers={"X-Subscription-Token": os.environ["BRAVE_API_KEY"], "Accept": "application/json"})
        r.raise_for_status()
        return [{"url": x["url"], "title": x.get("title")} for x in r.json().get("web", {}).get("results", [])][:n]
    if PROVIDER == "google":
        r = http.get("https://www.googleapis.com/customsearch/v1",
                     params={"key": os.environ["GOOGLE_CSE_KEY"], "cx": os.environ["GOOGLE_CSE_ID"], "q": q, "num": n})
        r.raise_for_status()
        return [{"url": x["link"], "title": x.get("title")} for x in r.json().get("items", [])][:n]
    if PROVIDER == "claude":
        import anthropic
        resp = anthropic.Anthropic().messages.create(
            model=os.environ.get("HUB_CLAUDE_MODEL", "claude-opus-5-5"), max_tokens=4000,
            output_config={"effort": "low"},
            tools=[{"type": "web_search_20260318", "name": "web_search", "max_uses": 2}],
            messages=[{"role": "user", "content": f"Search the web for: {q}\nReply only with 'done'."}])
        out = []
        for b in resp.content:
            if b.type == "web_search_tool_result" and isinstance(b.content, list):
                out += [{"url": x.url, "title": x.title} for x in b.content if getattr(x, "type", "") == "web_search_result"]
        return out[:n]
    raise RuntimeError(f"Unknown SEARCH_PROVIDER {PROVIDER!r}")


def page_text(url: str) -> tuple[str, str | None, bytes | None]:
    """(text, content_type, original file for PDFs)."""
    r = http.get(url)
    r.raise_for_status()
    ct = r.headers.get("content-type", "").split(";")[0]
    if "pdf" in ct or url.lower().endswith(".pdf"):
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(r.content))
        text = "\n".join((p.extract_text() or "") for p in reader.pages)
        return text, "application/pdf", r.content
    import trafilatura
    text = trafilatura.extract(r.text, include_tables=True, include_comments=False) or ""
    return text, "text/html", None


def fetch_results(rep: Reporter, results: list[dict], must_mention: list[str] | None = None) -> None:
    seen = set()
    for res in results:
        if res["url"] in seen:
            continue
        seen.add(res["url"])
        try:
            text, ct, file = page_text(res["url"])
        except Exception as e:  # noqa: BLE001 — a dead link is not a failed source
            log.info("skip %s: %s", res["url"], e)
            continue
        if not text.strip():
            continue
        if must_mention and not any(m.lower() in text.lower() for m in must_mention if m):
            continue
        rep.evidence(url=res["url"], title=res.get("title"), body=text, content_type=ct, file=file)
        time.sleep(1)


# ------------------------------------------------------------------ sources

def _surname(p) -> str:
    return p.full_name.split()[-1]


def news(job: Job, rep: Reporter):
    p = job.person
    qs = [f'"{p.full_name}" "IIT Bombay"']
    if p.current_company:
        qs.append(f'"{p.full_name}" "{p.current_company}"')
    qs.append(f'"{p.full_name}" (founder OR investor OR philanthropy OR donation OR board)')
    for q in qs:
        fetch_results(rep, search(q), must_mention=[_surname(p)])


def hurun(job: Job, rep: Reporter):
    p = job.person
    fetch_results(rep, search(f'"{p.full_name}" Hurun rich list net worth'), must_mention=[p.full_name])


def sec_edgar(job: Job, rep: Reporter):
    p = job.person
    r = http.get("https://efts.sec.gov/LATEST/search-index", params={"q": f'"{p.full_name}"', "forms": "DEF 14A,4,10-K"},
                 headers={"User-Agent": os.environ.get("SEC_USER_AGENT", "IITB Donor Research research@iitb.ac.in")})
    if r.status_code != 200:
        raise RuntimeError(f"EDGAR full-text search returned HTTP {r.status_code}")
    hits = r.json().get("hits", {}).get("hits", [])
    if not hits:
        raise Empty("No EDGAR filings mention the name")
    rep.evidence(url=str(r.url), title="EDGAR full-text search", payload={"hits": [h.get("_source") for h in hits[:20]]},
                 content_type="application/json")


def india_filings(job: Job, rep: Reporter):
    p = job.person
    if not p.current_company:
        raise Empty("No current employer to search annual reports for")
    fetch_results(rep, search(f'"{p.current_company}" annual report "Rule 5(2)" remuneration "{_surname(p)}"', 3),
                  must_mention=[_surname(p)])


def shareholdings(job: Job, rep: Reporter):
    p = job.person
    fetch_results(rep, search(f'"{p.full_name}" shareholding (site:trendlyne.com OR site:screener.in)', 3),
                  must_mention=[p.full_name])


def comp_benchmarks(job: Job, rep: Reporter):
    p = job.person
    if not (p.current_company and p.current_title):
        raise Empty("No current title / employer to benchmark")
    fetch_results(rep, search(f'{p.current_company} "{p.current_title}" salary (site:levels.fyi OR site:ambitionbox.com '
                              f'OR site:glassdoor.com)', 3))


def firm_website(job: Job, rep: Reporter):
    p = job.person
    fetch_results(rep, search(f'"{p.full_name}" {p.current_company or ""} partner profile', 3), must_mention=[p.full_name])


def myneta(job: Job, rep: Reporter):
    p = job.person
    url = f"https://myneta.info/search_myneta.php?q={quote_plus(p.full_name)}"
    text, ct, _ = page_text(url)
    if not re.search(re.escape(_surname(p)), text, re.I):
        raise Empty("No candidate with this name")
    rep.evidence(url=url, title="MyNeta search", body=text, content_type=ct)


def property_(job: Job, rep: Reporter):
    raise Empty("Zapkey needs a manual search; paste any registration found")


def fx_rates(job: Job, rep: Reporter):
    """Today's reference rates to INR (ECB via frankfurter.dev). Snapshotted with the run, so reruns reuse them."""
    out = {}
    for cur in ("USD", "GBP", "EUR", "SGD", "CHF", "HKD", "JPY", "CAD", "AUD"):
        r = http.get("https://api.frankfurter.dev/v1/latest", params={"base": cur, "symbols": "INR"})
        if r.status_code == 200:
            out[cur] = r.json()
    if "USD" not in out:
        raise RuntimeError("FX reference rates unavailable (USD missing)")
    body = "\n".join(f"1 {c} = {v['rates']['INR']} INR (ECB reference rate, {v['date']})" for c, v in out.items())
    rep.evidence(url="https://api.frankfurter.dev/v1/latest", title="FX reference rates to INR", body=body,
                 payload=out, content_type="application/json")


def salesforce(job: Job, rep: Reporter):
    got = sfdc.read(job.person)
    record = got["record"]
    rep.evidence(url=got["url"], title="Salesforce record", payload=record, content_type="application/json")
    how = f"Record found by {record['matched_by']}"
    rep.finish = {"detail": how + "".join(f". Check: {d}" for d in record["to_check"]) if record.get("to_check") else how,
                  "salesforce_account_id": got["id"]}


HANDLERS = {"salesforce": salesforce, "news": news, "hurun": hurun, "sec_edgar": sec_edgar, "india_filings": india_filings,
            "shareholdings": shareholdings, "comp_benchmarks": comp_benchmarks, "firm_website": firm_website,
            "myneta": myneta, "property": property_, "fx_rates": fx_rates}


def run(job: Job) -> None:
    rep = Reporter(job, NAME)
    try:
        rep.state("running", detail=f"{NAME} started (attempt {job.attempt + 1})")
        HANDLERS[job.source](job, rep)
        if rep.n:
            rep.state("done", **({"detail": f"{rep.n} page(s) captured"} | rep.finish))
        else:
            rep.state("empty", detail="Searched; nothing about this person was found")
    except (Empty, sfdc.NotThere) as e:
        rep.state("empty", detail=str(e))
    except sfdc.SalesforceError as e:
        log.error("job %s: %s", job.job_id, e)
        rep.state("failed", error=str(e)[:500], retryable=e.retryable)
    except Exception as e:  # noqa: BLE001
        log.exception("job %s failed", job.job_id)
        rep.state("failed", error=f"{type(e).__name__}: {e}"[:500])
    finally:
        rep.close()


@app.post("/collect")
def collect(job: Job, bg: BackgroundTasks, x_collector_secret: str | None = Header(None)):
    if SHARED_SECRET and x_collector_secret != SHARED_SECRET:
        raise HTTPException(401)
    if job.source not in HANDLERS:
        raise HTTPException(422, f"collector-web does not handle {job.source}")
    bg.add_task(run, job)
    return {"accepted": True, "job_id": job.job_id}


@app.post("/database-update")
def send_database_update(body: dict, x_collector_secret: str | None = Header(None)):
    """Corrections a researcher chose to send to the database team. Answers only once n8n confirmed the email."""
    if not SHARED_SECRET or x_collector_secret != SHARED_SECRET:
        raise HTTPException(401)
    try:
        database_update.send(body)
    except database_update.NotSent as e:
        raise HTTPException(502, str(e)) from None
    return {"sent": True}


@app.get("/health")
def health():
    return {"ok": True, "provider": PROVIDER, "sources": sorted(HANDLERS), "salesforce_configured": sfdc.configured()}
