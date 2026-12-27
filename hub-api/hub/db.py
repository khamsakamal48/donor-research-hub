"""Postgres access (psycopg 3, dict rows). One pool per process."""
from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Any, Iterator

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from .config import settings

_pool: ConnectionPool | None = None


def pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(settings.database_url, min_size=1, max_size=10,
                               kwargs={"row_factory": dict_row, "autocommit": False}, open=True)
    return _pool


def close() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def tx() -> Iterator[Any]:
    """A connection in a transaction: committed on success, rolled back on error."""
    with pool().connection() as conn:
        with conn.transaction():
            yield conn


def one(conn, sql: str, params: Any = None) -> dict | None:
    return conn.execute(sql, params).fetchone()


def all_(conn, sql: str, params: Any = None) -> list[dict]:
    return conn.execute(sql, params).fetchall()


def J(v: Any) -> Jsonb:
    """Wrap a value for a jsonb column (Decimals and dates become strings)."""
    return Jsonb(json.loads(json.dumps(v, default=str)))


def audit(conn, actor: str, action: str, entity: str, entity_id: Any = None, **detail) -> None:
    conn.execute("insert into core.audit_log (actor, action, entity, entity_id, detail) values (%s,%s,%s,%s,%s)",
                 (actor, action, entity, None if entity_id is None else str(entity_id), J(detail)))
