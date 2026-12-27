"""The agent container's service: asks the hub for work, runs Claude on it, and serves the sign-in windows.

Two ports: 8000 for the hub (shared secret, never published) and 8080 for the sign-in windows (a signed cookie that
the hub sets for the workspace's owner only)."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import secrets
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import pages, prompts
from .sites import SITES
from .workspace import CLAUDE, Workspace, remove_work

log = logging.getLogger("agent")
HUB = os.environ.get("HUB_URL", "http://hub:8000").rstrip("/")
TOKEN = os.environ.get("HUB_COLLECTOR_TOKEN", "")
SECRET = os.environ.get("COLLECTOR_SHARED_SECRET", "")
MODEL = os.environ.get("AGENT_MODEL", "sonnet")
READ_MODEL = os.environ.get("AGENT_READING_MODEL", "sonnet")
EFFORT = os.environ.get("AGENT_EFFORT", "medium")
SESSIONS = int(os.environ.get("AGENT_MAX_SESSIONS", "5"))
PER_USER = int(os.environ.get("AGENT_MAX_SESSIONS_PER_USER", "5"))
SESSION_SECONDS = int(os.environ.get("AGENT_SESSION_MINUTES", "20")) * 60
TELL_EVERY = 2                                      # seconds between progress reports of one session
POLL = float(os.environ.get("AGENT_POLL_SECONDS", "5"))
CHECK_EVERY = int(os.environ.get("LOGIN_CHECK_MINUTES", "60")) * 60
LIMIT_WAIT = int(os.environ.get("CLAUDE_LIMIT_RETRY_MINUTES", "30")) * 60

spaces: dict[int, Workspace] = {}
running: set[asyncio.Task] = set()
busy: set[tuple[int, str]] = set()                  # (slot, group) in progress
services: list[str] = list(SITES)
states: dict[tuple[int, str], str] = {}             # last reported login state
next_check: dict[int, float] = {}
confirm_after: dict[tuple[int, str], float] = {}
checks: dict[tuple[int, int], asyncio.Task] = {}      # (slot, job) human checks being watched
hub = httpx.AsyncClient(base_url=HUB, headers={"Authorization": f"Bearer {TOKEN}"}, timeout=60)


def space(slot: int, email: str) -> Workspace:
    w = spaces.get(slot)
    if w is None:
        w = spaces[slot] = Workspace(slot, email)
        for old in (w.home / "work").glob("*"):       # left by sessions that a restart cut off
            remove_work(w, old.name)
    if w.user_email != email:
        raise HTTPException(409, "That workspace belongs to someone else")
    return w


async def report_login(w: Workspace, service: str, state: str, detail: str | None = None) -> None:
    states[(w.slot, service)] = state
    r = await hub.post("/api/collect/agent/login", json={"user_email": w.user_email, "service": service, "state": state,
                                                         "detail": detail})
    r.raise_for_status()


async def check_one(w: Workspace, service: str) -> None:
    async with w.checking:                          # one at a time, so an older answer never replaces a newer one
        state, detail = await w.check_site(service)
        if state == "unknown" and states.get((w.slot, service)) == "ok":
            return                                  # one slow page does not undo a login that worked
        await report_login(w, service, state, detail)


async def check_logins(w: Workspace, automatic: bool = False) -> None:
    """Each site is checked in a tab of its own. The automatic check keeps those tabs away from someone who has
    their sign-in window open: a tab that pops up could catch what they are typing."""
    for s in [CLAUDE, *services]:
        if automatic and s != CLAUDE and w.window_until > time.time():
            return
        try:
            if s == CLAUDE:
                if w.limited_until > time.time():
                    continue
                ok = await w.claude_signed_in()
                await report_login(w, s, "ok" if ok else "needs_login", None if ok else "Signed out")
            elif s in SITES and (w.slot, s) not in busy:
                await check_one(w, s)
        except Exception as e:  # noqa: BLE001 — a site that is down says nothing about the login
            log.warning("login check %s/%s: %s", w.slot, s, type(e).__name__)


async def claude_unavailable(w: Workspace, kind: str, detail: str) -> None:
    if kind == "limited":
        w.limited_until = time.time() + LIMIT_WAIT
    await report_login(w, CLAUDE, kind, detail[:300])


# ------------------------------------------------------------------ one Claude session

def job_token(j: dict) -> str:
    return hmac.new(TOKEN.encode(), f"{'lookup' if j['api'] == 'lookups' else 'job'}:{j['job_id']}".encode(), hashlib.sha256).hexdigest()


async def post_job(j: dict, what: str, body: dict) -> None:
    if what == "state" and j.get("attempt") is not None:
        body = {**body, "attempt": j["attempt"]}   # the hub refuses it if the source has been started again since
    r = await hub.post(f"/api/collect/{j['api']}/{j['job_id']}/{what}", json=body)
    if r.status_code == 409:                      # switched off, pasted or given up meanwhile
        log.info("%s %s: %s", j["api"], j["job_id"], r.json().get("detail"))
        return
    r.raise_for_status()


async def run_session(s: dict) -> None:
    w = space(s["slot"], s["user_email"])
    name = f"agent-ws{w.slot}"
    lookup = s.get("kind") == "lookup"          # one missing detail that a researcher asked for
    if lookup:
        s["jobs"] = [{"job_id": s["job_id"], "source": s["source"], "label": s["label"], "login": None, "always_required": True}]
    for j in s["jobs"]:
        j["api"] = "lookups" if lookup else "jobs"
    jobs = {j["source"]: j for j in s["jobs"]}
    work = f"{s['run_id']}-{s['group']}-{secrets.token_hex(3)}"     # its own: an earlier session may not be quite gone
    logins = {j["login"] for j in s["jobs"] if j["login"]}
    web = not logins
    searches: list[dict] = []
    asked: dict[str, str] = {}
    steps: list[dict] = []                      # what the researcher sees Claude do
    opened: dict[str, dict] = {}
    sent: dict[str, dict] = {}                  # the outcomes the hub already has; Claude may still correct one
    news, over = asyncio.Event(), asyncio.Event()
    outcome = w.home / "work" / work / "outcome.json"
    outcomes = lambda: json.loads(outcome.read_text()) if outcome.exists() else {}  # noqa: E731

    def note_step(b: dict) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        kind, name_ = b.get("type"), str(b.get("name", ""))
        if kind == "tool_use" and name_ == "WebSearch":
            steps.append({"kind": "search", "text": str((b.get("input") or {}).get("query", ""))[:400], "at": now})
        elif kind == "tool_use" and name_.startswith("mcp__research__"):
            opened[b["id"]] = {"tool": name_.removeprefix("mcp__research__"), "url": str((b.get("input") or {}).get("url", ""))}
            return
        elif kind == "tool_result" and b.get("tool_use_id") in opened:
            o, text = opened.pop(b["tool_use_id"]), prompts.text_of(b.get("content"))
            if o["tool"] == "save_page":
                last = next((x for x in reversed(steps) if x["kind"] == "page"), None)
                if last is None or not text.startswith("Saved"):
                    return
                last["saved"] = True
            elif o["tool"] in ("open_page", "click", "search_box", "go_back"):
                step = prompts.page_step(text, o["url"])
                if step is None or (steps and steps[-1].get("url") == step["url"]):
                    return
                steps.append({**step, "at": now})
            elif o["tool"] != "finish_source":
                return
        else:
            return
        news.set()

    async def tell() -> None:
        """Send the steps, and each source as Claude finishes it. A problem waits for the end of the session, because it
        may be tried again; so does the last source, because the next stage starts when nothing is running any more."""
        for source, j in jobs.items():
            if source not in sent:
                await post_job(j, "state", {"state": "running", "collector": name, "steps": steps[-60:]})
        for source, out in outcomes().items():
            if source not in jobs or sent.get(source) == out or out["outcome"] == "access_problem" \
                    or (source not in sent and len(sent) >= len(jobs) - 1) \
                    or (out["outcome"] == "not_found" and not out["saved"] and not searches):
                continue
            await finish(w, name, jobs[source], out, {}, searches if web and source not in sent else [])
            sent[source] = out

    async def keep_telling() -> None:
        """Soon after it happens; several quick steps go together."""
        while True:
            await news.wait()
            news.clear()
            last = over.is_set()
            try:
                await tell()
            except (httpx.HTTPError, ValueError):
                log.info("session %s: progress not delivered", work)
            if last:
                return
            try:
                await asyncio.wait_for(over.wait(), TELL_EVERY)
            except asyncio.TimeoutError:
                pass

    async def stop_telling() -> None:
        """Lets a report that is on its way arrive, and sends the last steps."""
        over.set()
        news.set()
        await asyncio.wait([telling])

    def on_event(ev: dict) -> None:
        """Keep Claude's own web searches as proof of what was looked for."""
        for b in (ev.get("message") or {}).get("content") or []:
            if not isinstance(b, dict):
                continue
            note_step(b)
            if b.get("type") == "tool_use" and b.get("name") == "WebSearch":
                asked[b["id"]] = str((b.get("input") or {}).get("query", ""))
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in asked and not b.get("is_error"):
                c = b.get("content")
                searches.append({"query": asked[b["tool_use_id"]], "returned": c if isinstance(c, str) else json.dumps(c)[:8000]})

    async def keep_alive() -> None:
        while True:
            await asyncio.sleep(60)
            for source, j in jobs.items():
                if source in sent:
                    continue
                try:
                    await post_job(j, "state", {"state": "running", "collector": name})
                except httpx.HTTPError:
                    pass
    alive = asyncio.create_task(keep_alive())
    telling = asyncio.create_task(keep_telling())
    try:
        await w.start()
        d = w.home / "work" / work
        remove_work(w, work)
        d.mkdir(mode=0o700)
        hosts = sorted({h for lg in logins for h in SITES[lg]["hosts"]}) or None
        job_file, mcp = d / "job.json", d / "mcp.json"
        job_file.write_text(json.dumps({"hub": HUB, "name": name, "cdp": w.cdp, "hosts": hosts,
                                        "jobs": [{**j, "token": job_token(j)} for j in s["jobs"]]}))
        extra = {k: os.environ[k] for k in ("SITES_FILE", "ALLOW_PRIVATE_HOSTS", "AGENT_MAX_STEPS",
                                            "AGENT_MIN_SECONDS_BETWEEN_PAGES") if k in os.environ}
        mcp.write_text(json.dumps({"mcpServers": {"research": {
            "command": sys.executable, "args": ["/app/agent/tools.py"],
            "env": {"AGENT_JOB_FILE": str(job_file), "AGENT_OUTCOME_FILE": str(outcome), **extra}}}}))
        for f in (d, job_file, mcp):
            os.chown(f, w.unix.pw_uid, w.unix.pw_gid)
            f.chmod(0o700 if f == d else 0o600)
        system, task = (prompts.LOOKUP_SYSTEM, prompts.lookup(s)) if lookup else (prompts.SYSTEM, prompts.task(s, web))
        if lookup:
            await post_job(s["jobs"][0], "state", {"state": "running", "collector": name, "told": f"{task}\n\n\nStanding rules\n\n{system}"})
        res = await w.claude(["--model", MODEL, "--effort", EFFORT, "--tools", "WebSearch" if web else "",
                              "--allowedTools", "mcp__research" + (",WebSearch" if web else ""),
                              "--mcp-config", str(mcp), "--system-prompt", system],
                             task, SESSION_SECONDS, on_event)
        await stop_telling()
        done = outcomes()
        log.info("session %s: %s finished, error=%s, turns=%s", work, len(done), bool(res.get("is_error")), res.get("num_turns"))
        if res.get("unavailable"):
            await claude_unavailable(w, res["unavailable"], str(res.get("result")))
        for source, j in jobs.items():
            if source not in sent or done.get(source, sent[source]) != sent[source]:
                await finish(w, name, j, done.get(source), res, searches if web and source not in sent else [])
                sent[source] = done.get(source) or {}
    except Exception as e:  # noqa: BLE001 — always tell the hub, so nothing is left hanging
        log.exception("session %s failed", work)
        await stop_telling()
        for source, j in jobs.items():
            if source in sent:
                continue
            try:
                await post_job(j, "state", {"state": "failed", "collector": name, "error": f"{type(e).__name__}: {e}"[:300]})
            except httpx.HTTPError:
                pass
    finally:
        alive.cancel()
        telling.cancel()
        remove_work(w, work)


