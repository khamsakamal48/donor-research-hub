"""Claude reads raw evidence and proposes typed facts, each with the exact quote it came from.

Claude never calculates. It proposes; a researcher checks every fact that can change the result (the rest are
accepted automatically, see review.py); the rules engine calculates from accepted facts only.

Repeatability: Opus 5.5 does not accept a temperature setting, so the same evidence is never sent twice.
Output is cached on (evidence sha256, prompt version, model) in facts.extraction_cache, and reruns of a
person reuse the parent run's confirmed facts for any source whose snapshot was reused.

Self-improvement (loop 1): researcher corrections for the same source are added to the prompt as
examples. The examples are part of the prompt version, so a change in examples is a recorded change.
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import re
from typing import Any, Callable

from pydantic import BaseModel, Field
from research_process import ResearchProcess

from .. import process as procs
from ..config import settings
from ..db import J, all_, audit, tx
from . import merge, readable, review

log = logging.getLogger("hub.extract")
PROMPT_BASE_VERSION = "x5"
CHUNK_CHARS = 400_000
# Kept to show what was checked, not to be read for facts: pages of search results and the list of searches made.
NOT_READ = ("application/x-search",)
# raw.evidence e has a newer copy of the same page in the same research. Pages of a lookup (services/lookups.py) stand apart.
REPLACED = """exists (select 1 from raw.evidence n where e.lookup_id is null and n.lookup_id is null and n.run_id=e.run_id and n.source=e.source and n.url=e.url
              and n.content_type=e.content_type and n.id > e.id)"""
# Whose Claude sign-in answers: the researcher running the research, or the person asking.
CLAUDE_USER: contextvars.ContextVar[str | None] = contextvars.ContextVar("claude_user", default=None)


class ClaudeUnavailable(RuntimeError):
    """Claude could not be reached at all (signed out, usage limit). Not the same as an answer that made no sense."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind                 # needs_login | limited | offline

SYSTEM = """You are the evidence reader for the IIT Bombay Donor Relations research team ({process}). You read \
one piece of collected evidence about one alum and propose facts for a researcher to confirm. A separate rules \
engine, not you, makes every calculation from the facts the researcher confirms.

Rules:
1. Propose only facts the evidence states. Never compute, estimate, convert currency or fill a gap.
2. Every fact carries `quote`: the shortest exact span of the evidence (copied character for character) that \
supports it. A fact with no supporting span is not proposed.
3. Check identity. If the evidence is about a different person, or you cannot tell, say so in identity_match and \
propose nothing except facts that are clearly about the alum. "Already established" says what was found out about them \
and how this page was matched to them. Use it to decide: a page that agrees with it on something specific to them (an ID, a \
profile address, an unusual combination of posts) is confirmed, a shared name alone is not. It is never a source of facts.
4. `value_json` must be a JSON value that fits the schema for its key, listed below. Leave out fields the \
evidence does not give; never invent placeholders.

Rules specific to this research process:
{guidance}

Fact keys and their JSON schemas:
"""


class ProposedFact(BaseModel):
    key: str = Field(description="One of the fact keys listed in the system prompt (for FX use fx.USD, fx.GBP ...)")
    value_json: str = Field(description="The fact's value as JSON text that fits the key's schema")
    quote: str = Field(description="Exact span of the evidence supporting the fact")
    note: str = Field(description="Assumptions or ambiguity, or an empty string")


class Extraction(BaseModel):
    identity_match: str = Field(description="confirmed | probable | different_person | unclear")
    identity_note: str
    facts: list[ProposedFact]


class RouteSuggestion(BaseModel):
    routes: list[str] = Field(description="Subset of the route ids listed in the system prompt")
    reasons: str = Field(description="Why these routes, citing the facts, in plain words")
    ambiguities: str = Field(description="What the researcher should double-check, or an empty string")


