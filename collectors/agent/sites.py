"""The sites that need a login: where to check it, and which hosts their Claude session may open.

A site that changes its address is a one-line change here. SITES_FILE (JSON, same shape) replaces this table; the
test site uses it."""
from __future__ import annotations

import json
import os

# PitchBook signs in at Morningstar: that host is listed so a sign-out is recognised as one.
SITES: dict[str, dict] = {
    "linkedin": {"home": "https://www.linkedin.com/feed/", "hosts": ["linkedin.com"]},
    "live_alumni": {"home": "https://app.livealumni.com/", "hosts": ["livealumni.com"]},
    "pitchbook": {"home": "https://my.pitchbook.com/", "hosts": ["pitchbook.com", "login-prod.morningstar.com"]},
    "tracxn": {"home": "https://platform.tracxn.com/a/dashboard", "hosts": ["tracxn.com"]},
    "tofler": {"home": "https://www.tofler.in/", "hosts": ["tofler.in"]},
}
if os.environ.get("SITES_FILE"):
    with open(os.environ["SITES_FILE"]) as f:
        SITES = json.load(f)

# Public-web sessions keep away from the logged-in sites (each has its own session) and from account pages.
OFF_LIMITS = [h for s in SITES.values() for h in s["hosts"]] + ["claude.ai", "claude.com", "anthropic.com",
                                                                "accounts.google.com", "login.microsoftonline.com"]


def on_host(host: str, allowed: list[str]) -> bool:
    host = host.lower().rstrip(".")
    return any(host == h or host.endswith("." + h) for h in allowed)
