"""Hand a list of Salesforce corrections to one fixed n8n workflow, which emails the database team.

n8n decides who receives it (n8n/database-update.json); this file cannot choose the address. Nothing is written to Salesforce.

  DATABASE_UPDATE_WEBHOOK_URL   https://<n8n>/webhook/donor-hub-database-update
  SALESFORCE_WEBHOOK_SECRET     the same "Donor Hub webhook key" as the Salesforce workflow
"""
from __future__ import annotations

import os

import httpx


class NotSent(RuntimeError):
    pass


def send(body: dict, transport: httpx.BaseTransport | None = None) -> None:
    url, key = os.environ.get("DATABASE_UPDATE_WEBHOOK_URL", ""), os.environ.get("SALESFORCE_WEBHOOK_SECRET", "")
    if not url.startswith("https://") or not key:
        raise NotSent("Sending to the database team is not set up on this server")
    try:
        with httpx.Client(timeout=60, transport=transport) as c:
            r = c.post(url, json=body, headers={"X-Donor-Hub-Key": key})
    except httpx.ConnectError:
        raise NotSent("Could not reach n8n. Nothing was sent; try again") from None
    except httpx.HTTPError:
        raise NotSent("n8n did not answer. The email may still have gone: check with the database team before "
                      "sending again") from None
    if r.status_code in (401, 403):
        raise NotSent("n8n refused the hub's key. Nothing was sent")
    if r.status_code == 404:
        raise NotSent("The email workflow is not switched on in n8n. Nothing was sent")
    try:
        ok = r.status_code == 200 and r.json().get("sent") is True
    except (ValueError, AttributeError):
        ok = False
    if not ok:
        raise NotSent(f"n8n could not send the email (HTTP {r.status_code}). Check the workflow in n8n, then try again")
