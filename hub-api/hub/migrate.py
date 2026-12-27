"""Apply migrations/NNN_*.sql in order, once each."""
from __future__ import annotations

from pathlib import Path

from .db import tx

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"


def migrate() -> list[str]:
    applied: list[str] = []
    with tx() as conn:
        conn.execute("select pg_advisory_xact_lock(4242)")
        exists = conn.execute("select to_regclass('core.schema_migration') is not null as e").fetchone()["e"]
        done = set()
        if exists:
            done = {r["version"] for r in conn.execute("select version from core.schema_migration").fetchall()}
        for f in sorted(MIGRATIONS.glob("*.sql")):
            v = f.name.split("_", 1)[0]
            if v in done:
                continue
            conn.execute(f.read_text())
            conn.execute("insert into core.schema_migration (version) values (%s) on conflict do nothing", (v,))
            applied.append(f.name)
    return applied


if __name__ == "__main__":
    print(migrate() or "up to date")