async def finish(w: Workspace, name: str, j: dict, out: dict | None, res: dict, searches: list[dict]) -> None:
    say = {"collector": name}
    if out is None:
        if res.get("unavailable"):
            why = "Claude's usage limit is reached" if res["unavailable"] == "limited" else "Claude is signed out"
            say |= {"state": "needs_login", "blocked_by": CLAUDE, "error": why}
        else:
            say |= {"state": "failed", "error": "The check ended before it finished"
                    + (f": {str(res.get('result'))[:200]}" if res.get("is_error") else "")}
        return await post_job(j, "state", say)
    kind, text = out["outcome"], out["summary"]
    if kind == "not_found" and not out["saved"] and not searches:
        say |= {"state": "failed", "error": "Reported as not found without any search to show for it"}
    elif kind == "access_problem":
        if j["login"] and out["problem"]:                    # signed out, or a check only the person can pass
            detail = "Signed out" if out["problem"] == "login" else "The site is asking for a security check"
            await report_login(w, j["login"], "needs_login", detail)
            say |= {"state": "needs_login", "blocked_by": j["login"], "error": f"{detail}. {text}"}
        elif out.get("check_url"):                           # the researcher passes it in their window: human_check
            say |= {"state": "needs_human", "check_url": out["check_url"], "error": text}
        else:
            say |= {"state": "failed", "error": text}
    else:
        if searches and kind != "not_relevant":
            body = "\n\n".join(f"Search: {q['query']}\n{q['returned']}" for q in searches)
            await post_job(j, "evidence", {"title": f"{len(searches)} web searches made", "body": body[:200000],
                                                     "content_type": "application/x-search", "collector": name})
        say |= {"state": {"found": "done", "not_found": "empty", "not_relevant": "not_applicable"}[kind], "detail": text}
    await post_job(j, "state", say)


