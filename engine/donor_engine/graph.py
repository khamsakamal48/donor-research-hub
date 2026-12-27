"""The calculation graph. Every number the engine produces is a node; the UI renders this list as-is,
so what the researcher sees is exactly the calculation that ran."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from .ruleset import Ruleset

Kind = Literal["input", "calc", "result", "heuristic", "flag", "missing", "info"]
Liquidity = Literal["LIQUID", "SEMI", "PAPER"]

CRORE = Decimal(10_000_000)


def q(d: Decimal | None, places: str = "0.01") -> str | None:
    """Deterministic display rounding (half-up)."""
    if d is None:
        return None
    return format(d.quantize(Decimal(places), rounding=ROUND_HALF_UP), "f")


def fmt_cr(d: Decimal | None) -> str:
    return "—" if d is None else f"₹{q(d)} Cr"


def fmt_money(amount: Decimal, currency: str) -> str:
    sym = {"USD": "$", "INR": "₹", "GBP": "£", "EUR": "€"}.get(currency, currency + " ")
    if currency == "INR" and abs(amount) >= CRORE:
        return f"₹{q(amount / CRORE)} Cr"
    return f"{sym}{amount.quantize(Decimal('1'), rounding=ROUND_HALF_UP):,}"


def fmt_pct(d: Decimal) -> str:
    return f"{q(d * 100, '0.1')}%"


@dataclass
class Node:
    id: str
    kind: Kind
    label: str
    group: str                       # which component / stage the node belongs to (UI lane)
    value: Decimal | None = None     # INR crore for money nodes, otherwise a plain number
    unit: str = "INR_CR"             # INR_CR | ratio | years | text | USD | band
    display: str | None = None       # human-readable value
    formula: str | None = None       # symbolic, e.g. "post_tax = gross × tax_factor"
    working: str | None = None       # the same with numbers, e.g. "$420,000 × 0.55 = $231,000"
    inputs: list[str] = field(default_factory=list)
    rules: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    liquidity: Liquidity | None = None
    notes: list[str] = field(default_factory=list)

    def as_dict(self, rs: Ruleset) -> dict[str, Any]:
        return {
            "id": self.id, "kind": self.kind, "label": self.label, "group": self.group,
            "value": q(self.value, "0.0001") if isinstance(self.value, Decimal) else self.value,
            "unit": self.unit, "display": self.display, "formula": self.formula, "working": self.working,
            "inputs": self.inputs,
            "rules": [{**rs[r].as_dict()} for r in self.rules],
            "evidence": sorted(set(self.evidence)), "liquidity": self.liquidity, "notes": self.notes,
        }


class Graph:
    def __init__(self, rs: Ruleset):
        self.rs = rs
        self.nodes: dict[str, Node] = {}

    def add(self, node: Node) -> str:
        if node.id in self.nodes:
            raise ValueError(f"duplicate node id {node.id}")
        for i in node.inputs:
            if i not in self.nodes:
                raise ValueError(f"node {node.id} references unknown input {i}")
        for r in node.rules:
            self.rs[r]  # raises if the rule does not exist
        if node.display is None and node.unit == "INR_CR" and isinstance(node.value, Decimal):
            node.display = fmt_cr(node.value)
        self.nodes[node.id] = node
        return node.id

    def __getitem__(self, nid: str) -> Node:
        return self.nodes[nid]

    def value(self, nid: str) -> Decimal:
        v = self.nodes[nid].value
        assert isinstance(v, Decimal), nid
        return v

    def rules_used(self) -> list[str]:
        return sorted({r for n in self.nodes.values() for r in n.rules})

    def as_list(self) -> list[dict]:
        return [n.as_dict(self.rs) for n in self.nodes.values()]