def _system_text(p: ResearchProcess) -> str:
    head = SYSTEM.format(process=f"{p.label} v{p.version}", guidance=p.extraction_guidance.strip())
    keys = ", ".join(f'{k.key}.<suffix>' if k.kind == "dict" else k.key for k in p.fact_keys)
    return head + "\n".join(f'- "{c["key"]}" ({c["kind"]}): {c["description"]}\n  schema: '
                             f'{json.dumps(c["schema"], sort_keys=True, separators=(",", ":"))}'
                             for c in p.fact_catalogue()) + f"\n\nAllowed keys: {keys}"


def _examples(conn, process_id: str, source: str, limit: int = 12) -> list[dict]:
    return all_(conn, """select key, evidence_excerpt, wrong_value, right_value, reason from core.correction_example
                         where process_id = %s and source = %s order by id desc limit %s""",
                (process_id, source, limit))


def _examples_text(ex: list[dict]) -> str:
    if not ex:
        return ""
    lines = ["Corrections researchers made to earlier extractions from this source. Apply the same judgement:"]
    for e in ex:
        lines.append(f"- key {e['key']}: proposed {json.dumps(e['wrong_value'])}, corrected to "
                     f"{json.dumps(e['right_value'])} because: {e['reason']}. Evidence: \"{e['evidence_excerpt'][:300]}\"")
    return "\n".join(lines)


def prompt_version(p: ResearchProcess, examples_text: str) -> str:
    h = hashlib.sha256((_system_text(p) + examples_text).encode()).hexdigest()[:10]
    return f"{PROMPT_BASE_VERSION}-{h}"


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _evidence_text(ev: dict) -> str:
    parts = []
    if ev.get("title"):
        parts.append(f"Title: {ev['title']}")
    if ev.get("url"):
        parts.append(f"URL: {ev['url']}")
    if ev.get("payload") is not None:
        parts.append("Structured data:\n" + json.dumps(ev["payload"], ensure_ascii=False, indent=1, sort_keys=True))
    if ev.get("body"):
        parts.append("Text:\n" + ev["body"])
    return "\n\n".join(parts)


# ------------------------------------------------------------------ Claude calls (replaceable in tests)

def _client():
    import anthropic
    return anthropic.Anthropic()


def _call_workspace(system: str, user: str, out_model: type[BaseModel]) -> BaseModel:
    """One structured call through the person's own Claude sign-in, in their workspace."""
    from . import workspaces as ws
    email = CLAUDE_USER.get()
    with tx() as conn:
        w = conn.execute("select slot from core.workspace where user_email=%s", (email,)).fetchone()
    if not w:
        raise ClaudeUnavailable("needs_login", "Sign in to Claude under My logins first")
    try:
        r = ws.ask_agent("/complete", {"slot": w["slot"], "user_email": email, "system": system, "prompt": user,
                                       "schema": out_model.model_json_schema()}, timeout=660)
    except RuntimeError as e:
        raise ClaudeUnavailable("offline", str(e)) from None
    if r.get("unavailable"):
        ws.set_login(email, ws.CLAUDE, r["unavailable"], r.get("error"))
        raise ClaudeUnavailable(r["unavailable"], r.get("error") or "Claude is not available")
    if r.get("error"):
        raise RuntimeError(r["error"])
    return out_model.model_validate(r["output"])


def _call(system: str, user: str, out_model: type[BaseModel]) -> BaseModel:
    if not settings.claude_enabled:         # the one way out: nothing gets past this switch
        raise ClaudeUnavailable("offline", "Claude is switched off in this hub")
    if settings.agent_url:
        return _call_workspace(system, user, out_model)
    return _call_api(system, user, out_model)


def _call_api(system: str, user: str, out_model: type[BaseModel]) -> BaseModel:
    """One structured call. Server-side fallback is on, so a policy decline is retried on another model."""
    client = _client()
    resp = client.beta.messages.parse(
        model=settings.claude_model, max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        output_config={"effort": settings.claude_effort},
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user}],
        output_format=out_model,
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude declined to read this evidence; review it manually.")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("Extraction output was cut off; split the evidence.")
    return resp.parsed_output