# ------------------------------------------------------------------ the loop

def start_task(coro, key: tuple[int, str] | None = None) -> None:
    async def go():
        try:
            await coro
        except Exception:  # noqa: BLE001
            log.exception("task failed")
        finally:
            if key:
                busy.discard(key)
    if key:
        busy.add(key)
    t = asyncio.create_task(go())
    running.add(t)
    t.add_done_callback(running.discard)


async def loop() -> None:
    global services
    while True:
        try:
            sessions = sum(1 for _, g in busy if g != "check")
            r = await hub.post("/api/collect/agent/claim", json={"capacity": SESSIONS - sessions, "per_user": PER_USER, "lookups": True})
            r.raise_for_status()
            d = r.json()
            services = [s for s in d["services"] if s in SITES]
            for s in d["sessions"]:
                start_task(run_session(s), (s["slot"], s["group"]))
            now = time.time()
            for x in d["workspaces"]:
                w = space(x["slot"], x["user_email"])
                if w.limited_until and w.limited_until <= now:           # the limit may have reset: try again
                    w.limited_until = 0
                    next_check[w.slot] = 0
                if next_check.get(w.slot, 0) <= now and (w.slot, "check") not in busy:
                    next_check[w.slot] = w.window_until if w.window_until > now else now + CHECK_EVERY
                    start_task(check_logins(w, automatic=True), (w.slot, "check"))
                elif w.window_until > now and (w.slot, "check") not in busy:
                    start_task(watch_window(w), (w.slot, "check"))
        except Exception as e:  # noqa: BLE001
            log.warning("hub not reachable: %s", type(e).__name__)
        await asyncio.sleep(POLL)


