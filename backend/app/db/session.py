"""Lazy SQLAlchemy engine/session wiring. Nothing happens at import time."""

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Optional

from pydantic import ValidationError
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import Pool

from app.core.config import ConfigError, get_settings
from app.db.ownership import check_statement
from app.core.errors import DatabaseBusyError, LedgerTransactionError, is_lock_error

logger = logging.getLogger(__name__)


def create_db_engine(
    url: str,
    poolclass: Optional[type[Pool]] = None,
    busy_timeout_s: float = 5.0,
    transactional_ddl: bool = False,
) -> Engine:
    """Create a SQLite engine with foreign keys enforced on every connection.

    ``busy_timeout_s`` is how long a connection waits for the write lock.
    ``transactional_ddl`` (migrations): pysqlite normally commits before DDL such as
    ALTER TABLE or DROP TRIGGER, so a failed migration could leave half its changes.
    With it, the driver's implicit transaction handling is off and SQLAlchemy emits
    BEGIN itself, so every statement of a migration commits or rolls back together.
    """
    kwargs: dict[str, Any] = {}
    if poolclass is not None:
        kwargs["poolclass"] = poolclass
    engine = create_engine(
        url, connect_args={"check_same_thread": False, "timeout": busy_timeout_s}, **kwargs
    )

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection: Any, _record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
        if transactional_ddl:
            dbapi_connection.isolation_level = None

    @event.listens_for(engine, "before_cursor_execute")
    def _workspace_guard(_conn: Any, _cursor: Any, statement: str, params: Any, context: Any, _many: bool) -> None:
        if context is not None:
            check_statement(statement, context.execution_options, params)

    if transactional_ddl:

        @event.listens_for(engine, "begin")
        def _begin(conn: Any) -> None:
            conn.exec_driver_sql("BEGIN")

    return engine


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


def is_engine_initialized() -> bool:
    return _engine is not None


def reset_db_state() -> None:
    """Dispose the engine (if any) and forget it and the session factory. For tests."""
    global _engine, _session_factory
    with _lock:
        if _engine is not None:
            _engine.dispose()
        _engine = None
        _session_factory = None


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
    except (SQLAlchemyError, OSError, ConfigError, ValidationError):
        logger.exception("Database readiness check failed")
        return False
    return True


_WRITE_TX_KEY = "write_tx"


@contextmanager
def write_transaction(db: Session) -> Iterator[None]:
    """Run a ledger write under SQLite's write lock (``BEGIN IMMEDIATE``).

    Must be the first database access of the session's transaction, so every
    read that guards the write happens under the lock. Commits on success and
    rolls back on any exception. Lock timeouts become ``DatabaseBusyError``.
    Code inside (services, ledger helpers) must never commit or roll back.
    """
    if db.in_transaction():
        raise LedgerTransactionError(
            "write_transaction must be the first database access of the transaction."
        )
    try:
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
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


def require_write(db: Session) -> None:
    """Raise unless ``db`` is inside the active ``write_transaction``."""
    tx = db.info.get(_WRITE_TX_KEY)
    if tx is None or tx is not db.get_transaction() or not tx.is_active:
        raise LedgerTransactionError("Ledger writes require write_transaction().")
