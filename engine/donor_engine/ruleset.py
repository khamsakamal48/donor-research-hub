"""Versioned rulesets. Every constant the engine uses is looked up here by ID, so each graph node
can name the rule (and its SOP clause or [PROPOSED] tag) that produced it."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

RULESET_DIR = Path(__file__).resolve().parent.parent / "rulesets"
if not RULESET_DIR.exists():  # installed wheel: rulesets are packaged inside donor_engine/
    RULESET_DIR = Path(__file__).resolve().parent / "rulesets"

TAGS = {"SOP", "PROPOSED", "SOP-GAP"}


def _dec(v: Any) -> Any:
    """Convert every float/int in a YAML value to Decimal so arithmetic is exact."""
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return Decimal(str(v))
    if isinstance(v, list):
        return [_dec(x) for x in v]
    if isinstance(v, dict):
        return {k: _dec(x) for k, x in v.items()}
    return v


@dataclass(frozen=True)
class Rule:
    id: str
    value: Any
    tag: str
    ref: str
    text: str

    def as_dict(self) -> dict:
        return {"id": self.id, "tag": self.tag, "ref": self.ref, "text": self.text}


class Ruleset:
    def __init__(self, raw: dict, source_bytes: bytes):
        self.version: str = str(raw["version"])
        self.status: str = raw.get("status", "draft")
        self.approved_by = raw.get("approved_by")
        self.hash = hashlib.sha256(source_bytes).hexdigest()[:16]
        self.rules: dict[str, Rule] = {}
        for rid, r in raw["rules"].items():
            if r["tag"] not in TAGS:
                raise ValueError(f"rule {rid}: unknown tag {r['tag']!r}")
            self.rules[rid] = Rule(rid, _dec(r["value"]), r["tag"], r["ref"], r["text"].strip())

    @classmethod
    def load(cls, version: str = "1.0") -> "Ruleset":
        path = RULESET_DIR / f"v{version}.yaml"
        data = path.read_bytes()
        return cls(yaml.safe_load(data), data)

    @classmethod
    def from_text(cls, text: str) -> "Ruleset":
        return cls(yaml.safe_load(text), text.encode())

    def __getitem__(self, rid: str) -> Rule:
        try:
            return self.rules[rid]
        except KeyError:
            raise KeyError(f"ruleset v{self.version} has no rule {rid!r}") from None

    def v(self, rid: str) -> Any:
        return self[rid].value

    def describe(self) -> dict:
        return {"version": self.version, "hash": self.hash, "status": self.status,
                "approved_by": self.approved_by,
                "rules": {rid: {**r.as_dict(), "value": _jsonable(r.value)} for rid, r in self.rules.items()}}


def _jsonable(v: Any) -> Any:
    if isinstance(v, Decimal):
        return format(v.normalize(), "f")
    if isinstance(v, list):
        return [_jsonable(x) for x in v]
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    return v
