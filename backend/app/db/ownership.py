"""Workspace ownership of rows and public identifiers (Phase 7A, ADR-10).

Three layers keep one workspace's data away from another (docs/identity-and-workspaces.md):

1. Database triggers (migration ``9b2f6d1c7e45``): every owned row names an existing
   workspace, never changes it, and every foreign key points at a row of the same
   workspace.
2. This module: a request session is *bound* to one workspace. Every ORM SELECT,
   UPDATE and DELETE on an owned entity gets ``workspace_id = <bound>`` criteria
   (aliases, joins, subqueries and relationship loads included), new rows are stamped
   with the bound workspace, and a session that is neither bound nor explicitly marked
   as an operator (system) session refuses to touch owned tables at all.
3. Routes obtain a bound session only through ``app.identity.deps.WorkspaceDB``, whose
   workspace comes from the verified session's membership, never from the request.

The criteria are a safety net under explicit code, not a substitute for it: lookups by
id still go through each service's ``_get`` helper, and code that builds statements the
ORM cannot see (none today) must filter explicitly.
"""

from __future__ import annotations

import os
import re
import time
import uuid
from typing import Any, Optional

from sqlalchemy import event

from app.db.types import IdInteger, PublicId
from sqlalchemy.orm import (
    Mapped,
    ORMExecuteState,
    Session,
    declarative_mixin,
    mapped_column,
    with_loader_criteria,
)

WORKSPACE_KEY = "workspace_id"
SYSTEM_KEY = "system_session"


class WorkspaceContextError(RuntimeError):
    """Programming error: owned data accessed without a bound workspace, or a row
    from another workspace reached the unit of work. Surfaces as a logged 500."""


def new_public_id() -> str:
    """A UUIDv7 (RFC 9562) string: 48-bit Unix milliseconds + 74 random bits.

    Time-ordered, so PostgreSQL B-tree indexes stay compact (Phase 7B). Python 3.10
    has no ``uuid.uuid7``; this is the RFC layout written out.
    """
    ms = time.time_ns() // 1_000_000
    rand = int.from_bytes(os.urandom(10), "big")
    value = (ms & ((1 << 48) - 1)) << 80
    value |= 0x7 << 76  # version
    value |= ((rand >> 62) & 0xFFF) << 64  # rand_a (12 bits)
    value |= 0b10 << 62  # variant
    value |= rand & ((1 << 62) - 1)  # rand_b (62 bits)
    return str(uuid.UUID(int=value))


@declarative_mixin
class WorkspaceOwned:
    """Owned by exactly one workspace. The column is nullable in the SQLite DDL (it was
    added with ALTER TABLE); NOT NULL, existence and immutability are enforced by the
    ``trg_<table>_workspace_*`` triggers and by ``before_flush`` below."""

    workspace_id: Mapped[int] = mapped_column(
        IdInteger, nullable=True, index=True, sort_order=1000
    )


@declarative_mixin
class HasPublicId:
    """Globally unique, immutable UUIDv7 for future synchronisation. Never authorises
    anything: a row is only reachable inside its own workspace."""

    public_id: Mapped[str] = mapped_column(
        PublicId(), nullable=True, unique=True, index=True, default=new_public_id, sort_order=1001
    )


def bind_workspace(db: Session, workspace_id: int) -> None:
    """Bind ``db`` to one workspace for its lifetime. Rebinding to another is refused."""
    current = db.info.get(WORKSPACE_KEY)
    if current is not None and current != workspace_id:
        raise WorkspaceContextError("Session is already bound to another workspace.")
    if current is None and db.in_transaction() and db.get_bind().dialect.name == "postgresql":
        # PostgreSQL publishes the workspace to row-level security when a transaction
        # begins; binding later would leave the ORM and RLS disagreeing until commit.
        raise WorkspaceContextError("Bind the workspace before the session's first query.")
    db.info[WORKSPACE_KEY] = workspace_id


def mark_system(db: Session) -> None:
    """Operator session (migrations, maintenance, admin CLI, preview tooling, tests):
    may read and write every workspace, but new owned rows still need an explicit
    ``workspace_id``."""
    db.info[SYSTEM_KEY] = True


def bound_workspace(db: Session) -> Optional[int]:
    return db.info.get(WORKSPACE_KEY)