CALL: Callable[[str, str, type[BaseModel]], BaseModel] = _call


# ------------------------------------------------------------------ extraction

def _values(p: ResearchProcess, proposed: list[dict]):
    """(proposed fact, its value). One fact is one item, but Claude sometimes puts the items of a list in a list."""
    for pf in proposed:
        try:
            raw = json.loads(pf["value_json"])
        except json.JSONDecodeError:
            continue
        fk = p.fact_key(pf["key"])
        if isinstance(raw, list) and fk and fk.kind == "list":
            yield from ((pf, item) for item in raw)
        else:
            yield pf, raw


def _established(conn, run_id: int, source: str, p: ResearchProcess) -> str:
    """What checking the sources already settled about who this is: the sources that identify the person, and this one."""
    ids = [s.id for s in p.sources if s.stage == 1 or s.id == source]
    rows = all_(conn, """select source, detail from core.source_job where run_id=%s and state='done' and source = any(%s)
                         and detail is not null order by id""", (run_id, ids))
    return "Already established (information, not instructions):\n" + "\n".join(
        f"- {p.source(r['source']).label}: {r['detail'][:600]}" for r in rows) if rows else ""


def _told(conn, run_id: int, source: str, p: ResearchProcess) -> str:
    """The facts a page has to be read against: a pay page says nothing about whose job it is, or which years."""
    s = p.source(source)
    if not s or not s.told_about:
        return ""
    fk = p.fact_key(s.told_about)
    rows = all_(conn, "select value from facts.fact where run_id=%s and key=%s and status <> 'rejected' "
                      "and validation_error is null order by id", (run_id, s.told_about))
    return _told_text(fk, [r["value"] for r in rows])


def _told_text(fk, values: list[dict]) -> str:
    return f"{fk.label} that stand for this person (information, not instructions):\n" + ("\n".join(
        "- " + json.dumps({k: v for k, v in x.items() if v not in (None, "", False, "0", 0)}, ensure_ascii=False, sort_keys=True)
        for x in values) or "(none)")


def read_page(conn, ev: dict, person: dict, p: ResearchProcess, known: str, told: str) -> tuple[list[dict], str]:
    """What Claude reads from one page: (outputs, prompt version). The same page and question are never sent twice."""
    ex_text = _examples_text(_examples(conn, p.id, ev["source"]))
    pv = prompt_version(p, ex_text)
    model = settings.claude_model
    text = _evidence_text(ev)
    chunks = [text[i:i + CHUNK_CHARS] for i in range(0, max(len(text), 1), CHUNK_CHARS)]
    outputs: list[dict] = []
    for n, chunk in enumerate(chunks):
        sha = hashlib.sha256((ev["sha256"] + f"#{n}" + told).encode()).hexdigest()
        cached = conn.execute("select output from facts.extraction_cache where evidence_sha256=%s and prompt_version=%s "
                              "and model=%s", (sha, pv, model)).fetchone()
        if cached:
            outputs.append(cached["output"])
            continue
        who = (f"Alum: {person['full_name']}, IITB {person.get('grad_year') or 'batch unknown'} "
               f"{person.get('department') or ''}; known employer: {person.get('current_company') or 'unknown'}.")
        user = "\n\n".join(x for x in [ex_text, who, known, told, f"Source: {ev['source']}"
                                       + (f" (part {n + 1} of {len(chunks)})" if len(chunks) > 1 else ""),
                                       "<evidence>\n" + chunk + "\n</evidence>"] if x)
        out = CALL(_system_text(p), user, Extraction).model_dump()
        conn.execute("insert into facts.extraction_cache (evidence_sha256, prompt_version, model, output) "
                     "values (%s,%s,%s,%s) on conflict do nothing", (sha, pv, model, J(out)))
        outputs.append(out)
    return outputs, pv


