"""Production readiness: reachable database at the expected Alembic revision."""

import logging
import sqlite3
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from app.core.config import ConfigError, get_settings
from app.db.session import check_database
from app.ops.schema import SchemaState, schema_state

logger = logging.getLogger(__name__)


def check_ready() -> bool:
    """True only if the database file exists, is at head and answers SELECT 1.

    Never creates the database: the file is inspected read-only first, and the
    application engine is used only once the file is known to exist. Failure
    reasons are logged, never returned to callers.
    """
    try:
        path = Path(make_url(get_settings().resolved_database_url).database or "")
        state, revision = schema_state(path)
    except (sqlite3.Error, OSError, ConfigError, ValidationError, ArgumentError, RuntimeError):
        logger.exception("Schema readiness check failed")
        return False
    if state is not SchemaState.CURRENT:
        logger.error("Schema not ready: state=%s revision=%s", state.value, revision)
        return False
    return check_database()