def _touches_owned(state: ORMExecuteState) -> bool:
    return any(
        m.class_ is not None and issubclass(m.class_, WorkspaceOwned) for m in state.all_mappers
    )


_WS_OPTION = "beanlog_workspace"
_UNBOUND_OPTION = "beanlog_unbound"


@event.listens_for(Session, "do_orm_execute")
def _apply_workspace_criteria(state: ORMExecuteState) -> None:
    """Every statement run through ``Session.execute`` passes here (ORM and Core).

    Bound session: add the workspace criteria and tag the statement so the SQL guard
    below can verify that every owned table really got a predicate (criteria cannot
    reach shapes such as ``select(func.count()).where(Owned.col == x)``).
    Unbound, non-operator session: tag it so the guard rejects any owned table.
    Column loads (refreshing attributes of an object already loaded through a filtered
    query) are exempt."""
    session = state.session
    if session.info.get(SYSTEM_KEY) or state.is_column_load:
        return
    workspace_id = session.info.get(WORKSPACE_KEY)
    if workspace_id is None:
        if _touches_owned(state):
            raise WorkspaceContextError("Owned data accessed without a workspace context.")
        state.update_execution_options(**{_UNBOUND_OPTION: True})
        return
    if state.is_select or state.is_update or state.is_delete:
        state.statement = state.statement.options(
            with_loader_criteria(
                WorkspaceOwned,
                lambda cls: cls.workspace_id == workspace_id,
                include_aliases=True,
                propagate_to_loaders=True,
            )
        )
    state.update_execution_options(**{_WS_OPTION: workspace_id})


_owned_tables: Optional[frozenset[str]] = None
_REF = re.compile(
    r'\b(FROM|JOIN|UPDATE|INTO)\s+"?(\w+)"?(?:\s+AS\s+"?(\w+)"?)?', re.IGNORECASE
)
# the rest of a comma-separated FROM list: ", table [AS alias]" repeated
_FROM_LIST = re.compile(r'\bFROM\s+((?:"?\w+"?(?:\s+AS\s+"?\w+"?)?\s*,\s*)+"?\w+"?(?:\s+AS\s+"?\w+"?)?)', re.IGNORECASE)
# A bound parameter: qmark (sqlite3) or pyformat (psycopg).
_PLACEHOLDER = r"(\?|%\(\w+\)s)"
_ITEM = re.compile(r'^\s*"?(\w+)"?(?:\s+AS\s+"?(\w+)"?)?\s*$', re.IGNORECASE)


def _references(statement: str) -> list[tuple[str, str, str]]:
    refs = list(_REF.findall(statement))
    for group in _FROM_LIST.findall(statement):
        for item in group.split(","):
            m = _ITEM.match(item)
            if m:
                refs.append(("FROM", m.group(1), m.group(2) or ""))
    return refs


def _param_values(params: Any) -> list[Any]:
    if isinstance(params, dict):
        return list(params.values())
    if isinstance(params, (list, tuple)):
        out: list[Any] = []
        for p in params:
            out.extend(_param_values(p) if isinstance(p, (list, tuple, dict)) else [p])
        return out
    return []


def owned_tables() -> frozenset[str]:
    global _owned_tables
    if _owned_tables is None:
        from app.db.base import Base

        _owned_tables = frozenset(
            m.local_table.name for m in Base.registry.mappers if issubclass(m.class_, WorkspaceOwned)
        )
    return _owned_tables


def check_statement(statement: str, options: Any, params: Any = None) -> None:
    """SQL-level guard for statements executed through a bound or unbound request
    session (ORM and Core statements passed to ``Session.execute``).

    Bound: each owned table (or its alias) in FROM (comma lists included), JOIN or
    UPDATE must be qualified by ``<name>.workspace_id = ?`` (or ``IN``), and the
    statement's parameters must contain the bound workspace id; an INSERT into an owned
    table must name ``workspace_id`` with the bound id among its parameters. Unbound:
    owned tables are refused outright. A heuristic over SQLAlchemy's rendered SQL,
    deliberately strict: a false alarm is a 500, a miss could be a leak.

    Not covered: SQL sent through ``Session.connection().execute`` or
    ``exec_driver_sql`` (no ORM event fires); product code never does this, which
    ``tests/test_sql_guard.py`` enforces. ORM flushes and attribute refreshes are also
    outside it; they act on rows already loaded through filtered queries and are checked
    by ``before_flush`` and the database triggers."""
    bound = options.get(_WS_OPTION)
    unbound = options.get(_UNBOUND_OPTION)
    if bound is None and not unbound:
        return
    owned = owned_tables()
    values = _param_values(params) if bound is not None else []
    for kind, table, alias in _references(statement):
        if table not in owned:
            continue
        if unbound:
            raise WorkspaceContextError(f"Unbound session touched owned table {table}.")
        if bound not in values:
            raise WorkspaceContextError(f"Statement on {table} does not carry the bound workspace id.")
        if kind.upper() == "INTO":
            if "workspace_id" not in statement:
                raise WorkspaceContextError(f"INSERT into {table} without workspace_id.")
            continue
        name = alias or table
        if not re.search(rf"\b{re.escape(name)}\.workspace_id\s*(=\s*{_PLACEHOLDER}|IN\s*\()", statement):
            raise WorkspaceContextError(f"Statement on {table} lacks a workspace predicate.")