async def watch_window(w: Workspace) -> None:
    """While someone has their sign-in window open, notice each sign-in as it happens."""
    if states.get((w.slot, CLAUDE)) != "ok" and w.login_proc and w.login_proc.returncode is not None:
        if await w.claude_signed_in():
            await report_login(w, CLAUDE, "ok")
    now = time.time()
    for s, looks_in in (await w.glance(services)).items():
        if looks_in != (states.get((w.slot, s)) == "ok") and confirm_after.get((w.slot, s), 0) <= now:
            confirm_after[(w.slot, s)] = now + 30
            await check_one(w, s)


PASSED = """<title>Done</title><body style="font:18px sans-serif;margin:80px;max-width:600px"><h1>Thank you, that worked</h1>
<p>The research is carrying on by itself. You can close this window.</p></body>"""


async def human_check(w: Workspace, job_id: int, url: str, opened: asyncio.Future) -> None:
    """Show a person the page that asks for proof of a person, and tell the hub as soon as the site lets them in.
    Nothing here touches the check: the person passes it, in the browser the research uses."""
    from playwright.async_api import async_playwright
    try:
        await w.start()
        async with async_playwright() as pw:
            b = await pw.chromium.connect_over_cdp(w.cdp)
            ctx = b.contexts[0]
            page = next((p for p in ctx.pages if p.url == "about:blank"), None) or await ctx.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=45000)
            await page.bring_to_front()
            opened.set_result(None)
            clear = 0
            while clear < 2 and w.window_until > time.time() and not page.is_closed():
                await asyncio.sleep(1.5)
                try:
                    ok = await pages.let_in(page)
                except Exception:  # noqa: BLE001 — it is moving to the next page
                    ok = False
                clear = clear + 1 if ok else 0
            if clear < 2:
                return
            r = await hub.post("/api/collect/agent/checked", json={"user_email": w.user_email, "job_id": job_id})
            r.raise_for_status()
            log.info("human check passed: job %s, restarted %s", job_id, r.json()["restarted"])
            await page.goto("about:blank")
            await page.set_content(PASSED)
    except Exception as e:  # noqa: BLE001
        if opened.done():
            raise
        opened.set_exception(e)


