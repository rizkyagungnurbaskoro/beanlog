"""Operator tools for a person's data: export it, or delete the account and everything it owns.

``export_account`` writes one JSON file (every workspace-owned table, by column) plus the photo
files, with no password or token material. ``delete_account`` removes the workspace's rows, its
photo files, its sessions and the account itself. Both are operator commands (see
``app.identity.admin``); neither is reachable through the API.

Deletion on SQLite runs in one transaction. Ledger, bag, brew and workspace rows have no-delete
triggers (by design: the application can never delete them); the purge drops exactly the
``BEFORE/AFTER DELETE`` triggers it must pass, deletes, recreates them verbatim and checks that
every one is back before it commits, so any failure rolls back the whole thing. The ``workspace``
row itself cannot be deleted; it stays as an anonymous tombstone with no data. Backups taken
before the deletion still hold the data until they rotate (see docs/privacy-and-terms.md).
PostgreSQL deletion is not implemented yet and refuses.
"""

from __future__ import annotations

import json
import re
import shutil
import stat
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import AppError
from app.db.base import Base
from app.db.ownership import mark_system
from app.db.session import write_transaction
from app.identity import service
from app.identity.models import (
    AuthEvent, AuthRefreshToken, AuthSession, RegistrationInvite, UserAccount, Workspace, WorkspaceMembership,
)
from app.photos import storage

# Imported for their tables: every model module must be loaded before Base.metadata is read.
from app.brewing import models as _b  # noqa: F401
from app.inventory import models as _i  # noqa: F401
from app.library import models as _l  # noqa: F401
from app.photos import models as _p  # noqa: F401
from app.sensory import models as _s  # noqa: F401
from app.sync import models as _y  # noqa: F401

IDENTITY_TABLES = frozenset({
    "user_account", "workspace", "workspace_membership", "auth_session", "auth_refresh_token",
    "auth_throttle", "registration_invite", "auth_event", "recovery_token",
})
NOT_EXPORTED = frozenset({"idempotency_key"})   # internal bookkeeping, no user content
PHOTO_TABLES = ("coffee_photo", "visit_photo")


class PortabilityError(AppError):
    status_code = 409


def _owned_tables() -> list:
    """Workspace-owned tables, parents before children."""
    return [t for t in Base.metadata.sorted_tables if "workspace_id" in t.c and t.name not in IDENTITY_TABLES]


