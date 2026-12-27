"""Reading and operating one browser tab. Used by the tools Claude gets (tools.py) and by the login check."""
from __future__ import annotations

import asyncio
import ipaddress
import os
import re
import socket
import time
import uuid
from urllib.parse import urlsplit

from .sites import OFF_LIMITS, on_host

LOGIN_URL = re.compile(r"/(login|signin|sign-in|sign_in|checkpoint|authwall|uas|auth|sso)([/?#]|$)|//(login|auth|sso|accounts)\.", re.I)
CHALLENGE = re.compile(r"captcha|human verification|(verify|confirm|prove)( that)? you('| a)re (a )?human|not a (ro)?bot|"
                       r"unusual (activity|traffic)|are you a robot|security (verification|check)|checking your browser|"
                       r"^just a moment|press (&|and) hold", re.I)
# a plain refusal: there is nothing for a person to pass
REFUSED = re.compile(r"temporarily restricted|access denied", re.I)
# Claude looks things up. It never writes to people, changes an account, buys or signs out.
NEVER_CLICK = re.compile(r"\b(connect|follow|unfollow|message|inmail|send|invite|endorse|react|like|comment|repost|share|post|"
                         r"apply|save lead|save to list|delete|remove|withdraw|buy|purchase|pay|checkout|subscribe|upgrade|"
                         r"start (free )?trial|request (a )?demo|log ?out|sign ?out|settings|download|export)\b", re.I)

READ_JS = r"""
() => {
  const seen = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && s.display !== 'none'; };
  document.querySelectorAll('[data-hub-n]').forEach(e => e.removeAttribute('data-hub-n'));
  // each kind has its own limit, so a long menu cannot crowd out the search boxes below it
  const items = [], left = {input: 60, button: 90, link: 250}; let n = 0;
  const name = e => (e.labels?.[0]?.innerText || e.getAttribute('aria-label') || e.placeholder || e.title ||
                     e.closest('.field')?.querySelector('label')?.innerText || e.name || e.id || '').trim();
  for (const e of document.querySelectorAll('a[href], button, input, textarea, select, [role=button], [role=tab], [role=link]')) {
    if (!seen(e)) continue;
    const input = /^(INPUT|TEXTAREA|SELECT)$/.test(e.tagName) && !/^(button|submit|image|reset)$/.test(e.type);
    const typed = /^(text|search)$/.test(e.type) && e.value ? ` (now: ${e.value})` : '';
    const label = (input ? name(e) + typed : e.innerText || e.value || e.getAttribute('aria-label') || e.title || '')
      .trim().replace(/\s+/g, ' ').slice(0, 90);
    const kind = input ? 'input' : e.tagName === 'A' ? 'link' : 'button';
    if ((!label && !input) || left[kind]-- <= 0) continue;
    e.setAttribute('data-hub-n', ++n);
    items.push({n, kind: input ? 'input:' + (e.type || e.tagName.toLowerCase()) : kind, label,
                href: e.tagName === 'A' ? e.href.slice(0, 200) : undefined});
  }
  return {title: document.title, url: location.href, text: document.body ? document.body.innerText : '', items};
}"""
SIGNED_OUT_JS = r"""
() => {
  const seen = e => { const r = e.getBoundingClientRect(); return r.width > 1 && r.height > 1; };
  if ([...document.querySelectorAll('input[type=password]')].some(seen)) return true;
  return [...document.querySelectorAll('a, button, [role=button]')].some(
    e => seen(e) && /^\s*(log ?in|sign ?in)(\s*\/\s*(sign ?up|register))?\s*$/i.test(e.innerText || ''));
}"""


class NotAllowed(Exception):
    pass


def check_url(url: str, hosts: list[str] | None) -> None:
    """`hosts` = the only sites allowed; None = the public web, minus the logged-in sites and anything internal."""
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise NotAllowed("Only http and https pages can be opened")
    if hosts is not None:
        if not on_host(u.hostname, hosts):
            raise NotAllowed(f"This session may only open {', '.join(hosts)}")
        return
    if on_host(u.hostname, OFF_LIMITS):
        raise NotAllowed("That site is checked separately; use other public pages")
    if os.environ.get("ALLOW_PRIVATE_HOSTS") == "1":     # the test site
        return
    try:
        addrs = {a[4][0] for a in socket.getaddrinfo(u.hostname, None)}
    except socket.gaierror:
        raise NotAllowed("That address does not exist") from None
    if any(not ipaddress.ip_address(a.split("%")[0]).is_global for a in addrs):
        raise NotAllowed("That address is not on the public web")


