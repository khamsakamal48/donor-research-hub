"""Conversation on graph nodes (self-improvement loop 2) and methodology proposals (loop 3).

Claude answers from the node, its inputs, the rules it used and the evidence quotes. It can explain
and point out a likely error; it cannot change a fact, a number or the ruleset. A "rule looks wrong"
thread opens a review item for the Head of Donor Relations."""
from __future__ import annotations

import json

from pydantic import BaseModel, Field

from ..db import J, all_, audit, one, tx
from . import extract


class NodeReply(BaseModel):
    answer: str = Field(description="Plain-English answer for a researcher, under 200 words")
    suspected_issue: str = Field(description="If an input or rule looks wrong, what and why; else empty")
    suggested_action: str = Field(description="none | correct_fact | refresh_source | review_rule")


class Proposal(BaseModel):
    title: str
    rule_id: str = Field(description="The ruleset rule id the proposal changes")
    current_value: str
    proposed_value: str
    rationale: str = Field(description="What the cases show, citing run ids, in plain words")
    risk: str = Field(description="What could go wrong if adopted")


def _node_context(run: dict, node_id: str) -> dict:
    nodes = {n["id"]: n for n in (run["result"] or {}).get("nodes", [])}
    if node_id not in nodes:
        raise KeyError(node_id)
    n = nodes[node_id]
    return {"node": n, "inputs": [nodes[i] for i in n["inputs"] if i in nodes],
            "used_by": [m["id"] for m in nodes.values() if node_id in m["inputs"]]}


def reply(thread_id: int, asker: str | None = None) -> str:
    extract.CLAUDE_USER.set(asker)
    with tx() as conn:
        t = one(conn, "select * from core.node_thread where id=%s", (thread_id,))
        run = one(conn, "select * from core.research_run where id=%s", (t["run_id"],))
        msgs = all_(conn, "select author, body from core.thread_message where thread_id=%s order by id", (thread_id,))
        ctx = _node_context(run, t["node_id"])
        fact_ids = [int(e.split(":")[1]) for n in [ctx["node"], *ctx["inputs"]] for e in n.get("evidence", [])
                    if e.startswith("fact:")]
        facts = all_(conn, """select f.id, f.key, f.value, f.quote, f.status, f.reason, e.source, e.url, e.title
                              from facts.fact f left join raw.evidence e on e.id = f.evidence_id
                              where f.id = any(%s) order by f.id""", (fact_ids,))
    from .. import process as procs
    d = procs.definition(run["process_id"], run["process_version"]) or {}
    system = (f"You explain one step of a donor-research calculation ({d.get('label', run['process_id'])}) to an IIT "
              "Bombay researcher. The calculation was made by a deterministic rules engine from facts researchers confirmed. Answer only from the node, its "
              "inputs, the rules (with their SOP or [PROPOSED] tags) and the evidence quotes given. If something looks "
              "wrong, say exactly which fact or rule and why. You cannot change numbers; suggest the action instead.")
    user = json.dumps({"kind": t["kind"], "node": ctx["node"], "inputs": ctx["inputs"], "used_by": ctx["used_by"],
                       "facts": facts, "conversation": msgs}, default=str, ensure_ascii=False, indent=1)
    out: NodeReply = extract.CALL(system, user, NodeReply)
    body = out.answer + (f"\n\nPossible issue: {out.suspected_issue}" if out.suspected_issue else "")
    with tx() as conn:
        conn.execute("insert into core.thread_message (thread_id, author, body) values (%s,'claude',%s)",
                     (thread_id, body))
        conn.execute("update core.node_thread set status='answered' where id=%s and status='open'", (thread_id,))
        if out.suggested_action == "review_rule" or t["kind"] == "rule_wrong":
            rules = [r["id"] for r in ctx["node"].get("rules", [])]
            conn.execute(
                """insert into core.review_item (process_id, kind, rule_id, title, body, evidence, created_by)
                   values (%s, 'rule_flag', %s, %s, %s, %s, %s)""",
                (run["process_id"], rules[0] if rules else None, f"Rule questioned on {ctx['node']['label']}",
                 (msgs[-1]["body"] if msgs else "") + "\n\nClaude: " + body,
                 J([{"run_id": t["run_id"], "node_id": t["node_id"], "thread_id": thread_id}]), t["created_by"]))
    return body


def propose(process_id: str, rule_id: str, actor: str) -> int:
    """Group the open flags and researcher overrides on one rule into a proposal for the Head of DR."""
    extract.CLAUDE_USER.set(actor)
    with tx() as conn:
        items = all_(conn, "select id, title, body, evidence from core.review_item where process_id=%s and rule_id=%s "
                           "and status='open' and kind in ('rule_flag','override_cluster','sop_gap') order by id",
                     (process_id, rule_id))
        rule = one(conn, "select yaml from core.ruleset where process_id=%s and status in ('approved','draft') "
                         "order by created_at desc limit 1", (process_id,))
    if not items:
        raise ValueError("No open flags on this rule")
    import yaml
    rdef = (yaml.safe_load(rule["yaml"])["rules"] or {}).get(rule_id) if rule else None
    system = ("You help the Head of Donor Relations at IIT Bombay maintain a net-worth methodology. Given one rule and "
              "the researchers' flags about it, propose one concrete change (or keep the rule and say why). Cite the "
              "run ids. Be conservative: wealth estimates should err low.")
    user = json.dumps({"rule_id": rule_id, "rule": rdef, "flags": items}, default=str, ensure_ascii=False, indent=1)
    p: Proposal = extract.CALL(system, user, Proposal)
    with tx() as conn:
        pid = conn.execute(
            """insert into core.review_item (process_id, kind, rule_id, title, body, evidence, proposed_change, status,
                   created_by) values (%s, 'proposal', %s, %s, %s, %s, %s, 'proposed', %s) returning id""",
            (process_id, rule_id, p.title, p.rationale + "\n\nRisk: " + p.risk, J([{"review_item": i["id"]} for i in items]),
             J({"rule_id": p.rule_id, "from": p.current_value, "to": p.proposed_value}), actor)).fetchone()["id"]
        conn.execute("update core.review_item set status='proposed' where id = any(%s)", ([i["id"] for i in items],))
        audit(conn, actor, "review.proposal", "review_item", pid, rule_id=rule_id)
    return pid
