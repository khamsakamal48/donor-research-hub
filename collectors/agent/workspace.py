"""One researcher's private workspace: a screen, a browser and a Claude sign-in that nobody else's work can use.

Each workspace runs as its own Linux user, so one person's profile cannot be read from another's."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import pwd
import re
import shutil
import signal
from pathlib import Path

import httpx

from . import pages
from .sites import SITES, on_host

log = logging.getLogger("agent.workspace")
PROFILES = Path(os.environ.get("PROFILES_DIR", "/profiles"))
RUN = Path("/run/workspaces")
CLAUDE = "claude"
TEST_API = os.environ.get("TEST_ANTHROPIC_BASE_URL")      # tests only: a stand-in for Claude
LIMIT = re.compile(r"usage limit|limit reached|hit your .{0,40}limit|out of .{0,20}usage|rate.?limit", re.I)
SIGNED_OUT = re.compile(r"not logged in|log ?in expired|login (has )?(expired|reached)|run /login|invalid authentication|"
                        r"authentication_error|oauth token|\b401\b", re.I)


class Workspace:
    def __init__(self, slot: int, user_email: str):
        self.slot, self.user_email = slot, user_email
        self.unix = pwd.getpwnam(f"ws{slot}")
        self.home = PROFILES / f"ws{slot}"
        self.cdp = f"http://127.0.0.1:{9220 + slot}"
        self.vnc = RUN / f"ws{slot}" / "vnc.sock"
        self.procs: dict[str, asyncio.subprocess.Process] = {}
        self.login_proc: asyncio.subprocess.Process | None = None
        self.lock = asyncio.Lock()
        self.checking = asyncio.Lock()
        self.window_until = 0.0
        self.limited_until = 0.0
        self.glanced: dict = {}

    # ------------------------------------------------------------ processes
    def env(self) -> dict[str, str]:
        """A clean environment: none of the service's own secrets."""
        e = {"PATH": os.environ["PATH"], "HOME": str(self.home / "home"), "USER": self.unix.pw_name, "LANG": "C.UTF-8",
             "DISPLAY": f":{self.slot}", "TZ": os.environ.get("TZ", "Asia/Kolkata"),
             "CLAUDE_CONFIG_DIR": str(self.home / "claude"), "DISABLE_AUTOUPDATER": "1",
             "PLAYWRIGHT_BROWSERS_PATH": os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/ms-playwright"),
             "BROWSER": "/app/agent/open-in-workspace", "WORKSPACE_CDP": self.cdp, "MCP_TOOL_TIMEOUT": "180000",
             "CLAUDE_CODE_MAX_RETRIES": "4"}       # say so within a minute instead of waiting; the hub retries
        if TEST_API:
            e |= {"ANTHROPIC_BASE_URL": TEST_API, "ANTHROPIC_API_KEY": "test"}
        return e

    async def spawn(self, *cmd: str, **kw) -> asyncio.subprocess.Process:
        kw.setdefault("stdout", asyncio.subprocess.DEVNULL)
        kw.setdefault("stderr", asyncio.subprocess.DEVNULL)
        kw.setdefault("stdin", asyncio.subprocess.DEVNULL)
        return await asyncio.create_subprocess_exec(*cmd, env=self.env() | kw.pop("extra_env", {}), cwd=str(self.home / "home"),
                                                    user=self.unix.pw_uid, group=self.unix.pw_gid, extra_groups=[],
                                                    start_new_session=True, umask=0o077, **kw)

    def _dirs(self) -> None:
        RUN.mkdir(mode=0o755, exist_ok=True)
        for d in (self.home, self.home / "home", self.home / "chrome", self.home / "claude", self.home / "work", self.vnc.parent):
            d.mkdir(parents=True, exist_ok=True)
            os.chown(d, self.unix.pw_uid, self.unix.pw_gid)
            d.chmod(0o700)

    def _alive(self, name: str) -> bool:
        p = self.procs.get(name)
        return p is not None and p.returncode is None

    async def start(self) -> None:
        """Bring up whatever is not running. The browser keeps its sessions across restarts."""
        async with self.lock:
            self._dirs()
            if not self._alive("screen"):
                for f in (f"/tmp/.X{self.slot}-lock", f"/tmp/.X11-unix/X{self.slot}"):
                    Path(f).unlink(missing_ok=True)
                self.procs["screen"] = await self.spawn("Xvfb", f":{self.slot}", "-screen", "0", "1366x860x24", "-nolisten", "tcp")
                for _ in range(50):
                    if Path(f"/tmp/.X11-unix/X{self.slot}").exists():
                        break
                    await asyncio.sleep(0.1)
                self.procs["wm"] = await self.spawn("openbox")
            if not self._alive("vnc"):
                self.vnc.unlink(missing_ok=True)
                self.procs["vnc"] = await self.spawn("x11vnc", "-display", f":{self.slot}", "-rfbport", "0", "-unixsock",
                                                     str(self.vnc), "-forever", "-shared", "-nopw", "-quiet", "-noxdamage")
            if not self._alive("browser"):
                for f in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
                    (self.home / "chrome" / f).unlink(missing_ok=True)
                self.procs["browser"] = await self.spawn(
                    os.environ["CHROME_BIN"], f"--user-data-dir={self.home / 'chrome'}",
                    f"--remote-debugging-port={9220 + self.slot}", "--remote-debugging-address=127.0.0.1", "--no-first-run",
                    "--no-default-browser-check", "--password-store=basic", "--start-maximized", "--lang=en-IN",
                    "--hide-crash-restore-bubble", *(["--no-sandbox"] if os.environ.get("CHROME_NO_SANDBOX") == "1" else []),
                    "about:blank")
            for _ in range(80):
                if await self.browser_up():
                    return
                await asyncio.sleep(0.25)
            raise RuntimeError("The browser did not start")

    async def browser_up(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=2) as c:
                return (await c.get(f"{self.cdp}/json/version")).status_code == 200
        except httpx.HTTPError:
            return False

    async def stop(self) -> None:
        """Close the browser politely, so it writes its sessions to disk."""
        for name in ("browser", "vnc", "wm", "screen"):
            p = self.procs.get(name)
            if p and p.returncode is None:
                p.send_signal(signal.SIGTERM)
                try:
                    await asyncio.wait_for(p.wait(), 8)
                except asyncio.TimeoutError:
                    p.kill()

    # ------------------------------------------------------------ logins
    async def _with_browser(self, fn):
        from playwright.async_api import async_playwright
        await self.start()
        async with async_playwright() as pw:
            b = await pw.chromium.connect_over_cdp(self.cdp)
            return await fn(b)

    async def open_site(self, service: str) -> None:
        site = SITES[service]

        async def go(b):
            ctx = b.contexts[0]
            page = next((p for p in ctx.pages if on_host(httpx.URL(p.url).host, site["hosts"])), None) or \
                next((p for p in ctx.pages if p.url == "about:blank"), None) or await ctx.new_page()
            await page.goto(site["home"], wait_until="domcontentloaded", timeout=45000)
            await page.bring_to_front()
        await self._with_browser(go)

    async def check_site(self, service: str) -> tuple[str, str]:
        """(state, detail). Raises if the site could not be reached, which says nothing about the login."""
        async def go(b):
            page = await pages.background_page(b)
            try:
                return await pages.signed_in(page, SITES[service]["home"])
            finally:
                await page.close()
        ok, detail = await self._with_browser(go)
        return {True: "ok", False: "needs_login", None: "unknown"}[ok], detail

    async def glance(self, services: list[str]) -> dict[str, bool]:
        """What the tabs the person has open suggest, for sites that read the same as at the last glance. Touches
        nothing, and is only a hint: check_site decides."""
        async def go(b):
            seen, out = {}, {}
            for s in services:
                for p in b.contexts[0].pages:
                    if not on_host(httpx.URL(p.url).host, SITES[s]["hosts"]):
                        continue
                    try:
                        r = await pages.reading(p)
                    except Exception:  # noqa: BLE001 — it is moving to another page
                        continue
                    if r:
                        seen[(s, p.url, r[0])] = True
                        if (s, p.url, r[0]) in self.glanced:
                            out[s] = out.get(s, False) or r[0]
            self.glanced = seen
            return out
        return await self._with_browser(go)

    async def claude_signed_in(self) -> bool:
        self._dirs()
        p = await self.spawn("claude", "auth", "status", "--json", stdout=asyncio.subprocess.PIPE)
        out, _ = await asyncio.wait_for(p.communicate(), 60)
        try:
            d = json.loads(out)
        except ValueError:
            return False
        return bool(d.get("loggedIn")) and (bool(TEST_API) or d.get("authMethod") == "claude.ai")

    async def claude_login(self) -> None:
        """Claude Code's own sign-in: it opens Anthropic's page in this browser, and the person signs in there."""
        await self.start()
        if self.login_proc and self.login_proc.returncode is None:
            os.killpg(self.login_proc.pid, signal.SIGTERM)
            await self.login_proc.wait()
        self.login_proc = await self.spawn("script", "-qec", "claude auth login --claudeai", "/dev/null",
                                           stdin=asyncio.subprocess.PIPE)

    # ------------------------------------------------------------ Claude
    async def claude(self, args: list[str], prompt: str, timeout: float, on_event=None) -> dict:
        """Run Claude Code once, without its built-in tools unless named. Returns its final result event."""
        self._dirs()
        p = await self.spawn("claude", "-p", "--output-format", "stream-json", "--verbose", "--no-session-persistence",
                             "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands", *args,
                             stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                             limit=64 * 1024 * 1024)
        result: dict = {}
        err = bytearray()

        async def read_out():
            nonlocal result
            async for line in p.stdout:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if ev.get("type") == "result":
                    result = ev
                elif on_event:
                    on_event(ev)

        async def read_err():
            async for line in p.stderr:
                err.extend(line[:2000])
        try:
            p.stdin.write(prompt.encode())
            await p.stdin.drain()
            p.stdin.close()
            await asyncio.wait_for(asyncio.gather(read_out(), read_err(), p.wait()), timeout)
        except asyncio.TimeoutError:
            result = {"is_error": True, "result": "Claude took too long and was stopped", "timed_out": True}
        except (BrokenPipeError, ConnectionResetError):
            await p.wait()
        finally:
            if p.returncode is None:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        if not result:
            result = {"is_error": True, "result": err.decode(errors="replace")[-500:] or f"Claude stopped (exit {p.returncode})"}
        if result.get("is_error"):
            text = str(result.get("result") or result.get("errors") or "")
            result["unavailable"] = "limited" if LIMIT.search(text) else "needs_login" if SIGNED_OUT.search(text) else None
        return result


def remove_work(ws: Workspace, name: str) -> None:
    shutil.rmtree(ws.home / "work" / name, ignore_errors=True)
