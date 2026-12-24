"""Production readiness: reachable database at the expected Alembic revision."""

import logging
import sqlite3
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from app.core.config import ConfigError, get_settings
from app.core.errors import error_summary
from app.db.session import check_database
from app.ops.schema import SchemaState, schema_state

logger = logging.getLogger(__name__)


def check_ready() -> bool:
    """Production readiness for the configured backend."""
    try:
        backend = get_settings().database_backend
    except (ConfigError, ValidationError) as exc:
        logger.error("Schema readiness check failed: %s", error_summary(exc))
        return False
    return _check_ready_postgresql() if backend == "postgresql" else _check_ready_sqlite()


def _check_ready_postgresql() -> bool:
    """True only if the configured database answers and records exactly this image's
    head revision. Uses the runtime role's pool; connecting never creates a database,
    and nothing is migrated. Reasons are logged, never returned."""
    from sqlalchemy.exc import SQLAlchemyError

    from app.db.session import get_engine
    from app.ops import pg_schema
    from app.ops.schema import classify

    try:
        with get_engine().connect() as conn:
            revision = pg_schema.read_revision(conn)
    except (SQLAlchemyError, OSError, ConfigError, ValidationError, RuntimeError) as exc:
        logger.error("Schema readiness check failed: %s", error_summary(exc))
        return False
    state = classify(revision)
    if state is not SchemaState.CURRENT:
        logger.error("Schema not ready: state=%s revision=%s", state.value, revision)
        return False
    return True


def _check_ready_sqlite() -> bool:
    """True only if the database file exists, is at head and answers SELECT 1.

    Never creates the database: the file is inspected read-only first, and the
    application engine is used only once the file is known to exist. Failure
    reasons are logged, never returned to callers.
    """
    try:
        path = Path(make_url(get_settings().resolved_database_url).database or "")
        state, revision = schema_state(path)
    except (sqlite3.Error, OSError, ConfigError, ValidationError, ArgumentError, RuntimeError) as exc:
        logger.error("Schema readiness check failed: %s", error_summary(exc))
        return False
    if state is not SchemaState.CURRENT:
        logger.error("Schema not ready: state=%s revision=%s", state.value, revision)
        return False
    return check_database()
