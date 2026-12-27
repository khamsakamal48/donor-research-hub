"""Shared by the web and browser collectors: the job shape the hub sends, and posting results to the hub."""
from __future__ import annotations

import base64
import os
from datetime import datetime, timezone

import httpx
from pydantic import BaseModel

TOKEN = os.environ.get("HUB_COLLECTOR_TOKEN", "")


class Person(BaseModel):
    id: int
    full_name: str
    salesforce_account_id: str | None = None
    re_lookup_id: str | None = None
    linkedin_url: str | None = None
    grad_year: int | None = None
    department: str | None = None
    current_title: str | None = None
    current_company: str | None = None
    city: str | None = None
    country: str | None = None


class Job(BaseModel):
    job_id: int
    run_id: int
    source: str
    collector: str
    browser_account: str | None = None
    attempt: int = 0
    person: Person
    hints: dict = {}
    callback: dict


class Reporter:
    """Posts evidence and the final state back to the hub for one job."""

    def __init__(self, job: Job, collector_name: str):
        self.base = job.callback["base"].rstrip("/")
        self.name = collector_name
        self.n = 0
        self.finish: dict = {}             # what else to say with "done"
        self.http = httpx.Client(headers={"Authorization": f"Bearer {TOKEN}"}, timeout=120)

    def state(self, state: str, detail: str | None = None, error: str | None = None, **more) -> None:
        self.http.post(f"{self.base}/state", json={"state": state, "detail": detail, "error": error,
                                                   "collector": self.name, **more}).raise_for_status()

    def evidence(self, *, url: str | None, title: str | None, body: str | None = None, payload=None,
                 content_type: str = "text/plain", file: bytes | None = None) -> None:
        self.http.post(f"{self.base}/evidence", json={
            "url": url, "title": title, "body": body, "payload": payload, "content_type": content_type,
            "file_b64": base64.b64encode(file).decode() if file else None,
            "fetched_at": datetime.now(timezone.utc).isoformat(), "collector": self.name}).raise_for_status()
        self.n += 1

    def close(self) -> None:
        self.http.close()
