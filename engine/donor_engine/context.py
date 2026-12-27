"""Shared state for one calculation: facts, ruleset, graph, and the flags collected on the way."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from .facts import Facts, Money
from .graph import CRORE, Graph, fmt_money
from .ruleset import Ruleset


class MissingInput(Exception):
    def __init__(self, what: str):
        super().__init__(what)
        self.what = what


@dataclass
class Flag:
    severity: str          # red_flag | gap | sop_gap | info
    text: str
    node: str | None = None

    def as_dict(self) -> dict:
        return {"severity": self.severity, "text": self.text, "node": self.node}


@dataclass
class Ctx:
    facts: Facts
    rs: Ruleset
    g: Graph
    flags: list[Flag] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    @property
    def year(self) -> int:
        return self.facts.as_of.year

    def flag(self, severity: str, text: str, node: str | None = None) -> None:
        self.flags.append(Flag(severity, text, node))

    def fx(self, currency: str) -> Decimal:
        if currency == "INR":
            return Decimal(1)
        rate = self.facts.fx.get(currency)
        if rate is None:
            raise MissingInput(f"FX rate INR per {currency}")
        return rate.inr_per_unit

    def fx_ref(self, currency: str) -> list[str]:
        r = self.facts.fx.get(currency)
        return [r.ref] if r and r.ref else []

    def to_cr(self, m: Money) -> Decimal:
        """Money in any currency → INR crore at today's rate."""
        return m.amount * self.fx(m.currency) / CRORE

    def to_usd(self, m: Money) -> Decimal:
        if m.currency == "USD":
            return m.amount
        return m.amount * self.fx(m.currency) / self.fx("USD")

    def money_working(self, m: Money) -> str:
        if m.currency == "INR":
            return fmt_money(m.amount, "INR")
        return f"{fmt_money(m.amount, m.currency)} × ₹{self.fx(m.currency)}/{m.currency}"

    @staticmethod
    def refs(*items) -> list[str]:
        out: list[str] = []
        for it in items:
            if it is None:
                continue
            r = getattr(it, "ref", None)
            if r:
                out.append(r)
        return out
