"""What the database team should change in Salesforce after a person's research: the researcher's decisions compared with
what Salesforce says today. Only facts Salesforce keeps are listed; pay, stakes and net worth never are, and neither is
a background fact nobody decided on. Jobs come from the merged list: what LinkedIn shows, plus what the researcher settled.
The researcher reads the list, and can untick any of it, before it is sent."""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from .facts import KIND, SIDE_JOB, base_key, same_name, summarize

CRM = "salesforce"
WRONG = ("wrong", "other_person")


def _year(s: Any) -> str:
    m = re.search(r"\b(19|20)\d{2}\b", str(s or ""))
    return m.group(0) if m else ""


def _job(v: dict) -> str:
    return f"{v.get('title') or 'No title'} at {v.get('employer') or 'unknown employer'}"


def _entry(e: dict) -> dict:
    """A Salesforce employment entry in the shape of a job."""
    return {"employer": e.get("company"), "title": e.get("title"), "start_year": _year(e.get("from")),
            "end_year": _year(e.get("until"))}


def _find(jobs: list[dict], v: dict) -> dict | None:
    same = [j for j in jobs if same_name(j["title"]) == same_name(v["title"])]
    return next((j for j in same if same_name(j["employer"]) == same_name(v["employer"])), None) or next(
        (j for j in same if SequenceMatcher(None, same_name(j["employer"]).replace(" ", ""),
                                            same_name(v["employer"]).replace(" ", "")).ratio() >= 0.85), None)   # a typing mistake


def _changes(now: dict, right: dict) -> list[dict]:
    out = []
    for k, label in (("employer", "Employer"), ("title", "Job title"), ("start_year", "Start year"), ("end_year", "End year")):
        a, b = str(now.get(k) or ""), str(right.get(k) or "")
        if (same_name(a) != same_name(b)) if k in ("employer", "title") else a != b:
            out.append({"field": label, "now": a, "change_to": b or ("Leave empty: current job" if k == "end_year" else "")})
    return out


def _roles(facts: list[dict], record: dict | None) -> list[dict]:
    jobs = [_entry(e) for e in (record or {}).get("employment") or []]
    out, current = [], []
    live = {f["id"]: f for f in facts if f["status"] != "rejected"}
    claimed = set()
    for f in facts:                 # a Salesforce entry that turned out to be a job another source describes better
        if f["source"] != CRM or f["status"] != "rejected" or not f.get("same_as"):
            continue
        covers = [live[i] for i in f["same_as"] if i in live and live[i]["source"] != CRM]
        if not covers:
            continue
        to = max(covers, key=lambda t: (t["value"].get("end_year") or 9999, t["value"]["start_year"]))
        now = _find(jobs, f["value"]) or f["value"]
        why = {**_from(to), "reason": f.get("merge_note") or ""}
        if to["id"] in claimed:
            out.append({**why, "kind": "remove", "subject": f"Job: {_job(now)}",
                        "changes": [{"field": "Whole entry", "now": summarize("roles", {**f["value"], "annual_comp": None}),
                                     "change_to": "Remove: the same job is listed twice"}]})
            continue
        claimed.add(to["id"])
        if changes := _changes(now, to["value"]):
            out.append({**why, "kind": "change", "subject": f"Job: {_job(now)}", "changes": changes})
    for f in facts:
        v, crm = f["value"], f["source"] == CRM
        before = f["original_value"] or v
        if f["status"] == "rejected":
            if crm and f["reject_kind"] in WRONG:
                out.append({**_from(f), "kind": "remove", "subject": f"Job: {_job(v)}",
                            "changes": [{"field": "Whole entry", "now": summarize("roles", {**v, "annual_comp": None}),
                                         "change_to": "Remove or correct"}]})
            continue
        if v.get("end_year") is None and not SIDE_JOB.search(v["title"]):
            current.append(f)
        if (crm and f["status"] == "confirmed") or f["id"] in claimed:
            continue
        now = _find(jobs, before if crm else v) or (before if crm else None)
        if now is None:
            out.append({**_from(f), "kind": "add", "subject": f"Job: {_job(v)}",
                        "changes": [c for c in _changes({}, v)] + ([] if v.get("end_year") else
                                   [{"field": "End year", "now": "", "change_to": "Leave empty: current job"}])})
        elif changes := _changes(now, v):
            out.append({**_from(f), "kind": "change", "subject": f"Job: {_job(now)}", "changes": changes})
    if current and record is not None:
        listed = (record.get("person") or {}).get("current_employer")
        if not any(same_name(f["value"]["employer"]) == same_name(listed) for f in current):
            f = max(current, key=lambda f: f["value"]["start_year"])
            out.append({**_from(f), "kind": "change" if listed else "add", "subject": "Current employer",
                        "changes": [{"field": "Current employer", "now": listed or "",
                                     "change_to": f["value"]["employer"]}]})
    return out


def _from(f: dict) -> dict:
    """Where the right value comes from: the page, or the researcher when they decided it themselves."""
    page = f["source"] not in (None, CRM) and f["status"] == "confirmed"
    return {"fact_id": f["id"], "source": f["source_label"] if page else "Researcher",
            "url": f["url"] if page else None, "reason": f["reason"] or ""}


def _other(f: dict) -> dict | None:
    crm, value = f["source"] == CRM, f["value"]
    said = lambda v: v.get("text", "") if f["key"] == "profile" and isinstance(v, dict) else summarize(f["key"], v)  # noqa: E731
    subject = str(value.get("section", "profile")).replace("_", " ").capitalize() if f["key"] == "profile" \
        else KIND_LABEL.get(base_key(f["key"]), f["key"])
    if f["status"] == "rejected":
        if crm and f["reject_kind"] in WRONG:
            return {**_from(f), "kind": "remove", "subject": subject,
                    "changes": [{"field": "Details", "now": said(value), "change_to": "Remove or correct"}]}
        return None
    if f["status"] == "corrected" and crm:
        return {**_from(f), "kind": "change", "subject": subject,
                "changes": [{"field": "Details", "now": said(f["original_value"]), "change_to": said(value)}]}
    mine = f["status"] == "corrected" or f["extracted_by"].startswith("researcher:")
    if f["key"] == "profile" and mine:
        return {**_from(f), "kind": "add", "subject": subject,
                "changes": [{"field": "Details", "now": "", "change_to": said(value)}]}
    return None


KIND_LABEL = {"founder_stakes": "Company founded", "listed_holdings": "Shareholding", "other_assets": "Asset",
              "asset_signals": "Property or asset", "partner": "Partnership"}


def updates(facts: list[dict], record: dict | None) -> list[dict]:
    """facts: every fact of the run with source, source_label, url, reason and reject_kind. record: the Salesforce answer."""
    decided = [f for f in facts if f["status"] != "proposed" and not f["validation_error"]]
    out = _roles([f for f in decided if f["key"] == "roles"], record)
    out += [u for f in decided if base_key(f["key"]) in KIND and base_key(f["key"]) not in ("roles", "fx", "pay")
            and (u := _other(f))]
    seen, unique = set(), []
    for u in out:
        k = (u["subject"], str(u["changes"]))
        if k not in seen:
            seen.add(k)
            unique.append(u)
    return unique
