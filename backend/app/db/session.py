"""Lazy SQLAlchemy engine/session wiring. Nothing happens at import time."""

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Optional

from pydantic import ValidationError
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool, Pool

from app.core.config import ConfigError, get_settings
from app.db import log_redaction  # noqa: F401  (covers the database libraries' loggers)
from app.db.ownership import SYSTEM_KEY, WORKSPACE_KEY, bound_workspace, check_statement, require_live_workspace
from app.core.errors import DatabaseBusyError, LedgerTransactionError, error_summary, is_lock_error

logger = logging.getLogger(__name__)


POSTGRESQL = "postgresql"
# Advisory-lock namespaces (first key of pg_advisory_xact_lock(int, int)).
WORKSPACE_LOCK_NS = 0x42EA0001
IDENTITY_LOCK_NS = 0x42EA0002


def is_postgresql(target: Any) -> bool:
    """True for an Engine, Connection or Session bound to PostgreSQL."""
    bind = target.get_bind() if isinstance(target, Session) else target
    return bind.dialect.name == POSTGRESQL


def create_db_engine(
    url: str,
    poolclass: Optional[type[Pool]] = None,
    busy_timeout_s: float = 5.0,
    transactional_ddl: bool = False,
    *,
    statement_timeout_ms: Optional[int] = None,
    lock_timeout_ms: Optional[int] = None,
    application_name: str = "beanlog",
) -> Engine:
    """Create an engine for SQLite or PostgreSQL (``postgresql+psycopg``).

    SQLite: foreign keys enforced on every connection. ``busy_timeout_s`` is how long a
    connection waits for the write lock. ``transactional_ddl`` (migrations): pysqlite
    normally commits before DDL such as ALTER TABLE or DROP TRIGGER, so a failed
    migration could leave half its changes. With it, the driver's implicit transaction
    handling is off and SQLAlchemy emits BEGIN itself.

    PostgreSQL: see ``_create_postgresql_engine``.
    """
    if make_url(url).get_backend_name() == POSTGRESQL:
        engine = _create_postgresql_engine(
            url, poolclass, statement_timeout_ms=statement_timeout_ms,
            lock_timeout_ms=lock_timeout_ms, application_name=application_name,
        )  # fmt: skip
    else:
        engine = _create_sqlite_engine(url, poolclass, busy_timeout_s, transactional_ddl)

    @event.listens_for(engine, "before_cursor_execute")
    def _workspace_guard(_conn: Any, _cursor: Any, statement: str, params: Any, context: Any, _many: bool) -> None:
        if context is not None:
            check_statement(statement, context.execution_options, params)

    return engine


def _create_sqlite_engine(
    url: str, poolclass: Optional[type[Pool]], busy_timeout_s: float, transactional_ddl: bool
) -> Engine:
    kwargs: dict[str, Any] = {}
    if poolclass is not None:
        kwargs["poolclass"] = poolclass
    engine = create_engine(
        url, connect_args={"check_same_thread": False, "timeout": busy_timeout_s},
        hide_parameters=True, **kwargs
    )

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection: Any, _record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
        if transactional_ddl:
            dbapi_connection.isolation_level = None

    if transactional_ddl:

        @event.listens_for(engine, "begin")
        def _begin(conn: Any) -> None:
            conn.exec_driver_sql("BEGIN")

    return engine


