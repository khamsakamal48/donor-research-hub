"""The hub's view of the installed research processes (research_process.registry).

The hub never imports a process package directly. It asks for the active process (new research) or the
process a run was made under (everything after that), and reads stages, sources, keys and code from it."""
from __future__ import annotations

from research_process import ResearchProcess, registry

from .db import J, all_, one, tx


class NotInstalled(Exception):
    pass


def active() -> ResearchProcess:
    return registry.active()


def get(process_id: str, version: str) -> ResearchProcess:
    p = registry.get(process_id, version)
    if p is None:
        raise NotInstalled(f"Research process {process_id}@{version} is no longer installed. Its runs can be viewed; "
                           f"start a new version of the research to continue under the current process.")
    return p


def installed_or_none(process_id: str, version: str) -> ResearchProcess | None:
    return registry.get(process_id, version)


def for_run(run: dict) -> ResearchProcess:
    return get(run["process_id"], run["process_version"])


def installed() -> list[ResearchProcess]:
    return list(registry.installed().values())


def source_index() -> dict:
    """Every source id across installed processes → its definition (collectors are shared infrastructure)."""
    out = {}
    for p in installed():
        for s in p.sources:
            out.setdefault(s.id, s)
    return out


def definition(process_id: str, version: str) -> dict | None:
    """What the dashboard draws for a process version: from the installed package, else the stored copy."""
    p = registry.get(process_id, version)
    if p is not None:
        return {**p.definition(), "installed": True}
    with tx() as conn:
        r = one(conn, "select definition from core.process where id=%s and version=%s", (process_id, version))
    return {**r["definition"], "installed": False} if r else None


def sync() -> None:
    """Record every installed process version (so its runs still render if it is removed later) and load the
    rulesets it ships. Called at start-up."""
    from .services.research import seed_review
    with tx() as conn:
        conn.execute("update core.process set installed=false")
        for p in installed():
            conn.execute("""insert into core.process (id, version, label, definition) values (%s,%s,%s,%s)
                            on conflict (id, version) do update set label=excluded.label,
                                definition=excluded.definition, installed=true, last_seen=now()""",
                         (p.id, p.version, p.label, J(p.definition())))
            for text in p.ruleset_files():
                rs = p.load_ruleset(text)
                conn.execute("""insert into core.ruleset (process_id, version, hash, yaml, status, approved_by)
                                values (%s,%s,%s,%s,%s,%s)
                                on conflict (process_id, version) do update set hash=excluded.hash, yaml=excluded.yaml
                                where core.ruleset.status = 'draft'""",
                             (p.id, rs.version, rs.hash, text, rs.status, rs.approved_by))
                seed_review(conn, p, rs)


def ruleset_text(process_id: str, version: str) -> str:
    with tx() as conn:
        r = one(conn, "select yaml from core.ruleset where process_id=%s and version=%s", (process_id, version))
    if not r:
        raise NotInstalled(f"Ruleset {version} of {process_id} is not loaded")
    return r["yaml"]


def current_ruleset(conn, process_id: str) -> str | None:
    """The approved ruleset version for new calculations, else the newest one shipped."""
    r = one(conn, """select version from core.ruleset where process_id=%s and status='approved'
                     order by approved_at desc nulls last limit 1""", (process_id,))
    if r:
        return r["version"]
    r = one(conn, "select version from core.ruleset where process_id=%s order by created_at desc limit 1", (process_id,))
    return r["version"] if r else None


def all_definitions() -> list[dict]:
    with tx() as conn:
        return all_(conn, "select id, version, label, installed, first_seen, last_seen from core.process "
                          "order by id, first_seen")