async def guard(page, hosts: list[str] | None) -> None:
    """Hold every page load in this tab to check_url, including redirects and clicked links."""
    async def handler(route):
        req = route.request
        if req.is_navigation_request() and req.frame == page.main_frame:
            try:
                await asyncio.to_thread(check_url, req.url, hosts)
            except NotAllowed:
                return await route.abort("blockedbyclient")
        await route.continue_()
    await page.route("**/*", handler)


async def settle(page) -> None:
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=20000)
        await page.wait_for_load_state("networkidle", timeout=6000)
    except Exception:  # noqa: BLE001 — busy pages never go idle; what is there is read
        pass


async def scroll_through(page, steps: int = 12) -> None:
    for _ in range(steps):
        more = await page.evaluate("() => { const y = scrollY; scrollBy(0, innerHeight * 0.9); return scrollY > y; }")
        await asyncio.sleep(0.4)
        if not more:
            break
    await page.evaluate("() => scrollTo(0, 0)")


async def access_problem(page) -> str | None:
    """Why this page is not content: 'login', 'challenge' (asks for proof of a person), 'refused', or None."""
    if LOGIN_URL.search(page.url):
        return "login"
    # the check itself is often drawn in a frame, so the title and the widget count too
    title, text, widget = await page.evaluate("""() => [document.title, document.body ? document.body.innerText.slice(0, 3000) : '',
        !!document.querySelector('iframe[src*="challenges.cloudflare.com"], iframe[src*="hcaptcha.com"], iframe[src*="/recaptcha/"][src*="bframe"], '
                                 + 'iframe[src*="captcha-delivery.com"], #challenge-form, #px-captcha, awswaf-captcha')]""")
    if len(text) < 1500:
        if widget and len(text) < 600 or CHALLENGE.search(title) or CHALLENGE.search(text):
            return "challenge"
        if REFUSED.search(text):
            return "refused"
    if await page.evaluate("() => [...document.querySelectorAll('input[type=password]')].some(e => e.getBoundingClientRect().width > 1)"):
        return "login"
    return None


async def background_page(browser):
    """A new tab that does not come to the front, so it never gets in the way of someone signing in."""
    ctx = browser.contexts[0]
    mark = f"about:blank#hub-{uuid.uuid4().hex}"
    cdp = await browser.new_browser_cdp_session()
    try:
        async with ctx.expect_page(lambda p: p.url == mark, timeout=15000) as got:
            await cdp.send("Target.createTarget", {"url": mark, "background": True})
        return await got.value
    finally:
        await cdp.detach()


async def reading(page) -> tuple[bool, str] | None:
    """(signed in?, why) for the page as it is now. None while it is loading, redirecting or nearly empty: no sign-in
    form on a half-loaded page proves nothing."""
    why = await access_problem(page)
    if why in ("challenge", "refused"):
        return False, "The site is asking for a security check"
    if why or await page.evaluate(SIGNED_OUT_JS):
        return False, "Signed out"
    ready = await page.evaluate("() => document.readyState === 'complete' && (document.body?.innerText || '').trim().length >= 80")
    return (True, "Signed in") if ready else None


async def let_in(page) -> bool:
    """The human check is gone and the site's own page is there. Public pages often carry a "Log in" link, so being
    signed out says nothing here."""
    ready = await page.evaluate("() => document.readyState === 'complete' && (document.body?.innerText || '').trim().length >= 80")
    return ready and await access_problem(page) not in ("challenge", "refused")


async def signed_in(page, home: str, wait: float = 25) -> tuple[bool | None, str]:
    """Open a site's members-only page and say whether this browser is signed in there. The answer has to hold for
    two readings of the same address; (None, ...) if it never settles."""
    resp = await page.goto(home, wait_until="domcontentloaded", timeout=45000)
    await settle(page)
    if resp and resp.status >= 500:
        raise RuntimeError(f"The site answered with an error ({resp.status})")
    last, end = None, time.monotonic() + wait
    while time.monotonic() < end:
        try:
            r = await reading(page)
        except Exception:  # noqa: BLE001 — the page moved on while it was being read
            r = None
        now = r and (r, page.url)
        if now and now == last:
            return r
        last = now
        await asyncio.sleep(2)
    return None, "Could not tell whether you are signed in"
