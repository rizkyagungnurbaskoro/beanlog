"""Lazy SQLAlchemy engine/session wiring. Nothing happens at import time."""

import logging
import threading
from collections.abc import Iterator
from typing import Any, Optional

from pydantic import ValidationError
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import Pool

from app.core.config import ConfigError, get_settings

logger = logging.getLogger(__name__)


def create_db_engine(url: str, poolclass: Optional[type[Pool]] = None) -> Engine:
    """Create a SQLite engine with foreign keys enforced on every connection."""
    kwargs: dict[str, Any] = {}
    if poolclass is not None:
        kwargs["poolclass"] = poolclass
    engine = create_engine(
        url, connect_args={"check_same_thread": False, "timeout": 5}, **kwargs
    )

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection: Any, _record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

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