@event.listens_for(Session, "before_flush")
def _stamp_and_check(session: Session, _ctx: Any, _instances: Any) -> None:
    workspace_id = session.info.get(WORKSPACE_KEY)
    system = bool(session.info.get(SYSTEM_KEY))
    for obj in session.new:
        if not isinstance(obj, WorkspaceOwned):
            continue
        if obj.workspace_id is None:
            if workspace_id is None:
                raise WorkspaceContextError("New owned row without a workspace context.")
            obj.workspace_id = workspace_id
        elif workspace_id is not None and obj.workspace_id != workspace_id:
            raise WorkspaceContextError("New row names another workspace.")
        elif workspace_id is None and not system:
            raise WorkspaceContextError("New owned row without a workspace context.")
    if workspace_id is not None and not system and any(
        isinstance(o, WorkspaceOwned) for o in (*session.new, *session.dirty, *session.deleted)
    ):
        require_live_workspace(session, workspace_id)
    for obj in list(session.dirty) + list(session.deleted):
        if not isinstance(obj, WorkspaceOwned):
            continue
        hist = _history(obj, "workspace_id")
        if hist:
            raise WorkspaceContextError("workspace_id is immutable.")
        if workspace_id is not None and obj.workspace_id != workspace_id:
            raise WorkspaceContextError("Row from another workspace in this session.")


def require_live_workspace(session: Session, workspace_id: int) -> None:
    """Once per transaction, before the first owned change is flushed: the workspace must still have its
    owner. Account deletion removes the membership under the workspace lock (PostgreSQL: the workspace row, locked FOR SHARE here so this transaction queues behind a purge that is
    running; SQLite: the write lock), so a write racing or queued behind it fails here and leaves no rows (``WorkspaceGoneError``)."""
    if session.info.get("principal") is None:   # only request sessions (verified identity), not raw test/tool binds
        return
    transaction = session.get_transaction()
    if session.info.get("_workspace_alive_tx") is transaction:
        return
    from app.core.errors import WorkspaceGoneError
    from app.db.session import is_postgresql
    from app.identity.models import WorkspaceMembership

    if is_postgresql(session):
        from sqlalchemy import select

        from app.identity.models import Workspace

        # FOR SHARE conflicts with the purge's first statement (UPDATE workspace) and with nothing else:
        # concurrent writers do not wait for each other, only for a deletion in progress.
        session.execute(select(Workspace.id).where(Workspace.id == workspace_id).with_for_update(read=True))
    alive = session.execute(
        select_membership(WorkspaceMembership, workspace_id)
    ).first()
    if alive is None:
        raise WorkspaceGoneError()
    session.info["_workspace_alive_tx"] = transaction


def select_membership(model: Any, workspace_id: int) -> Any:
    from sqlalchemy import select

    return select(model.id).where(model.workspace_id == workspace_id).limit(1)


def _history(obj: Any, attr: str) -> bool:
    from sqlalchemy import inspect

    h = inspect(obj).attrs[attr].history
    return bool(h.deleted) and bool(h.added)


def exists_in(entity: Any, *criteria: Any) -> Any:
    """``EXISTS (SELECT 1 FROM <entity> WHERE ...)`` with the entity named in FROM, so
    workspace criteria apply (a bare ``exists().where(...)`` has no ORM entity and
    would escape them)."""
    from sqlalchemy import literal, select

    return select(literal(1)).select_from(entity).where(*criteria).exists()
