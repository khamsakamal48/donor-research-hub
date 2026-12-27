"""Salesforce: what IIT Bombay already knows about an alum, fetched by one fixed n8n workflow.

This file never talks to Salesforce. It sends one alum's IDs to the n8n webhook and gets back the answers to a fixed list
of queries (n8n/salesforce-record.json), all of them GET. n8n holds the Salesforce sign-in; the hub has none. Claude is not
involved in the request and has no way to make one: only this container has the webhook's key.

What this file does is tidy the answer: rupee values, undated notes, and removing contact details from free text.

  SALESFORCE_WEBHOOK_URL      https://<n8n>/webhook/donor-hub-salesforce-record
  SALESFORCE_WEBHOOK_SECRET   sent as X-Donor-Hub-Key
"""
from __future__ import annotations

import os
import re
from collections import defaultdict
from datetime import date

import httpx

UNDATED = "date unknown (moved from Raiser's Edge)"      # never the day it was typed into Salesforce
NO_CAUSE = "No cause recorded"


class SalesforceError(RuntimeError):
    """The record could not be fetched. `retryable` says whether it may pass by itself."""

    def __init__(self, msg: str, retryable: bool = False):
        super().__init__(msg)
        self.retryable = retryable


class NotThere(Exception):
    """Salesforce was read and this person is not in it."""


# ------------------------------------------------------------------ the one request

def configured() -> bool:
    return all(os.environ.get(k) for k in ("SALESFORCE_WEBHOOK_URL", "SALESFORCE_WEBHOOK_SECRET"))


def fetch(sid: str | None, rid: str | None, transport: httpx.BaseTransport | None = None) -> dict:
    """Ask n8n for one person. Anything but a complete answer is an error, never an empty record."""
    if not configured():
        raise SalesforceError("The Salesforce workflow is not set up yet: SALESFORCE_WEBHOOK_URL and "
                              "SALESFORCE_WEBHOOK_SECRET are missing on the server")
    url = os.environ["SALESFORCE_WEBHOOK_URL"]
    if not url.startswith("https://"):
        raise SalesforceError("SALESFORCE_WEBHOOK_URL must start with https://")
    try:
        with httpx.Client(timeout=180, transport=transport) as c:
            r = c.post(url, json={"salesforce_account_id": sid or "", "re_lookup_id": rid or ""},
                       headers={"X-Donor-Hub-Key": os.environ["SALESFORCE_WEBHOOK_SECRET"]})
    except httpx.HTTPError as e:
        raise SalesforceError(f"Could not reach n8n ({type(e).__name__})", retryable=True) from None
    if r.status_code in (401, 403):
        raise SalesforceError("n8n refused the hub's key: SALESFORCE_WEBHOOK_SECRET must match the workflow's")
    if r.status_code == 404:
        raise SalesforceError("The Salesforce workflow is not active in n8n")
    try:
        b = r.json()
    except ValueError:
        b = None
    if r.status_code != 200 or not isinstance(b, dict) or "status" not in b:
        raise SalesforceError(f"The Salesforce workflow in n8n failed (HTTP {r.status_code})", retryable=True)
    if not b.get("ok"):
        errors = "; ".join(b.get("errors") or ["no reason given"])
        lasting = re.search(r"INVALID_|INSUFFICIENT_|too many records", errors)
        raise SalesforceError(f"Salesforce did not answer everything: {errors}", retryable=not lasting)
    return b


# ------------------------------------------------------------------ tidying

