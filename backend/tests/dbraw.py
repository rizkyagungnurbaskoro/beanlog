"""Raw SQL for tests, on either backend (Phase 7B).

SQLite: a plain sqlite3 connection to the per-test file (no ORM, no guard).
PostgreSQL: psycopg connections. ``read`` uses the maintenance role (BYPASSRLS, read
only), the equivalent of a raw SQLite connection that sees every workspace. ``write``
uses the runtime role with the workspace context set for the transaction, so the write
bypasses the service layer but not the database (constraints, triggers and RLS).

Placeholders are written as ``?`` and translated for psycopg.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator, Sequence

from sqlalchemy.engine import make_url

from app.core.config import get_settings



def is_pg() -> bool:
    return get_settings().database_backend == "postgresql"


def _pg_dsn(url: str) -> str:
    u = make_url(url)
    return f"host={u.host} port={u.port} dbname={u.database} user={u.username} password={u.password}"


_SQLITE_UUID = "substr(lower(hex(randomblob(18))),1,36)"


def _sql(sql: str) -> str:
    if not is_pg():
        return sql
    # Test fixtures write fresh public ids with a SQLite expression; PostgreSQL has a native one.
    return sql.replace(_SQLITE_UUID, "gen_random_uuid()").replace("%", "%%").replace("?", "%s")


try:  # psycopg is a runtime dependency since Phase 7B
    import psycopg as _psycopg

    IntegrityError: tuple = (sqlite3.IntegrityError, _psycopg.IntegrityError)
except ImportError:  # pragma: no cover
    IntegrityError = (sqlite3.IntegrityError,)


def _sqlite_path() -> str:
    return make_url(get_settings().resolved_database_url).database


def read(sql: str, params: Sequence[Any] = ()) -> list[tuple]:
    if not is_pg():
        con = sqlite3.connect(_sqlite_path())
        try:
            return con.execute(sql, tuple(params)).fetchall()
        finally:
            con.close()
    import psycopg

    with psycopg.connect(_pg_dsn(get_settings().resolved_admin_database_url)) as con:
        return con.execute(_sql(sql), tuple(params)).fetchall()


class _Conn:
    def __init__(self, con: Any) -> None:
        self.con = con

    def execute(self, sql: str, params: Sequence[Any] = ()) -> Any:
        return self.con.execute(_sql(sql), tuple(params))


@contextmanager
def connect(workspace_id: int | None = 1) -> Iterator[_Conn]:
    """One transaction, committed on success (SQLite: foreign keys on)."""
    if not is_pg():
        con = sqlite3.connect(_sqlite_path())
        con.execute("PRAGMA foreign_keys=ON")
        try:
            yield _Conn(con)
            con.commit()
        finally:
            con.close()
        return
    import psycopg

    with psycopg.connect(_pg_dsn(get_settings().resolved_database_url)) as con:
        con.execute("SET TimeZone = 'UTC'")
        con.execute("SELECT set_config('beanlog.workspace_id', %s, true)", ("" if workspace_id is None else str(workspace_id),))
        from tests.auth_helpers import access_by_workspace

        if workspace_id in access_by_workspace:
            con.execute("SELECT public.bl_bind(%s)", (access_by_workspace[workspace_id],))
        yield _Conn(con)


def write(sql: str, params: Sequence[Any] = (), workspace_id: int | None = 1) -> None:
    with connect(workspace_id) as con:
        con.execute(sql, params)


class _Raw:
    """sqlite3-like connection: an implicit transaction that commit() ends, rollback()
    and close() discard; a failing statement undoes only itself (savepoint on PostgreSQL,
    statement atomicity on SQLite)."""

    def __init__(self, con: Any, pg: bool) -> None:
        self.con, self.pg = con, pg

    def execute(self, sql: str, params: Sequence[Any] = ()) -> Any:
        if not self.pg:
            return self.con.execute(sql, tuple(params))
        self.con.execute("SAVEPOINT dbraw")
        try:
            cur = self.con.execute(_sql(sql), tuple(params))
        except Exception:
            self.con.execute("ROLLBACK TO SAVEPOINT dbraw")
            raise
        self.con.execute("RELEASE SAVEPOINT dbraw")
        return cur

    def columns(self, table: str) -> list[str]:
        if not self.pg:
            return [r[1] for r in self.con.execute(f"PRAGMA table_info({table})")]
        rows = self.con.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name=%s "
            "ORDER BY ordinal_position", (table,),
        ).fetchall()
        return [r[0] for r in rows]

    def commit(self) -> None:
        self.con.commit()

    def rollback(self) -> None:
        self.con.rollback()

    def close(self) -> None:
        if self.pg:
            self.con.rollback()  # like sqlite3: uncommitted work is discarded
        self.con.close()


def raw(workspace_id: int = 1, role: str = "app") -> _Raw:
    """A raw connection that bypasses the service layer but not the database.

    SQLite: sqlite3 with foreign keys on. PostgreSQL: the runtime role (or, with
    ``role="owner"``, the schema owner, which holds every privilege but is still subject to
    FORCE ROW LEVEL SECURITY) with the workspace context pinned for the connection;
    constraints, triggers and RLS apply.
    """
    if not is_pg():
        con = sqlite3.connect(_sqlite_path())
        con.execute("PRAGMA foreign_keys=ON")
        return _Raw(con, False)
    import psycopg

    settings = get_settings()
    url = {"app": settings.resolved_database_url, "owner": settings.resolved_migration_database_url}[role]
    con = psycopg.connect(_pg_dsn(url), autocommit=True)
    con.execute("SET TimeZone = 'UTC'")
    con.execute("SELECT set_config('beanlog.workspace_id', %s, false)", (str(workspace_id),))
    con.autocommit = False
    if role == "app":
        from tests.auth_helpers import access_by_workspace

        con.execute("SELECT public.bl_bind(%s)", (access_by_workspace[workspace_id],))
    return _Raw(con, True)


# Portable ``pytest.raises(match=...)`` patterns for constraint kinds whose wording differs.
UNIQUE = r"UNIQUE|duplicate key value"
CHECK = r"CHECK|check constraint"


def refused() -> tuple:
    """Exceptions for a raw write the database refuses. On PostgreSQL the runtime role may
    lack the privilege outright (stronger than the trigger, which tests/test_pg_parity.py
    exercises as the schema owner)."""
    if not is_pg():
        return IntegrityError
    import psycopg

    return IntegrityError + (psycopg.errors.InsufficientPrivilege,)