def _create_postgresql_engine(
    url: str,
    poolclass: Optional[type[Pool]],
    *,
    statement_timeout_ms: Optional[int],
    lock_timeout_ms: Optional[int],
    application_name: str,
) -> Engine:
    """PostgreSQL engine (psycopg 3).

    * READ COMMITTED, explicitly: ``write_transaction`` takes its advisory lock as the
      first statement and relies on every later statement seeing the data committed by
      the previous lock holder. REPEATABLE READ would freeze the snapshot before the
      lock was granted.
    * Session options pinned per connection: client_encoding=UTF8, TimeZone=UTC (``timestamptz`` round trips),
      ``lock_timeout`` (a lock wait becomes ``DatabaseBusyError``, 503), and
      ``statement_timeout`` / ``idle_in_transaction_session_timeout`` so a stuck request
      cannot hold row locks indefinitely.
    * Pool: ``QueuePool`` sized by settings, ``pool_pre_ping`` so connections broken
      while idle (server restart, failover) are replaced instead of failing a request,
      and a bounded ``pool_timeout``. Returned connections are rolled back (default
      ``reset_on_return``), which also clears the transaction-local workspace setting.
    * Workspace context is transaction-scoped (``set_config(..., true)``), applied in
      ``_apply_workspace_context`` below; a pooled connection never carries it over.
    """
    settings = get_settings()
    statement_ms = settings.db_statement_timeout_ms if statement_timeout_ms is None else statement_timeout_ms
    lock_ms = settings.db_lock_timeout_ms if lock_timeout_ms is None else lock_timeout_ms
    options = (
        f"-c TimeZone=UTC -c lock_timeout={int(lock_ms)} -c statement_timeout={int(statement_ms)}"
        f" -c idle_in_transaction_session_timeout={max(60_000, int(statement_ms) * 2)}"
    )
    kwargs: dict[str, Any] = {}
    if poolclass is not None:
        kwargs["poolclass"] = poolclass
    else:
        kwargs.update(
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_timeout=settings.db_pool_timeout_s,
            pool_recycle=1800,
        )
    return create_engine(
        url,
        isolation_level="READ COMMITTED",
        hide_parameters=True,
        pool_pre_ping=True,
        connect_args={
            "connect_timeout": 5, "application_name": application_name, "options": options,
            # Text always decodes as UTF-8, even against a misconfigured (SQL_ASCII) server,
            # so the migration's own encoding check can report it.
            "client_encoding": "UTF8",
        },
        **kwargs,
    )


# Engine and session factory are created lazily, once, under a lock: FastAPI
# serves sync endpoints from a thread pool, so two first requests can race.
_lock = threading.RLock()
_engine: Optional[Engine] = None
_session_factory: "Optional[sessionmaker[Session]]" = None


def get_engine() -> Engine:
    global _engine
    with _lock:
        if _engine is None:
            _engine = create_db_engine(get_settings().resolved_database_url)
        return _engine


def get_session_factory() -> "sessionmaker[Session]":
    global _session_factory
    with _lock:
        if _session_factory is None:
            # Defaults kept (autoflush, expire_on_commit=True): no justification
            # yet for deviating; revisit when API serialization needs it.
            _session_factory = sessionmaker(bind=get_engine())
        return _session_factory


_admin_engine: Optional[Engine] = None
_admin_session_factory: "Optional[sessionmaker[Session]]" = None


def get_admin_session_factory() -> "sessionmaker[Session]":
    """Sessions for operator tools (admin CLI, photo maintenance).

    SQLite: the application engine. PostgreSQL: the maintenance role from
    ``BEANLOG_ADMIN_DATABASE_URL`` (BYPASSRLS, no DDL); refusing when it is not set,
    because the runtime role cannot see across workspaces by design."""
    global _admin_engine, _admin_session_factory
    with _lock:
        if _admin_session_factory is None:
            settings = get_settings()
            if settings.database_backend != POSTGRESQL:
                _admin_session_factory = get_session_factory()
            else:
                url = settings.resolved_admin_database_url
                if url is None:
                    raise ConfigError(
                        "BEANLOG_ADMIN_DATABASE_URL (maintenance role) is required for operator tools on PostgreSQL."
                    )
                _admin_engine = create_db_engine(url, poolclass=NullPool, application_name="beanlog-admin")
                _admin_session_factory = sessionmaker(bind=_admin_engine)
        return _admin_session_factory


def is_engine_initialized() -> bool:
    return _engine is not None


def reset_db_state() -> None:
    """Dispose the engine (if any) and forget it and the session factory. For tests."""
    global _engine, _session_factory, _admin_engine, _admin_session_factory
    with _lock:
        if _engine is not None:
            _engine.dispose()
        if _admin_engine is not None:
            _admin_engine.dispose()
        _engine = None
        _session_factory = None
        _admin_engine = None
        _admin_session_factory = None


def get_db() -> Iterator[Session]:
    """Request-scoped session. Never commits; callers commit explicitly.

    ``Session.close()`` releases the connection and rolls back any uncommitted
    transaction, so an explicit ``rollback()`` is unnecessary (verified by
    ``test_get_db_*`` tests that check nothing persists and the write lock is
    released after an error).
    """
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def check_database() -> bool:
    """Return True if a ``SELECT 1`` succeeds.

    Verifies connectivity only, not that migrations have been applied.
    Failures are logged server-side and never exposed to callers.
    """
    try:
        with get_session_factory()() as session:
            session.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError, ConfigError, ValidationError) as exc:
        logger.error("Database readiness check failed: %s", error_summary(exc))
        return False
    return True


_WRITE_TX_KEY = "write_tx"


