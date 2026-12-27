"""The calculation in plain words, step by step, for the text shown beside the research picture.

Written by code from the calculation's own nodes, never by Claude, so it says exactly what was calculated and also
works for results saved earlier. Each step names the boxes of the picture it is about."""
from __future__ import annotations

import re

from .facts import FIRST_YEAR

ROLE = re.compile(r"^career\.role(\d+)\.")
LINE = {"gross": "Pay for one year", "era": "Lowered, because it is an old job", "post_tax": "Left after tax",
        "annual_saving": "Saved in a year"}
MEASURE = {"average": "the average published", "median": "the median published"}


def _line(n: dict, label: str | None = None) -> dict:
    """One row of working: what, how, how much. The value is shown on its own, so it is cut from the working."""
    how = re.sub(r"\s*\((?:tier|blended)[^)]*\)", "", n["working"] or "")
    how = re.sub(r"^.*;\s*", "", how) if n["id"].endswith(".gross") else how
    if " = " in how:
        how = how.rsplit(" = ", 1)[0]
    how = re.sub(r"(\d)\.0(?!\d)", r"\1", how)         # 45.0% → 45%, × 6.0 → × 6
    # a job's pay box shows the currency it was paid in; the text shows what the next line starts from
    value = f"₹{float(n['value']):.2f} Cr" if n["id"].endswith(".gross") and n["value"] is not None else n["display"]
    return {"label": label or n["label"], "how": "" if how == value else how, "value": value, "node": n["id"]}


def _cited(nodes: list[dict]) -> list[str]:
    return list(dict.fromkeys(e for n in nodes for e in n["evidence"] if e.startswith("fact:")))


def _job(nodes: list[dict], facts: dict[str, dict]) -> dict:
    by = {n["id"].rsplit(".", 1)[1]: n for n in nodes}
    cited = _cited(nodes)
    used = [facts[e] for e in cited if e in facts]
    pay = next((f["value"] for f in used if f["key"] == "pay"), None)
    text, notes = [], []
    if pay and pay.get("measure") in MEASURE:
        covers = f" for {pay['covers']}" if pay.get("covers") else " for this job"
        text.append(f"The pay is {MEASURE[pay['measure']]}{covers}. It is an estimate, not what this person was paid.")
        if pay.get("proxy"):
            notes.append("No pay was found for this job itself: a figure for similar work stands in for it.")
    elif pay:
        text.append("The pay was disclosed in a published report.")
    elif any(r["id"].startswith("partner.comp.") for r in by["gross"]["rules"]):
        text.append("The pay is typical for a partner at this level, not a figure for this person.")
    else:
        text.append("The pay is the figure recorded for this job.")
    if pay and pay.get("first_year"):
        notes.append(FIRST_YEAR)
    if "era" in by:
        text.append("The job ended long ago, when pay was lower, so today's published pay is reduced first.")
    text.append("Tax and living costs are taken off, and what is left is counted for each year in the job.")
    years = re.search(r"\(([\d.]+) yrs\)", by["total"]["label"]) if "total" in by else None
    lines = [_line(by[k], v) for k, v in LINE.items() if k in by]
    if "total" in by:
        y = float(years.group(1)) if years else None
        lines.append(_line(by["total"], f"Saved over {y:g} {'year' if y == 1 else 'years'}" if y is not None else "Saved in this job"))
    return {"id": nodes[0]["id"].rsplit(".", 1)[0], "title": by["gross"]["label"], "text": " ".join(text), "lines": lines,
            "notes": notes, "nodes": [n["id"] for n in nodes] + cited, "method": "salaried"}


OTHER = {
    "founder": ("Founder's share", "What the person's stake in their company is worth."),
    "investor": ("Investor's share of fund profits", "What the person may have earned from the funds they run."),
    "holdings": ("Listed shares and other assets", "Shares and other financial assets found in public records."),
    "heuristics": ("Signs of wealth named in the SOP", "These suggest a band without giving a figure."),
    "crosscheck": ("A second method, as a check", "The figure is compared with one worked out another way."),
    "signals": ("Property and other signs", "Shown for information. The rules leave property out of the net worth (SOP §7.1)."),
}