_PRIVATE = (
    (re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+"), "[email removed]"),
    (re.compile(r"\b[A-Za-z]{5}\d{4}[A-Za-z]\b"), "[PAN removed]"),
    (re.compile(r"(?<![\w.,/])(\+\d[\d\s().-]{7,}\d|\(?\d{3}\)?[\s-]\d{3}[\s-]\d{4}|[6-9]\d{9}|[6-9]\d{4}[\s-]\d{5}|"
                r"0\d{2,4}[\s-]\d{6,8})(?![\w,]|\.\d)"), "[phone removed]"),
)


def clean(v, limit: int = 1500):
    """Free text without contact details, tags or padding."""
    if not isinstance(v, str):
        return v
    v = re.sub(r"<[^<>]{1,300}>", " ", v)
    for pat, instead in _PRIVATE:
        v = pat.sub(instead, v)
    v = re.sub(r"[ \t\r\xa0]+", " ", re.sub(r"\s*\n\s*", "\n", v)).strip()
    return v[:limit] + " … [cut]" if len(v) > limit else v


def _full(d: dict) -> dict:
    """The keys that say something, cleaned."""
    return {k: clean(v) for k, v in d.items() if v not in (None, "", [], {})}


def _name(r: dict, rel: str):
    return (r.get(rel) or {}).get("Name")


def hostels(edu: list[dict]) -> set[str]:
    """'Hostel 15, Hostel 13' → {'15', '13'}. Only IIT Bombay entries."""
    out: set[str] = set()
    for e in edu:
        if "bombay" not in (e.get("University_Name__c") or "").lower():
            continue
        for part in re.split(r"[,;/&]", e.get("Hostel__c") or ""):
            part = re.sub(r"\bhostel\b|\bno\b\.?", "", part, flags=re.I).strip(" -.").lower()
            if part:
                out.add(part.lstrip("0") or part)
    return out


def _when(month, year) -> str | None:
    return " ".join(str(x).removesuffix(".0") for x in (month, year) if x) or None


def gift_inr(g: dict) -> tuple[float | None, str | None]:
    """(value in INR on the day it was given, doubt). Never Salesforce's own totals: those convert at today's rate."""
    amount, cur, rate = g.get("OriginalAmount"), g.get("CurrencyIsoCode") or "INR", g.get("Conversion_Rate__c")
    if amount is None:
        return None, "no amount recorded"
    if cur == "INR":
        return float(amount), None      # rates are stored as dollars per rupee, so 0.0138 beside a rupee amount is normal
    if rate is not None and rate >= 1:
        return None, f"{cur} gift with an exchange rate of {rate}: rupee value not usable"
    if not g.get("Realized_Amount__c"):
        return None, f"{cur} gift with no rupee value recorded"
    return float(g["Realized_Amount__c"]), None


def giving(gifts: list[dict], designations: list[dict]) -> dict:
    by_gift = defaultdict(list)
    for d in designations:
        by_gift[d["GiftTransactionId"]].append(d)
    total, causes = 0.0, defaultdict(lambda: [0.0, 0, ""])
    listed, doubts, unvalued, other = [], [], 0, defaultdict(int)
    paid = 0
    for g in sorted(gifts, key=lambda g: g.get("TransactionDate") or "", reverse=True):
        inr, doubt = gift_inr(g)
        parts = by_gift.get(g["Id"]) or []
        names = [_name(d, "GiftDesignation") or NO_CAUSE for d in parts]
        listed.append(_full({"date": g.get("TransactionDate"), "amount": g.get("OriginalAmount"),
                             "currency": g.get("CurrencyIsoCode"), "inr": inr, "status": g.get("Status"),
                             "causes": ", ".join(dict.fromkeys(names)) or None, "campaign": _name(g, "Campaign"),
                             "donation_for": g.get("Donation_For__c"), "vertical": g.get("Vertical__c"),
                             "check": doubt}))
        if g.get("Status") != "Paid":
            other[g.get("Status") or "no status"] += 1
            continue
        paid += 1
        if doubt:
            doubts.append(f"{g.get('TransactionDate')}: {doubt}")
        if inr is None:
            unvalued += 1
            continue
        total += inr
        shares = _shares(parts, g["OriginalAmount"])
        for cause, share in shares:
            c = causes[cause]
            c[0] += inr * share
            c[1] += 1
            c[2] = max(c[2], g.get("TransactionDate") or "")
    dates = [g["TransactionDate"] for g in gifts if g.get("Status") == "Paid" and g.get("TransactionDate")]
    return _full({
        "lifetime_giving_inr": round(total), "gift_count": paid,
        "first_gift": min(dates, default=None), "latest_gift": max(dates, default=None),
        "how_counted": "Paid gifts only, each at its rupee value on the day it was given",
        "about_causes": "Cause names are as typed in Salesforce. Treat different spellings of one fund as the same fund, and "
                        "named scholarships as scholarships, when describing what this person supports.",
        "gifts_left_out_of_total": unvalued or None, "gifts_not_paid": dict(other) or None,
        "to_check": doubts[:20],
        "by_cause": [{"cause": k, "inr": round(v[0]), "gifts": v[1], "last_gift": v[2]}
                     for k, v in sorted(causes.items(), key=lambda kv: -kv[1][0])],
        "latest_gifts": listed[:40]})


def _shares(parts: list[dict], amount: float) -> list[tuple[str, float]]:
    """How one gift divides over its causes. Whatever the causes do not account for is shown as such."""
    out, left = [], 1.0
    for d in parts:
        if d.get("Percent") is not None:
            s = d["Percent"] / 100
        elif d.get("Amount") is not None and amount:
            s = d["Amount"] / amount
        else:
            s = left if len(parts) == 1 else 0
        s = max(0.0, min(s, left))
        left -= s
        if s:
            out.append((_name(d, "GiftDesignation") or NO_CAUSE, s))
    return out + ([(NO_CAUSE, left)] if left > 0.005 else [])


def pledge(c: dict) -> dict:
    exp, paid, off = c.get("ExpectedTotalCmtAmount"), c.get("TotalPaidTransactionAmount"), c.get("WrittenOffAmount") or 0
    left = None if exp is None or paid is None else max(0, exp - paid - off)
    return _full({"promised": exp, "paid": paid, "written_off": off or None, "currency": c.get("CurrencyIsoCode"),
                  "outstanding": left if left is not None else "unknown: Salesforce has no paid amount for this pledge",
                  "from": c.get("EffectiveStartDate"), "until": c.get("ExpectedEndDate"), "status": c.get("Status"),
                  "type": c.get("Pledge_Type__c"), "campaign": _name(c, "Campaign")})


_REPLY = re.compile(r"^(?:\s*(?:email|re|fwd?|fw)\s*:)+\s*", re.I)


def threads(mails: list[dict]) -> list[dict]:
    """One entry per email subject: the newest message, and how many there were. Replies repeat the same text."""
    seen: dict[str, list[dict]] = {}
    for i, m in enumerate(mails):
        key = _REPLY.sub("", m.get("subject") or "").strip().lower()
        seen.setdefault(key or f"no subject {i}", []).append(m)
    out = []
    for group in seen.values():
        newest = max(group, key=lambda m: m.get("date") or "")
        dates = [m["date"] for m in group if m.get("date")]
        out.append({**newest, **({"messages_with_this_subject": len(group), "first_one": min(dates, default=None)}
                                 if len(group) > 1 else {})})
    return sorted((_full(m) for m in out), key=lambda m: m.get("date") or "", reverse=True)


def activities(tasks: list[dict], events: list[dict]) -> dict:
    """Real conversations. Tasks that say nothing beyond their title are counted, not listed."""
    notes, mails, done, auto = [], [], [], 0
    for t in tasks:
        text, subject = clean(t.get("Description")), clean(t.get("Subject"), 200)
        row = {"date": t.get("ActivityDate"), "subject": subject, "text": text, "by": _name(t, "Owner")}
        if t.get("Note__c"):
            notes.append(_full({**row, "date": row["date"] or UNDATED}))
        elif t.get("TaskSubtype") == "Email":
            mails.append(_full({**row, "text": clean(t.get("Description"), 600)}))
        elif text and text != subject and (t.get("Status") == "Completed" or t.get("TaskSubtype") == "Call"):
            done.append(_full(row))
        else:
            auto += 1
    meet = [_full({"date": e.get("ActivityDate"), "subject": clean(e.get("Subject"), 200), "text": e.get("Description"),
                   "place": e.get("Location"), "by": _name(e, "Owner")}) for e in events]
    return _full({"notes": notes[:40], "meetings": meet[:40], "calls_and_tasks": done[:30], "emails": threads(mails)[:25],
                  "other_completed_tasks": auto or None})


def _nested(r: dict) -> list[dict]:
    return (r.get("PersonPersonEducations") or {}).get("records") or []


def same_batch(rows: list[dict], mine: set[str]) -> dict:
    """SOP §7.2: donors from the same hostel or batch, who could make an introduction."""
    def show(r):
        return _full({"name": r["Name"], "re_id": r.get("Alumni_ID_Number__pc"),
                      "hostel": ", ".join(sorted(hostels(_nested(r)))) or None,
                      "lifetime_giving": r.get("Life_Time_Donation_Amount__c"), "currency": r.get("CurrencyIsoCode")})
    both = [r for r in rows if mine & hostels(_nested(r))] if mine else []
    return _full({"same_batch_and_hostel": [show(r) for r in both[:10]],
                  "same_batch": [show(r) for r in rows if r not in both][:10 if not both else 5]})


# ------------------------------------------------------------------ one person

_LEADERS = ("Batch_Leader__r", "Batch_Leader_2__r", "Batch_Leader_3__r", "Batch_Leader_4__r", "Batch_Leader_5__r")
_SID, _RID = re.compile(r"[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?"), re.compile(r"[A-Za-z0-9-]{1,20}")


def read(person, transport: httpx.BaseTransport | None = None) -> dict:
    """One person's record, found by Salesforce ID, then RE ID. A name is never enough."""
    sid, rid = (person.salesforce_account_id or "").strip(), (person.re_lookup_id or "").strip()
    for value, shape, what in ((sid, _SID, "Salesforce ID"), (rid, _RID, "RE ID")):
        if value and not shape.fullmatch(value):
            raise SalesforceError(f"The hub's {what} for this person is not a valid one: correct it, then try again")
    if not sid and not rid:
        raise NotThere("Not found in Salesforce: no Salesforce or RE ID is on record for this person, and names are never "
                       "matched automatically")
    b = fetch(sid, rid, transport)
    given = " or ".join(x for x in (sid and f"Salesforce ID {sid}", rid and f"RE ID {rid}") if x)
    if b["status"] == "not_found":
        raise NotThere(f"Not found in Salesforce: no account has {given}")
    if b["status"] == "ambiguous":
        raise SalesforceError(f"Two Salesforce accounts carry RE ID {rid}. Set the right Salesforce ID in the hub.")
    how = b["matched_by"]
    if sid and how != "Salesforce ID":
        how += f" (the hub's Salesforce ID {sid} no longer exists there; it may have been merged)"
    return {"id": b["id"], "url": b["url"], "record": tidy(b["record"], how, person)}


def tidy(raw: dict, how: str, person) -> dict:
    a, edu = raw["account"], raw["education"]
    out = {
        "matched_by": how, "to_check": _doubts(a, edu, person),
        "person": _full({
            "name": a["Name"], "re_id": a.get("Alumni_ID_Number__pc") or a.get("Non_Alumni_Id__c"),
            "kind": (a.get("RecordType") or {}).get("DeveloperName"), "gender": a.get("PersonGenderIdentity"),
            "birth_year": (a.get("PersonBirthdate") or "")[:4], "deceased": a.get("Deceased__c") or None,
            "city": a.get("PersonMailingCity") or a.get("PersonOtherCity") or a.get("City__c"),
            "state": a.get("PersonMailingState"), "country": a.get("PersonMailingCountry"),
            "linkedin": a.get("LinkedIn__c"), "batch": _name(a, "Batch__r"),
            "batch_leaders": ", ".join(n for k in _LEADERS if (n := _name(a.get("Batch__r") or {}, k))),
            "home_chapter": _name(a, "Primary_Chapter__r"),
            "account_owner_spoc": _name(a, "Owner"), "current_employer": a.get("Current_Employer__c"),
            "skills": a.get("Professional_Skills__c"), "affiliations": a.get("Affiliations__pc"),
            "board_memberships": a.get("Board_Memberships__pc"), "major_investments": a.get("Major_Investments__pc"),
            "hobbies": a.get("Hobbies__c"), "interest_areas": a.get("Interest_Areas__c"),
            "giving_interests": a.get("Philantrophic_Interest_Areas__c"),
            "donations_elsewhere": a.get("Major_Donations__pc"), "news": a.get("New_or_Noteworthy__c"),
            "family_news": a.get("Family_News_and_Achievements__c"),
            "community_service": a.get("Community_Service_Involvement__c"),
            "additional_information": a.get("Additional_Information__pc"),
            "net_worth_typed_in_by_staff (unsourced, never a fact)": a.get("Net_Worth__c")}),
        "education": [_full({"school": e.get("University_Name__c"), "degree": e.get("Degree__c"),
                             "department": e.get("Department__c") or e.get("Major__c") or e.get("Field_of_Study__c"),
                             "from": e.get("Entry_Year__c"), "until": e.get("Graduation_Year__c"),
                             "hostel": e.get("Hostel__c")}) for e in edu],
        "employment": [_full({"company": e.get("Company_Name__c"),
                              "title": e.get("Designation__c") or e.get("Job_Designation__c"),
                              "level": e.get("Designation_Category__c"),
                              "from": _when(e.get("Start_Month__c"), e.get("Start_Year__c")),
                              "until": _when(e.get("End_Month__c"), e.get("End_Year__c")),
                              "current": e.get("Current_Organization__c") or None})
                       for e in raw["employment"]],
        "giving": giving(raw["gifts"], raw["gift_causes"]),
        "donor_standing": _full({"type": a.get("Donar_Type1__c"), "segment": a.get("Donor_Segment__c"),
                                 "circle": a.get("Donor_Circle__c"), "stewardship": a.get("Stewardship_Category__c"),
                                 "giving_years": a.get("Number_of_Giving_Years__c"),
                                 "soft_credit_total": a.get("Soft_Credit_Total__c"),
                                 "salesforce_own_lifetime_total": a.get("Life_Time_Donation_Amount__c"),
                                 "salesforce_own_total_currency": a.get("CurrencyIsoCode")}),
        "pledges": [pledge(c) for c in raw["pledges"]],
        "soft_credits": [_full({"amount": s.get("SoftCreditAmount"), "currency": s.get("CurrencyIsoCode"),
                                "role": s.get("Role")}) for s in raw["soft_credits"]],
        "opportunities": [_full({"name": o.get("Name"), "stage": o.get("StageName"), "amount": o.get("Amount"),
                                 "currency": o.get("CurrencyIsoCode"), "expected_close": o.get("CloseDate"),
                                 "next_step": o.get("NextStep"), "cause": o.get("Donation_Cause__c"),
                                 "sub_cause": o.get("Donation_Sub_Cause__c"), "about": o.get("Description"),
                                 "opened": (o.get("CreatedDate") or "")[:10]}) for o in raw["opportunities"]],
        "iitb_awards": [_full({"award": w.get("Award__c") or w.get("Name"), "type": w.get("Type__c"),
                               "year": w.get("Year__c"), "recognition": w.get("Recognition__c")})
                        for w in raw["awards"]],
        "events_registered_for (attendance is not recorded)": [
            _full({"event": _name(r, "Event__r"), "date": ((r.get("Event__r") or {}).get("Event_starts_on__c") or "")[:10]})
            for r in raw["registrations"]],
        "family": [_full({"relationship": f.get("Relationship__c"), "company": f.get("Spouse_Company_Name__c"),
                          "profession": f.get("Spouse_Profession__c")}) for f in raw["family"]],
        "chapter_roles": [_full({"position": m.get("Position1__c"), "chapter": _name(m, "Chapter__r"),
                                 "active": m.get("Active__c")}) for m in raw["chapter_roles"]],
        "conversations": activities(raw["tasks"], raw["meetings"]),
        "possible_introducers": same_batch(raw["same_batch"], hostels(edu)),
    }
    checked_empty = [k.split(" (")[0].replace("_", " ") for k, v in out.items() if not v and k != "to_check"]
    out = {k: v for k, v in out.items() if v}
    out["checked_and_empty"] = checked_empty
    out["read_on"] = date.today().isoformat()
    return out


def _doubts(a: dict, edu: list[dict], person) -> list[str]:
    """Signs that the account may be somebody else's, for the researcher to settle."""
    out = []
    words = lambda s: {w for w in re.findall(r"\w+", (s or "").lower()) if len(w) > 2}        # noqa: E731
    if words(person.full_name) and words(a["Name"]) and not words(person.full_name) & words(a["Name"]):
        out.append(f"The hub calls this person {person.full_name}; Salesforce says {a['Name']}")
    theirs = a.get("Alumni_ID_Number__pc") or a.get("Non_Alumni_Id__c")
    if person.re_lookup_id and theirs and person.re_lookup_id.strip() != theirs.strip():
        out.append(f"The hub has RE ID {person.re_lookup_id}; Salesforce has {theirs}")
    years = {str(e["Graduation_Year__c"]).removesuffix(".0") for e in edu
             if e.get("Graduation_Year__c") and "bombay" in (e.get("University_Name__c") or "").lower()}
    if person.grad_year and years and str(person.grad_year) not in years:
        out.append(f"The hub has graduation year {person.grad_year}; Salesforce has {', '.join(sorted(years))}")
    return out