@contextmanager
def write_transaction(db: Session) -> Iterator[None]:
    """Run a multi-statement read-then-write use case serialised against its peers.

    SQLite: ``BEGIN IMMEDIATE`` takes the database-wide write lock.
    PostgreSQL: the first statement takes a transaction-scoped advisory lock
    (``pg_advisory_xact_lock``) keyed by the bound workspace, or by a single identity
    key for unbound (identity/operator) sessions. Every guarding read then runs after
    the previous holder committed (READ COMMITTED), exactly as under SQLite's lock, but
    tenants no longer wait for each other. Database triggers additionally lock the
    affected bag / coffee / visit row, so invariants hold even for writers outside this
    helper. Lock order: workspace advisory lock, then rows (session, bag, events).

    Must be the first database access of the session's transaction, so every read that
    guards the write happens under the lock. Commits on success and rolls back on any
    exception. Lock timeouts, deadlocks and serialisation failures become
    ``DatabaseBusyError`` (503, Retry-After); nothing is retried here, because the
    caller may not be idempotent. Code inside must never commit or roll back.
    """
    if db.in_transaction():
        raise LedgerTransactionError(
            "write_transaction must be the first database access of the transaction."
        )
    try:
        conn = db.connection()
        if is_postgresql(conn):
            workspace_id = bound_workspace(db)
            if workspace_id is None:
                ns, key = IDENTITY_LOCK_NS, 0
            else:
                ns, key = WORKSPACE_LOCK_NS, workspace_id % (1 << 31)
            conn.execute(text("SELECT pg_advisory_xact_lock(:ns, :key)"), {"ns": ns, "key": key})
        else:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        bound = bound_workspace(db)
        if bound is not None and not db.info.get(SYSTEM_KEY):
            require_live_workspace(db, bound)   # an account deleted while this request waited for the lock
    except BaseException as exc:
        db.rollback()
        if is_lock_error(exc):
            raise DatabaseBusyError() from exc
        raise
    db.info[_WRITE_TX_KEY] = db.get_transaction()
    try:
        yield
        db.commit()
    except BaseException as exc:
        db.rollback()
        if is_lock_error(exc):
            raise DatabaseBusyError() from exc
        raise
    finally:
        db.info.pop(_WRITE_TX_KEY, None)


def read_snapshot(db: Session) -> None:
    """Begin one consistent read-only snapshot as the session's first database access:
    every query until the session ends sees the same committed state (sync feed, ADR-12).
    SQLite: an explicit deferred ``BEGIN`` (the shared lock holds the snapshot); PostgreSQL:
    REPEATABLE READ, read-only."""
    if is_postgresql(db):
        db.connection(execution_options={"isolation_level": "REPEATABLE READ", "postgresql_readonly": True})
    else:
        db.connection().exec_driver_sql("BEGIN")


def require_write(db: Session) -> None:
    """Raise unless ``db`` is inside the active ``write_transaction``."""
    tx = db.info.get(_WRITE_TX_KEY)
    if tx is None or tx is not db.get_transaction() or not tx.is_active:
        raise LedgerTransactionError("Ledger writes require write_transaction().")


WORKSPACE_SETTING = "beanlog.workspace_id"


@event.listens_for(Session, "after_begin")
def _apply_workspace_context(session: Session, _transaction: Any, connection: Any) -> None:
    """PostgreSQL: publish the session's workspace to row-level security.

    Runs at the start of every transaction a session opens on a connection. The value is
    transaction-local (``is_local => true``): it ends with COMMIT/ROLLBACK, so a pooled
    connection handed to another request starts with no workspace and RLS returns no
    rows (fail closed). Unbound request sessions set it to '' explicitly. Operator
    sessions (``mark_system``) use the maintenance role and set nothing."""
    if connection.dialect.name != POSTGRESQL:
        return
    principal = session.info.get("principal")
    if principal is not None and principal.access_token:
        from app.core.errors import WorkspaceGoneError

        workspace = connection.scalar(text("SELECT public.bl_bind(:token)"), {"token": principal.access_token})
        if workspace != principal.workspace_id or session.info.get(WORKSPACE_KEY, workspace) != workspace:
            raise WorkspaceGoneError()
        return
    if session.info.get(SYSTEM_KEY):
        return
    workspace_id = session.info.get(WORKSPACE_KEY)
    connection.execute(
        text("SELECT set_config(:name, :value, true), set_config('beanlog.proof', '', true)"),
        {"name": WORKSPACE_SETTING, "value": "" if workspace_id is None else str(int(workspace_id))},
    )