# ------------------------------------------------------------------ for the hub (port 8000)

internal = FastAPI(title="agent", docs_url=None, redoc_url=None, openapi_url=None)


class Who(BaseModel):
    slot: int
    user_email: str


class Open(Who):
    service: str


class Check(Who):
    job_id: int
    url: str


class Complete(Who):
    system: str
    prompt: str
    json_schema: dict

    def __init__(self, **kw):
        kw["json_schema"] = kw.pop("schema", kw.get("json_schema"))
        super().__init__(**kw)


@internal.middleware("http")
async def secret(request: Request, call_next):
    from fastapi.responses import JSONResponse
    if request.url.path != "/health" and not (SECRET and hmac.compare_digest(request.headers.get("x-collector-secret", ""), SECRET)):
        return JSONResponse({"detail": "Not allowed"}, 401)
    return await call_next(request)


@internal.get("/health")
async def health():
    return {"ok": True, "sessions": len(busy)}


@internal.post("/open")
async def open_(body: Open):
    w = space(body.slot, body.user_email)
    w.window_until = time.time() + 1800
    try:
        if body.service == CLAUDE:
            if await w.claude_signed_in():
                await w.start()
                await report_login(w, CLAUDE, "ok")
            else:
                await w.claude_login()
        elif body.service in SITES:
            await w.open_site(body.service)
        else:
            raise HTTPException(404, "No such login")
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        log.exception("open %s", body.service)
        raise HTTPException(502, f"The browser could not open that page ({type(e).__name__})") from None
    return {"ok": True}


@internal.post("/human-check")
async def human_check_(body: Check):
    w = space(body.slot, body.user_email)
    try:
        await asyncio.to_thread(pages.check_url, body.url, None)
    except pages.NotAllowed as e:
        raise HTTPException(422, str(e)) from None
    w.window_until = time.time() + 1800
    old = checks.pop((w.slot, body.job_id), None)
    if old:
        old.cancel()
    opened = asyncio.get_running_loop().create_future()
    t = checks[(w.slot, body.job_id)] = asyncio.create_task(human_check(w, body.job_id, body.url, opened))
    t.add_done_callback(lambda t: checks.pop((w.slot, body.job_id), None) if checks.get((w.slot, body.job_id)) is t else None)
    try:
        await opened
    except Exception as e:  # noqa: BLE001
        log.warning("human check %s: %s", body.job_id, type(e).__name__)
        raise HTTPException(502, f"The browser could not open that page ({type(e).__name__})") from None
    return {"ok": True}


@internal.post("/check")
async def check(body: Who):
    await check_logins(space(body.slot, body.user_email))
    return {"ok": True}