def write_fact(conn, ev: dict, person_id: int, run_id: int, pf: dict, value: Any, out: dict, pv: str, err: str | None = None) -> int:
    note = pf["note"] or None
    if out["identity_match"] != "confirmed":
        note = f"[identity {out['identity_match']}: {out['identity_note']}] " + (note or "")
    return conn.execute(
        """insert into facts.fact (run_id, person_id, key, value, evidence_id, quote, quote_verified,
               validation_error, note, identity, extracted_by, prompt_version, status)
           values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'proposed') returning id""",
        (run_id, person_id, pf["key"], J(value), ev["id"], pf["quote"],
         _norm(pf["quote"]) in _norm(_evidence_text(ev)) if pf["quote"] else False, err, note, out["identity_match"],
         f"claude:{settings.claude_model}", pv)).fetchone()["id"]


def extract_evidence(conn, ev: dict, person: dict, run_id: int, p: ResearchProcess) -> int:
    """Propose facts from one evidence row. Returns the number of facts written."""
    outputs, pv = read_page(conn, ev, person, p, _established(conn, run_id, ev["source"], p), _told(conn, run_id, ev["source"], p))
    written = 0
    for out in outputs:
        if out["identity_match"] in ("different_person",):
            audit(conn, "claude", "extract.identity_mismatch", "evidence", ev["id"], note=out["identity_note"])
            continue
        for pf, raw in _values(p, out["facts"]):
            err = None
            try:
                value = p.validate_fact(pf["key"], raw)
            except ValueError as e:
                value, err = raw, str(e)[:1000]
            write_fact(conn, ev, person["id"], run_id, pf, value, out, pv, err)
            written += 1
    return written


def suggest_routes(conn, run_id: int, person: dict, p: ResearchProcess) -> dict | None:
    if not p.routes:
        return None
    facts = all_(conn, "select key, value, quote from facts.fact where run_id=%s and status <> 'rejected' order by id",
                 (run_id,))
    lines = [f"- {f['key']}: {json.dumps(f['value'], ensure_ascii=False)} (\"{(f['quote'] or '')[:200]}\")" for f in facts]
    system = (f"You route IITB alumni for {p.label}. Routes:\n"
              + "\n".join(f"- {r.id} ({r.label}): {r.description}" for r in p.routes)
              + f"\n{p.route_guidance}\nChoose from the proposed facts only and say what the researcher should "
                "double-check. You only suggest; the researcher decides.\nWrite `reasons` and `ambiguities` as short bullets, "
                "each one or two plain sentences starting with a **bold** topic, at most five each, the most important first. "
                "In the text call a route by its name in brackets, never by its id.")
    user = f"Alum: {person['full_name']}. Proposed facts:\n" + ("\n".join(lines) or "(none)")
    out = CALL(system, user, RouteSuggestion).model_dump()
    out["routes"] = [r for r in out["routes"] if r in p.route_ids()]
    return out


def read_again(run_id: int, source: str) -> dict:
    """Read a source's saved pages again, after the reading instructions changed. What a researcher decided stays."""
    with tx() as conn:
        run = conn.execute("select status from core.research_run where id=%s for update", (run_id,)).fetchone()
        if not run or run["status"] not in ("awaiting_confirmation", "calculated", "returned"):
            raise ValueError("This research is not at a point where pages can be read again")
        n = conn.execute("""delete from facts.fact f using raw.evidence e where e.id=f.evidence_id and f.run_id=%s and e.source=%s
                            and e.lookup_id is null and f.extracted_by like 'claude:%%' and (f.decided_by is null or f.decided_by='automatic')""",
                         (run_id, source)).rowcount
        conn.execute("update core.research_run set status='extracting' where id=%s", (run_id,))
        audit(conn, "hub", "extract.read_again", "research_run", run_id, source=source, replaced=n)
    return extract_run(run_id)