def explain(result: dict, facts: list[dict]) -> list[dict]:
    nodes = [n for n in result["nodes"] if not n["id"].startswith("source.")]
    by_ref = {f"fact:{f['id']}": f for f in facts}
    steps: list[dict] = []

    def add(sid, title, text, mine, lines=None, notes=(), **more):
        steps.append({"id": sid, "title": title, "text": text, "lines": [_line(n) for n in mine] if lines is None else lines,
                      "notes": list(notes), "nodes": [n["id"] for n in mine] + _cited(mine), **more})

    cited = [e for e in _cited(nodes) if e in by_ref]
    if cited:
        n = len(cited)
        steps.append({"id": "facts", "title": "Start with the accepted facts", "lines": [], "notes": [], "nodes": cited,
                      "text": f"The calculation uses {n} {'fact' if n == 1 else 'facts'}. Each came from a source or a "
                              "researcher. Facts that were rejected or not yet checked are left out."})

    jobs: dict[str, list[dict]] = {}
    left_out, together, rest = [], [], {}
    for n in nodes:
        if m := ROLE.match(n["id"]):
            left_out.append(n) if n["kind"] == "missing" else jobs.setdefault(m.group(1), []).append(n)
        elif n["group"] == "career":
            together.append(n)
        else:
            rest.setdefault(n["group"], []).append(n)
    steps += [_job(v, by_ref) for v in jobs.values()]
    if left_out:
        one = len(left_out) == 1
        add("left_out", "Jobs that could not be counted",
            f"{'This job has' if one else 'These jobs have'} no pay figure, so {'it is' if one else 'they are'} left out. "
            + ("The real figure is likely to be higher." if jobs else "Without pay for any job there is no net worth yet."),
            left_out, lines=[{"label": n["label"], "how": "", "value": "No pay", "node": n["id"]} for n in left_out],
            method="salaried")
    if together:
        names = {"career.savings": "Saved in all jobs", "career.grown": "With growth", "career.component": "Wealth from the career"}
        add("career", "Add the jobs together and allow for growth",
            "Savings are assumed to have been invested. The longer the career, the more growth is added."
            if any(n["id"] == "career.grown" for n in together) else "No job has been accepted yet, so there is nothing to add up.",
            together, lines=[_line(n, names.get(n["id"])) for n in together], method="salaried")

    final = rest.pop("result", [])
    estimate = rest.pop("estimate", [])
    for group, mine in rest.items():
        title, text = OTHER.get(group, (group.replace("_", " ").capitalize(), ""))
        add(group, title, text, mine)
    parts = next((n["inputs"] for n in estimate if n["id"] == "estimate.primary"), [])
    if len(parts) > 1 or any(n["id"] != "estimate.primary" for n in estimate):
        text = "The parts above are added up."
        if any(n["id"] == "hurun.figure" for n in estimate):
            text = "A published Hurun figure is used instead of the calculated one (SOP)."
        add("estimate", "The net worth", text, estimate)
        estimate = []
    if final:
        if result.get("incomplete"):
            text = f"There is no net worth yet: {result['incomplete'].lower()}."
        else:
            text = ("The net worth decides the band. The gift capacity is a share of it, and is a ceiling, not an amount to ask for. "
                    "Confidence is lower when only one method was used or something is missing.")
        names = {"estimate.primary": "Net worth", "result.band": "Band", "result.capacity": "5-year gift capacity",
                 "result.liquidity": "How easily it can be turned into cash"}
        add("result", "The band and what it suggests", text, [*estimate, *final],
            lines=[_line(n, names.get(n["id"])) for n in [*estimate, *final]])
    return steps
