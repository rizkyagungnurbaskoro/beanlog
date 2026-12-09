"""Read-only schema helpers shared by readiness and the production preflight.

Nothing here creates a database: files are opened with SQLite's read-only URI
mode, so a missing path stays missing.
"""

import sqlite3
from enum import Enum
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from alembic.config import Config
from alembic.script import ScriptDirectory

from app.core.config import BACKEND_DIR


class SchemaState(str, Enum):
    MISSING = "missing"  # no database file
    UNVERSIONED = "unversioned"  # file without a recorded Alembic revision
    BEHIND = "behind"  # known revision older than head
    CURRENT = "current"
    UNKNOWN = "unknown"  # recorded revision is not in this image's history (newer or foreign)


def alembic_config() -> Config:
    """The Alembic tree for the configured backend: ``alembic/`` for SQLite,
    ``alembic_postgresql/`` (ini section ``postgresql``) for PostgreSQL."""
    from app.core.config import get_settings

    if get_settings().database_backend == "postgresql":
        return Config(str(BACKEND_DIR / "alembic.ini"), ini_section="postgresql")
    return Config(str(BACKEND_DIR / "alembic.ini"))


def _script() -> ScriptDirectory:
    return ScriptDirectory.from_config(alembic_config())


def expected_head() -> str:
    heads = _script().get_heads()
    if len(heads) != 1:
        raise RuntimeError("expected exactly one Alembic head")
    return heads[0]


def known_revisions() -> set[str]:
    return {rev.revision for rev in _script().walk_revisions()}


def connect_readonly(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{quote(str(path))}?mode=ro", uri=True, timeout=5)


def read_revision(path: Path) -> Optional[str]:
    """Recorded Alembic revision, or None when the table or row is absent."""
    conn = connect_readonly(path)
    try:
        table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version'"
        ).fetchone()
        if table is None:
            return None
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def classify(revision: Optional[str]) -> SchemaState:
    if revision is None:
        return SchemaState.UNVERSIONED
    if revision == expected_head():
        return SchemaState.CURRENT
    if revision in known_revisions():
        return SchemaState.BEHIND
    return SchemaState.UNKNOWN


def schema_state(path: Path) -> tuple[SchemaState, Optional[str]]:
    """Classify the database at ``path`` against this image's Alembic history."""
    if not path.is_file():
        return SchemaState.MISSING, None
    revision = read_revision(path)
    if revision is None:
        return SchemaState.UNVERSIONED, None
    if revision == expected_head():
        return SchemaState.CURRENT, revision
    if revision in known_revisions():
        return SchemaState.BEHIND, revision
    return SchemaState.UNKNOWN, revision


def integrity_problems(path: Path) -> list[str]:
    """Empty when quick_check says ok and no foreign key violations exist."""
    conn = connect_readonly(path)
    try:
        problems: list[str] = []
        result = [row[0] for row in conn.execute("PRAGMA quick_check")]
        if result != ["ok"]:
            problems.append("quick_check failed")
        if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
            problems.append("foreign key violations")
        return problems
    finally:
        conn.close()


def missing_schema_objects(path: Path) -> list[str]:
    """Required triggers and indexes absent from a database at head. Alembic cannot see
    triggers, so a hand-edited or badly restored file could lose the ledger, lifecycle or
    workspace-isolation guards silently; the production preflight refuses to start."""
    from app.brewing import schema_checks as brewing
    from app.identity import schema_checks as identity
    from app.inventory import schema_checks as inventory
    from app.photos import schema_checks as photos
    from app.sensory import schema_checks as sensory
    from app.sync import schema_checks as sync

    required = {"trigger": set(), "index": set()}
    for module in (inventory, photos, brewing, sensory, identity, sync):
        required["trigger"] |= set(module.REQUIRED_TRIGGERS)
        required["index"] |= set(getattr(module, "REQUIRED_INDEXES", ()))
    conn = connect_readonly(path)
    try:
        missing: list[str] = []
        for kind, names in required.items():
            present = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type=?", (kind,))}
            missing += sorted(f"{kind} {n}" for n in names - present)
        return missing
    finally:
        conn.close()