def _jsonable(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    return value


def _user_and_workspace(db: Session, email: str) -> tuple[UserAccount, int]:
    _, normalised = service.normalise_email(email)
    user = db.scalar(select(UserAccount).where(UserAccount.email_normalized == normalised))
    if user is None:
        raise PortabilityError("No such account.", code="account_not_found")
    workspace_ids = db.scalars(select(WorkspaceMembership.workspace_id).where(WorkspaceMembership.user_id == user.id)).all()
    if len(workspace_ids) != 1:
        raise PortabilityError("The account does not own exactly one workspace.", code="workspace_ambiguous")
    return user, workspace_ids[0]


@dataclass
class ExportResult:
    directory: Path
    rows: dict[str, int] = field(default_factory=dict)
    photos: int = 0


def export_account(db: Session, email: str, out_dir: Path) -> ExportResult:
    """Write ``export.json`` and ``photos/`` to a new directory (mode 700). Read-only."""
    mark_system(db)   # operator session: reads one workspace by explicit id
    user, workspace_id = _user_and_workspace(db, email)
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise PortabilityError("The export directory already exists.", code="export_exists")
    out_dir.mkdir(parents=True, mode=0o700)
    result = ExportResult(out_dir)
    tables: dict[str, list[dict]] = {}
    photo_keys: list[str] = []
    for table in _owned_tables():
        if table.name in NOT_EXPORTED or table.name.startswith("sync_"):
            continue
        rows = db.execute(select(table).where(table.c.workspace_id == workspace_id)).mappings().all()
        if rows:
            tables[table.name] = [{k: _jsonable(v) for k, v in row.items()} for row in rows]
            result.rows[table.name] = len(rows)
        if table.name in PHOTO_TABLES:
            photo_keys += [r["storage_key"] for r in rows]
    photos_dir = out_dir / "photos"
    photos_dir.mkdir(mode=0o700)
    for key in photo_keys:
        try:
            shutil.copyfile(storage.path_for_key(key), photos_dir / key)
            result.photos += 1
        except (OSError, ValueError):
            pass   # a missing file is reported by `python -m app.photos.maintenance`; the row is still exported
    workspace = db.get(Workspace, workspace_id)
    document = {
        "format": "beanlog-export-v1",
        "exported_at": clock.utcnow().isoformat(),
        "account": {"email": user.email, "display_name": user.display_name, "created_at": _jsonable(user.created_at)},
        "workspace": {"name": workspace.name if workspace else None},
        "tables": tables,
        "photos": sorted(photo_keys),
    }
    path = out_dir / "export.json"
    path.write_text(json.dumps(document, indent=1, ensure_ascii=False, sort_keys=True))
    path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    return result


@dataclass
class DeleteResult:
    rows: dict[str, int] = field(default_factory=dict)
    photos: int = 0
    dry_run: bool = False


_DELETE_TRIGGER = re.compile(r"\b(BEFORE|AFTER)\s+DELETE\b", re.I)


def delete_account(db: Session, email: str, *, confirm_email: str, dry_run: bool = False) -> DeleteResult:
    """Delete the account, its sessions, every row its workspace owns and the photo files."""
    mark_system(db)   # operator session
    if service.normalise_email(confirm_email)[1] != service.normalise_email(email)[1]:
        raise PortabilityError("The confirmation e-mail does not match.", code="confirmation_mismatch")
    if db.get_bind().dialect.name != "sqlite":
        raise PortabilityError("Account deletion on PostgreSQL is not implemented yet.", code="purge_unsupported")
    user, workspace_id = _user_and_workspace(db, email)
    owned = _owned_tables()
    result = DeleteResult(dry_run=dry_run)
    photo_keys: list[str] = []
    for table in owned:
        if table.name in PHOTO_TABLES:
            photo_keys += db.scalars(select(table.c.storage_key).where(table.c.workspace_id == workspace_id)).all()
    if dry_run:
        for table in owned:
            n = db.scalar(select(text("count(*)")).select_from(table).where(table.c.workspace_id == workspace_id)) or 0
            if n:
                result.rows[table.name] = n
        result.photos = len(photo_keys)
        return result

    db.rollback()   # end the read transaction: write_transaction must be the first access
    names = [t.name for t in owned] + ["workspace"]
    marks = ",".join(f"'{n}'" for n in names)
    with write_transaction(db):
        triggers = [(n, s) for n, s in db.execute(text(
            f"SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name IN ({marks})")).all()
            if _DELETE_TRIGGER.search(s or "")]
        db.execute(text("PRAGMA defer_foreign_keys = ON"))   # recipe/version references are circular; checked at commit
        for name, _ in triggers:
            db.execute(text(f'DROP TRIGGER "{name}"'))
        for table in reversed(owned):   # children before parents
            n = db.execute(delete(table).where(table.c.workspace_id == workspace_id)).rowcount
            if n:
                result.rows[table.name] = n
        db.execute(update(Workspace).where(Workspace.id == workspace_id).values(name="deleted"))
        db.execute(update(RegistrationInvite).where(RegistrationInvite.used_by_user_id == user.id).values(used_by_user_id=None))
        sessions = select(AuthSession.id).where(AuthSession.user_id == user.id)
        db.execute(delete(AuthRefreshToken).where(AuthRefreshToken.session_id.in_(sessions)))
        db.execute(update(AuthEvent).where(AuthEvent.user_id == user.id).values(user_id=None, session_id=None))
        db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
        db.execute(delete(WorkspaceMembership).where(WorkspaceMembership.user_id == user.id))
        db.execute(delete(UserAccount).where(UserAccount.id == user.id))
        for _, sql in triggers:
            db.execute(text(sql))
        back = {n for (n,) in db.execute(text(
            f"SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name IN ({marks})")).all()}
        if not {n for n, _ in triggers} <= back:   # abort and roll everything back
            raise PortabilityError("A protective trigger was not restored; nothing was deleted.", code="trigger_restore_failed")
        db.add(AuthEvent(event_type="account_deleted_by_operator"))
    for key in photo_keys:
        try:
            storage.path_for_key(key).unlink(missing_ok=True)
            result.photos += 1
        except (OSError, ValueError):
            pass
    return result
