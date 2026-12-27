"""The contract between the hub and a research process.

A research process is one swappable block: the stages a researcher sees, the sources to check, the facts to
extract, the routes, the result classes (bands), the versioned rules, the calculation and the brief. The hub
and the dashboard know nothing about net worth; they read everything from a `ResearchProcess` object.

To change the research process, publish a new package (or a new version of this one) that builds a
`ResearchProcess`, pass `research_process.conformance.check()`, and register it (see registry.py).
Old runs stay tied to the process id and version that produced them.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any, Callable, Literal

# How the dashboard fills a stage column. The process decides which stages exist, their order and labels.
#   person         the alum being researched
#   sources        one box per source checked (state, retry, re-login, paste)
#   facts          the data extracted from the sources, with confirmation status
#   source_summary one box per source: what was taken from it and which calculation steps used it
#   calc           calculation nodes whose `stage` is this stage id
#   result         result nodes (headline figure, classification, confidence ...)
StageKind = Literal["person", "sources", "facts", "source_summary", "calc", "result"]
# onprem: campus database connector · web: fixed look-up (rates, filings index) · agent: Claude driving a browser
# browser: scripted browser of process v1.0, now handled by the agent
Collector = Literal["onprem", "web", "browser", "agent"]
FactKind = Literal["list", "one", "dict"]


@dataclass(frozen=True)
class Stage:
    id: str
    label: str
    kind: StageKind
    description: str = ""
    # calc stages only: show the column only when one of these routes is confirmed (empty = whenever it has nodes)
    routes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Source:
    id: str
    label: str
    collector: Collector
    what: str                                   # what is pulled, in plain words
    always_required: bool = False
    required_for: frozenset[str] = frozenset()  # routes that make it required
    browser_account: str | None = None          # the logged-in account kind it needs (browser collectors)
    paste_fields: tuple[str, ...] = ()          # the form a researcher fills when the collector cannot reach it
    lane: str = "free"                          # display grouping: internal | subscription | free | signals
    stage: int = 2                              # 1 = establishes who the person is; 2 = starts once stage 1 is complete
    agent_group: str | None = None              # agent sources sharing a group are checked in one Claude session
    told_about: str = ""                         # fact key: its pages are read last, knowing these facts (pay pages and jobs)


@dataclass(frozen=True)
class Field:
    """One box of the form a researcher corrects a fact with. Nobody is asked to edit JSON."""
    name: str                    # key in the value; "" when the value itself is the text or yes/no
    label: str
    kind: Literal["text", "long", "year", "whole", "number", "percent", "money", "date", "yes_no", "choice", "lines"] = "text"
    help: str = ""
    required: bool = False
    options: tuple[tuple[str, str], ...] = ()    # choice: (value, what the researcher reads)
    more: bool = False           # rarely needed: kept under "More details"


@dataclass(frozen=True)
class FactKey:
    key: str                     # "roles"; dict keys are "<key>.<suffix>" (fx.USD)
    model: Any                   # pydantic model, or a plain type (str, bool, dict)
    kind: FactKind
    label: str                   # "Jobs"
    description: str             # one line, shown to researchers and to Claude
    example: Any                 # a valid value: the conformance kit validates it; the "Add fact" form starts from it
    used_in_calculation: bool = True
    example_key: str | None = None   # for dict kinds, the concrete key of the example (fx.USD)
    needs_review: bool = True        # False: cannot change the result, so the hub accepts it without a researcher
    fields: tuple[Field, ...] = ()   # the form, in order
    trusted_sources: tuple[str, ...] = ()   # source ids whose value is accepted as published (official FX rates)
    # The same thing found in several sources is counted once (hub: services/merge.py). `merge` = what else Claude should
    # know to tell entries apart; empty = this kind is not compared.
    merge: str = ""
    main_sources: tuple[str, ...] = ()       # where the person describes it themselves; accepted without a check
    merge_name: str = ""                     # field with the name to look for before saying a main source does not have it
    needs_check: Callable[[Any], bool] | None = None      # values that need a check wherever they come from (a pay figure)
    can_cover: Callable[[Any, Any], bool] | None = None   # (kept, other): could `kept` stand in for `other`?
    clashes: Callable[[Any, Any], bool] | None = None     # both counted would be double: never allowed beside a researcher's


@dataclass(frozen=True)
class Route:
    id: str
    label: str
    description: str             # what qualifies a person for this route (also given to Claude)


@dataclass(frozen=True)
class ResultClass:
    id: str                      # the value `classification` takes ("A", "Below Band C")
    label: str
    description: str = ""
    tone: str = "neutral"        # styling hint: top | high | mid | low | watch | none


@dataclass(frozen=True)
class Lookup:
    """A detail a researcher can ask Claude to find for one fact: the pay of a job. Claude only suggests it."""
    about: str                   # key of the fact it is asked for ("roles")
    finds: str                   # key of the fact it may give ("pay")
    source: str                  # source id the pages are saved under
    blanks: Callable[[dict, list[dict], int, bool], list[dict]]
    # (result, facts {id, key, value, status, decided_by}, year, searched) → [{fact_id, why, needs?, suggested_fact_id?, ...}]
    # (found value, value asked about, everything it could be about) → the value, or None if it is for something else or could be
    # for more than one of them. The last is left out for a value that was found for this very one.
    fit: Callable[..., Any | None]
    better: Callable[[Any], tuple]               # sorts found values, best first
    same: Callable[[Any, Any], bool]             # is this the figure that was already thrown out?
    # (result before, result after) → the main reason the total moves, when it is not simply the detail itself
    why_moved: Callable[[dict, dict], str | None]
    stand_in: Callable[[Any], bool]              # is this figure for something similar? Only a researcher's instruction allows it
    # (instruction) → what the reader of the saved page is told when the researcher asked for something particular
    reading: Callable[[str], str]


@dataclass(frozen=True)
class SummaryField:
    """A field of the calculation result the dashboard shows in the Banding table and the result card."""
    key: str                     # key in the result dict
    label: str
    format: Literal["crore", "text", "class", "number", "bool"] = "text"
    primary: bool = False        # the headline figure
    note: str = ""               # what it means, in plain words. No rule figures: they can change on Methodology


@dataclass(frozen=True)
class RuleTags:
    """What the ruleset's tags mean. Rules are YAML: {version, status, approved_by, rules: {id: {value, tag, ref, text}}}."""
    approved: tuple[str, ...]    # tags that are settled policy (SOP)
    proposed: tuple[str, ...]    # values the methodology owner still has to confirm
    open_question: tuple[str, ...]   # gaps that need a ruling; each starts as a review item


