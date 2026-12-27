"""Conformance kit: run this against a new or changed research process before installing it.

    from research_process.conformance import check
    assert check(MY_PROCESS) == []

or, from a process package's tests:  `def test_conformance(): assert_conforms(PROCESS)`.

It checks that the dashboard can draw the process (stages, sources, keys, result classes), that every example
fact validates, that the calculation is deterministic (same facts → same result hash), that every graph node
names a declared stage and real rules, and that the brief renders."""
from __future__ import annotations

import json
from datetime import date

from .contract import NODE_KEYS, RESULT_KEYS, BriefInput, CalcInput, ResearchProcess

STAGE_KINDS_NEEDED = ("sources", "facts", "result")


def _dupes(xs) -> set:
    seen, d = set(), set()
    for x in xs:
        (d if x in seen else seen).add(x)
    return d


def check(p: ResearchProcess, runs: int = 3) -> list[str]:
    problems: list[str] = []
    bad = problems.append

    # ---------------------------------------------------------------- declarations
    if not p.id or "@" in p.id or not p.version:
        bad("id and version are required; id must not contain '@'")
    for name, ids in (("stage", [s.id for s in p.stages]), ("source", [s.id for s in p.sources]),
                      ("fact key", [k.key for k in p.fact_keys]), ("route", [r.id for r in p.routes]),
                      ("result class", [c.id for c in p.result_classes])):
        for d in _dupes(ids):
            bad(f"duplicate {name} id {d!r}")
    kinds = [s.kind for s in p.stages]
    for k in STAGE_KINDS_NEEDED:
        if k not in kinds:
            bad(f"no stage of kind {k!r}: the dashboard needs one")
    routes = p.route_ids()
    for s in p.stages:
        for r in s.routes:
            if r not in routes:
                bad(f"stage {s.id}: unknown route {r!r}")
    for s in p.sources:
        if s.collector not in ("onprem", "web", "browser", "agent"):
            bad(f"source {s.id}: collector must be onprem, web, browser or agent")
        if s.collector == "browser" and not s.browser_account:
            bad(f"source {s.id}: a browser source needs browser_account")
        for r in s.required_for - routes:
            bad(f"source {s.id}: required_for names unknown route {r!r}")
    if not any(f.primary for f in p.summary_fields):
        bad("one summary field must be primary (the headline figure)")
    if not p.extraction_guidance.strip():
        bad("extraction_guidance is empty")

    # ---------------------------------------------------------------- facts
    for k in p.fact_keys:
        key = k.example_key or k.key
        try:
            p.validate_fact(key, k.example)
        except ValueError as e:
            bad(f"fact key {k.key}: its example does not validate: {str(e)[:200]}")
        model_fields = getattr(k.model, "model_fields", None)
        names = {f.name for f in k.fields}
        if not k.fields:
            bad(f"fact key {k.key}: no form fields, so a researcher could not correct it")
        elif model_fields is not None:
            for n in names - set(model_fields):
                bad(f"fact key {k.key}: form field {n!r} is not in its model")
            for n, info in model_fields.items():
                if info.is_required() and n not in {f.name for f in k.fields if f.required}:
                    bad(f"fact key {k.key}: {n!r} is required but the form does not ask for it")
    try:
        json.dumps(p.definition(), default=str)
    except Exception as e:  # noqa: BLE001
        bad(f"definition() is not JSON-serialisable: {e}")

    # ---------------------------------------------------------------- rulesets
    texts = p.ruleset_files()
    if not texts:
        bad("no ruleset file shipped")
    rulesets = []
    all_tags = set(p.rule_tags.approved) | set(p.rule_tags.proposed) | set(p.rule_tags.open_question)
    for t in texts:
        try:
            rs = p.load_ruleset(t)
            rulesets.append((t, rs))
            for rid, r in rs.rules.items():
                if r.tag not in all_tags:
                    bad(f"ruleset {rs.version}: rule {rid} has tag {r.tag!r}, not declared in rule_tags")
        except Exception as e:  # noqa: BLE001
            bad(f"a ruleset file does not load: {e}")
    if not rulesets:
        return problems

    # ---------------------------------------------------------------- method summaries
    note_ids: set[str] = set()
    if p.method_notes:
        for _, rs in rulesets:
            try:
                notes = p.method_notes(rs)
                json.dumps(notes)
                note_ids |= {n["id"] for n in notes}
                for n in notes:
                    for s in n["sections"]:
                        t = s.get("table")
                        if t and any(len(r) != len(t["head"]) for r in t["rows"]):
                            bad(f"method note {n['id']}: the table under {s['title']!r} has rows of the wrong length")
            except Exception as e:  # noqa: BLE001
                bad(f"ruleset {rs.version}: method_notes failed: {e!r}")

    # ---------------------------------------------------------------- calculation
    stage_ids = {s.id for s in p.stages}
    class_ids = {c.id for c in p.result_classes}
    if not p.examples:
        bad("no example cases: the kit cannot test the calculation")
    for ex in p.examples:
        rows = []
        for i, (key, value) in enumerate(ex.facts, start=1):
            try:
                rows.append({"id": i, "key": key, "value": p.validate_fact(key, value)})
            except ValueError as e:
                bad(f"example {ex.name}: fact {key} does not validate: {str(e)[:200]}")
        text, rs = rulesets[-1]
        ci = CalcInput(person_name=f"Example {ex.name}", as_of=date(2026, 1, 1), routes=list(ex.routes), facts=rows,
                       source_status={s: "done" for s in p.required_sources(ex.routes)},
                       required_sources=p.required_sources(ex.routes), ruleset_text=text)
        try:
            results = [p.calculate(ci) for _ in range(runs)]
        except Exception as e:  # noqa: BLE001
            bad(f"example {ex.name}: calculate failed: {e!r}")
            continue
        res = results[0]
        if len({r.get("result_hash") for r in results}) != 1:
            bad(f"example {ex.name}: not deterministic (result_hash differs between runs)")
        for k in RESULT_KEYS:
            if k not in res:
                bad(f"example {ex.name}: result has no {k!r}")
        for f in p.summary_fields:
            if f.key not in res:
                bad(f"example {ex.name}: summary field {f.key!r} is not in the result")
        if res.get("classification") is not None and res["classification"] not in class_ids:
            bad(f"example {ex.name}: classification {res['classification']!r} is not a declared result class")
        if ex.expect_classification is not None and res.get("classification") != ex.expect_classification:
            bad(f"example {ex.name}: expected {ex.expect_classification!r}, got {res.get('classification')!r}")
        ids = set()
        for n in res.get("nodes", []):
            for k in NODE_KEYS:
                if k not in n:
                    bad(f"example {ex.name}: node {n.get('id')} has no {k!r}")
            if n.get("stage") not in stage_ids:
                bad(f"example {ex.name}: node {n.get('id')} is in undeclared stage {n.get('stage')!r}")
            for r in n.get("rules", []):
                if r.get("id") not in rs.rules:
                    bad(f"example {ex.name}: node {n.get('id')} cites unknown rule {r.get('id')!r}")
            if n.get("id") in ids:
                bad(f"example {ex.name}: duplicate node id {n.get('id')}")
            ids.add(n.get("id"))
        for n in res.get("nodes", []):
            for i in n.get("inputs", []):
                if i not in ids:
                    bad(f"example {ex.name}: node {n['id']} has unknown input {i!r}")
        for k, nid in (res.get("explains") or {}).items():
            if nid not in ids:
                bad(f"example {ex.name}: explains[{k!r}] points at unknown node {nid!r}")
        try:
            json.dumps(res)
        except Exception as e:  # noqa: BLE001
            bad(f"example {ex.name}: result is not JSON-serialisable: {e}")
        # the text beside the picture
        if p.explain:
            try:
                steps = p.explain(res, rows)
                json.dumps(steps)
                told = {x for s in steps for x in s["nodes"]}
                known = ids | {f"fact:{r['id']}" for r in rows}
                for x in told - known:
                    bad(f"example {ex.name}: explain() names unknown box {x!r}")
                for x in sorted(i for i in ids - told if not i.startswith("source.")):
                    bad(f"example {ex.name}: explain() says nothing about {x!r}")
                for d in _dupes(s["id"] for s in steps):
                    bad(f"example {ex.name}: explain() has two steps called {d!r}")
                for s in steps:
                    if s.get("method") and s["method"] not in note_ids:
                        bad(f"example {ex.name}: step {s['id']} points at unknown method note {s['method']!r}")
                    for line in s["lines"]:
                        if line["node"] not in s["nodes"]:
                            bad(f"example {ex.name}: a line of step {s['id']} is about another step's box")
            except Exception as e:  # noqa: BLE001
                bad(f"example {ex.name}: explain failed: {e!r}")
        # brief
        try:
            fname, md = p.render_brief(BriefInput(
                run={"id": 1, "version": 1, "status": "calculated", "routes": list(ex.routes), "result": res,
                     "result_hash": res.get("result_hash"), "ruleset_version": rs.version, "route_suggestion": None,
                     "started_at": _dt(), "calculated_at": _dt(), "decided_by": None, "decided_at": None,
                     "decision_note": None},
                person={"full_name": f"Example {ex.name}"}, facts=[{**r, "source": None, "url": None, "title": None}
                                                                   for r in rows],
                jobs=[], log=[]), p)
            if not fname or not md.strip():
                bad(f"example {ex.name}: the brief is empty")
        except Exception as e:  # noqa: BLE001
            bad(f"example {ex.name}: render_brief failed: {e!r}")
        for k, v in rows and [(r["key"], r["value"]) for r in rows] or []:
            try:
                p.summarize_fact(k, v)
            except Exception as e:  # noqa: BLE001
                bad(f"summarize_fact({k}) failed: {e!r}")
    return problems


def _dt():
    from datetime import datetime, timezone
    return datetime(2026, 1, 1, tzinfo=timezone.utc)


def assert_conforms(p: ResearchProcess) -> None:
    problems = check(p)
    assert not problems, f"{p.ref} does not conform:\n- " + "\n- ".join(problems)