@internal.post("/complete")
async def complete(body: Complete):
    """One structured answer from Claude, with no tools: used to read evidence and to answer questions."""
    w = space(body.slot, body.user_email)
    if w.limited_until > time.time():
        return {"unavailable": "limited", "error": "Claude's usage limit is reached; it is tried again automatically"}
    res = await w.claude(["--model", READ_MODEL, "--effort", EFFORT, "--tools", "", "--system-prompt", body.system,
                          "--json-schema", json.dumps(body.json_schema)], body.prompt, 600)
    if res.get("unavailable"):
        if res["unavailable"] == "limited":
            w.limited_until = time.time() + LIMIT_WAIT
        return {"unavailable": res["unavailable"], "error": str(res.get("result"))[:300]}
    if res.get("is_error") or res.get("structured_output") is None:
        return {"error": str(res.get("result") or "Claude gave no usable answer")[:500]}
    return {"output": res["structured_output"]}


# ------------------------------------------------------------------ sign-in windows (port 8080)

window = FastAPI(title="sign-in windows", docs_url=None, redoc_url=None, openapi_url=None)
NOVNC = Path("/usr/share/novnc")


def owner(cookie: str | None, slot: int) -> float:
    """When the cookie for this workspace runs out; 0 if it is not valid."""
    try:
        s, exp, sig = (cookie or "").split("|")
        good = hmac.new(SECRET.encode(), f"workspace|{slot}|{int(exp)}".encode(), hashlib.sha256).hexdigest()
        if SECRET and int(s) == slot and int(exp) > time.time() and hmac.compare_digest(sig, good):
            return float(exp)
    except ValueError:
        pass
    return 0


@window.websocket("/relogin/{slot}/websockify")
async def screen(sock: WebSocket, slot: int):
    exp = owner(sock.cookies.get("hub_relogin"), slot)
    w = spaces.get(slot)
    if not exp or w is None:
        return await sock.close(4403)
    for _ in range(5):                        # a screen that has only just started may not answer the first time
        try:
            reader, writer = await asyncio.open_unix_connection(str(w.vnc))
            hello = await asyncio.wait_for(reader.readexactly(12), 3)
            break
        except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError):
            await asyncio.sleep(0.5)
    else:
        return await sock.close(1011)
    await sock.accept(subprotocol="binary" if "binary" in sock.scope.get("subprotocols", []) else None)
    await sock.send_bytes(hello)

    async def to_screen():
        while True:
            m = await sock.receive()
            if m["type"] == "websocket.disconnect":
                return
            writer.write(m.get("bytes") or (m.get("text") or "").encode())
            await writer.drain()

    async def from_screen():
        while data := await reader.read(65536):
            await sock.send_bytes(data)
    tasks = [asyncio.create_task(to_screen()), asyncio.create_task(from_screen())]
    await asyncio.wait(tasks, timeout=exp - time.time(), return_when=asyncio.FIRST_COMPLETED)
    for t in tasks:
        t.cancel()
    writer.close()
    try:
        await sock.close()
    except RuntimeError:
        pass


@window.get("/relogin/{slot}/{path:path}")
async def files(slot: int, path: str, request: Request):
    if not owner(request.cookies.get("hub_relogin"), slot):
        raise HTTPException(403, "This window has closed or is not yours. Open it again from My logins in the hub.")
    f = (NOVNC / path).resolve()
    if not f.is_relative_to(NOVNC.resolve()) or not f.is_file():
        raise HTTPException(404)
    return FileResponse(f, headers={"Content-Security-Policy": "frame-ancestors 'none'", "Referrer-Policy": "no-referrer"})


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if not SECRET or not TOKEN:
        raise SystemExit("Set COLLECTOR_SHARED_SECRET and HUB_COLLECTOR_TOKEN")
    servers = [uvicorn.Server(uvicorn.Config(a, host="0.0.0.0", port=p, access_log=False))
               for a, p in ((internal, 8000), (window, 8080))]
    poll = asyncio.create_task(loop())
    await asyncio.gather(*(s.serve() for s in servers))
    poll.cancel()
    await asyncio.gather(*(w.stop() for w in spaces.values()))


if __name__ == "__main__":
    asyncio.run(main())