@dataclass(frozen=True)
class ExampleCase:
    """A worked case the conformance kit runs: confirmed facts → the expected classification."""
    name: str
    routes: tuple[str, ...]
    facts: tuple[tuple[str, Any], ...]          # (key, value) pairs, in order
    expect_classification: str | None = None


@dataclass
class CalcInput:
    person_name: str
    as_of: date
    routes: list[str]
    facts: list[dict]            # confirmed rows: {id, key, value}; ordered by id inside calculate
    source_status: dict[str, str]
    required_sources: list[str]
    ruleset_text: str


@dataclass
class BriefInput:
    run: dict
    person: dict
    facts: list[dict]            # confirmed rows joined to evidence (source, url, title)
    jobs: list[dict]
    log: list[dict]


@dataclass(frozen=True)
class ResearchProcess:
    id: str                      # stable across versions: "hni-networth"
    version: str                 # "1.0"; a new version for any change to stages, sources, keys or code
    label: str
    description: str
    stages: tuple[Stage, ...]
    sources: tuple[Source, ...]
    fact_keys: tuple[FactKey, ...]
    routes: tuple[Route, ...]
    result_classes: tuple[ResultClass, ...]
    summary_fields: tuple[SummaryField, ...]
    rule_tags: RuleTags
    extraction_guidance: str     # process-specific rules appended to the hub's evidence-reader prompt
    route_guidance: str          # how to choose routes (Claude only suggests; the researcher confirms)
    # code
    calculate: Callable[[CalcInput], dict]
    load_ruleset: Callable[[str], Any]             # text → object with .version .hash .status .rules{id: .tag .text .ref} .describe()
    ruleset_files: Callable[[], list[str]]         # the YAML texts shipped with this version
    render_brief: Callable[[BriefInput, "ResearchProcess"], tuple[str, str]]   # → (filename, markdown)
    summarize_fact: Callable[[str, Any], str]      # one line for tables and the Banding summary
    examples: tuple[ExampleCase, ...] = ()
    # what the database team should change in the donor database after the research (see hni_networth/record.py)
    record_source: str = ""      # the source id that is the donor database
    record_updates: Callable[[list[dict], dict | None], list[dict]] | None = None
    # what a fact is about ("Google, Director"), to recognise it in a later run. None: not comparable
    fact_name: Callable[[str, Any], str | None] | None = None
    # duplicates and contradictions to point out to the researcher: rows {id, key, value, source} → {id: [sentence]}
    compare_facts: Callable[[list[dict]], dict[int, list[str]]] | None = None
    # the calculation in plain words, shown beside the picture: (result, facts {id, key, value}) → steps
    # {id, title, text, lines: [{label, how, value, node}], notes: [str], nodes: [node ids and "fact:<id>"], method?: note id}.
    # Every node except the source boxes belongs to a step, so clicking any box finds its text.
    explain: Callable[[dict, list[dict]], list[dict]] | None = None
    # one-page summaries of a method, from the rules in force: ruleset → [{id, title, status, approved, summary,
    # sections: [{title, text, id?, tag?, table?: {head, rows}, after?}]}]
    method_notes: Callable[[Any], list[dict]] | None = None
    lookup: Lookup | None = None
    # derived
    _keys: dict = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self):
        object.__setattr__(self, "_keys", {k.key: k for k in self.fact_keys})

    # ---------------------------------------------------------------- lookups
    @property
    def ref(self) -> str:
        return f"{self.id}@{self.version}"

    def source(self, sid: str) -> Source | None:
        return next((s for s in self.sources if s.id == sid), None)

    def fact_key(self, key: str) -> FactKey | None:
        k = self._keys.get(key)
        if k is None and "." in key:
            k = self._keys.get(key.split(".", 1)[0])
            if k is not None and k.kind != "dict":
                k = None
        return k

    def required_sources(self, routes) -> list[str]:
        r = set(routes)
        return [s.id for s in self.sources if s.always_required or (s.required_for & r)]

    def route_ids(self) -> set[str]:
        return {r.id for r in self.routes}

    # ---------------------------------------------------------------- facts
    def validate_fact(self, key: str, value: Any) -> Any:
        """Normalise a fact value to its key's model. Raises ValueError with a readable message."""
        from pydantic import BaseModel, TypeAdapter
        fk = self.fact_key(key)
        if fk is None:
            raise ValueError(f"Unknown fact key {key!r}")
        try:
            if isinstance(fk.model, type) and issubclass(fk.model, BaseModel):
                return fk.model.model_validate(value).model_dump(mode="json", exclude_none=True)
            return TypeAdapter(fk.model).validate_python(value)
        except Exception as e:  # pydantic ValidationError → plain message
            raise ValueError(str(e)) from None

    def fact_catalogue(self) -> list[dict]:
        from pydantic import BaseModel, TypeAdapter
        out = []
        for k in self.fact_keys:
            m = k.model
            schema = m.model_json_schema() if isinstance(m, type) and issubclass(m, BaseModel) else \
                TypeAdapter(m).json_schema()
            out.append({"key": k.key, "kind": k.kind, "label": k.label, "description": k.description,
                        "example": k.example, "example_key": k.example_key or k.key,
                        "used_in_calculation": k.used_in_calculation, "needs_review": k.needs_review,
                        "fields": [{**asdict(x), "options": [list(o) for o in x.options]} for x in k.fields],
                        "schema": schema})
        return out

    # ---------------------------------------------------------------- what the dashboard reads
    def definition(self) -> dict:
        """Everything the dashboard needs to draw this process. Stored with each registered version, so runs
        made under a version that is later uninstalled still render."""
        return {
            "id": self.id, "version": self.version, "label": self.label, "description": self.description,
            "stages": [{"id": s.id, "label": s.label, "kind": s.kind, "description": s.description,
                        "routes": list(s.routes)} for s in self.stages],
            "sources": [{"id": s.id, "label": s.label, "collector": s.collector, "what": s.what, "lane": s.lane,
                         "always_required": s.always_required, "required_for": sorted(s.required_for),
                         "browser_account": s.browser_account, "stage": s.stage, "paste_fields": list(s.paste_fields)}
                        for s in self.sources],
            "fact_keys": self.fact_catalogue(),
            "routes": [{"id": r.id, "label": r.label, "description": r.description} for r in self.routes],
            "result_classes": [{"id": c.id, "label": c.label, "description": c.description, "tone": c.tone}
                               for c in self.result_classes],
            "summary_fields": [{"key": f.key, "label": f.label, "format": f.format, "primary": f.primary, "note": f.note}
                               for f in self.summary_fields],
            "rule_tags": {"approved": list(self.rule_tags.approved), "proposed": list(self.rule_tags.proposed),
                          "open_question": list(self.rule_tags.open_question)},
        }


# Keys every calculation result must carry. Anything else the process returns is stored and shown as-is.
# Optional: "explains" = {summary field key: node id} — the node the dashboard opens when that figure is clicked;
# "flags" items are {severity, text, node}. "incomplete" = a short label ("Pay needed") when there is no usable result yet:
# the research then stays with the researcher and is not counted as ready. "headline_note" = a caution shown with the figure.
RESULT_KEYS = ("result_hash", "facts_hash", "ruleset", "classification", "headline_value", "confidence",
               "nodes", "flags")
# Keys every graph node must carry.
NODE_KEYS = ("id", "kind", "label", "stage", "inputs", "rules", "evidence")