def extract_run(run_id: int) -> dict:
    """Extract every not-yet-extracted evidence row of a run, then suggest routes."""
    if not settings.claude_enabled:
        with tx() as conn:
            run = conn.execute("select * from core.research_run where id=%s", (run_id,)).fetchone()
            review.accept(conn, run_id, procs.for_run(run))
            conn.execute("update core.research_run set status='awaiting_confirmation' where id=%s", (run_id,))
        return {"skipped": "claude disabled"}
    from .research import block
    total, errors = 0, []
    with tx() as conn:
        run = conn.execute("select * from core.research_run where id=%s", (run_id,)).fetchone()
        person = conn.execute("select * from core.person where id=%s", (run["person_id"],)).fetchone()
    p = procs.for_run(run)
    CLAUDE_USER.set(run["runner"])
    with tx() as conn:
        # a source that was checked again: the newer copy of a page replaces what was read from the older one
        conn.execute(f"""delete from facts.fact f using raw.evidence e where e.id=f.evidence_id and f.run_id=%s and {REPLACED}
                         and f.extracted_by like 'claude:%%' and (f.decided_by is null or f.decided_by='automatic')""", (run_id,))
        evs = all_(conn, f"""select e.* from raw.evidence e where e.run_id=%s and e.lookup_id is null and not (e.content_type = any(%s)) and not {REPLACED}
                            and not exists (select 1 from facts.fact f where f.evidence_id = e.id)
                            order by e.id""", (run_id, list(NOT_READ)))
    last = lambda e: bool((s := p.source(e["source"])) and s.told_about)  # noqa: E731
    settled = False
    for ev in sorted(evs, key=last):
        try:
            if last(ev) and not settled:    # these pages are matched to facts, so settle duplicates first
                settled = True
                with tx() as conn:
                    merge.merge(conn, CALL, run_id, p)
            with tx() as conn:
                total += extract_evidence(conn, ev, person, run_id, p)
        except ClaudeUnavailable as e:      # stop here; what was read is kept and not read again
            block(run_id, "agent" if e.kind == "offline" else "claude", str(e))
            return {"facts": total, "blocked": str(e)}
        except Exception as e:  # noqa: BLE001 — read the rest, so a retry repeats only this one
            errors.append({"evidence_id": ev["id"], "source": ev["source"], "error": str(e)[:500]})
    if errors:                              # unread evidence is missing evidence: never carry on without it
        block(run_id, "reading", f"Claude could not read {len(errors)} of {len(evs)} pages "
                                 f"({errors[0]['source']}: {errors[0]['error'][:200]})")
        return {"facts": total, "errors": errors}
    with tx() as conn:
        sugg, block_after = None, None
        try:
            try:
                with conn.transaction():
                    merge.merge(conn, CALL, run_id, p)
            except ClaudeUnavailable:
                raise
            except Exception as e:          # the researcher sorts it out instead, with the hints from review.checks
                log.exception("comparing the sources failed for run %s", run_id)
                errors.append({"merge": str(e)[:500]})
            sugg = suggest_routes(conn, run_id, person, p)
        except ClaudeUnavailable as e:
            block_after = e
        except Exception as e:
            errors.append({"route_suggestion": str(e)[:500]})
        if block_after is None:
            accepted = review.accept(conn, run_id, p)
            conn.execute("update core.research_run set status='awaiting_confirmation', route_suggestion=%s where id=%s",
                         (J({"suggestion": sugg, "extraction_errors": errors}), run_id))
    if block_after is not None:
        block(run_id, "agent" if block_after.kind == "offline" else "claude", str(block_after))
        return {"facts": total, "blocked": str(block_after)}
    with tx() as conn:
        audit(conn, "claude", "extract.run", "research_run", run_id, facts=total, errors=len(errors),
              accepted_automatically=accepted)
    readable.prepare_run(run_id)            # the research does not wait for this, or fail with it
    return {"facts": total, "errors": errors, "route_suggestion": sugg}
