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
PostgreSQL deletion goes through the reviewed runtime and operator purge functions (migration
``e5a91c7d4b02``): the same triggers are passed by the function alone, never switched off.

The same building blocks serve the signed-in user's own account API (``app.account``):
``iter_tables``/``iter_photos`` stream one workspace by explicit id, ``purge_account`` deletes it.
"""

from __future__ import annotations

import heapq
import json
import re
import shutil
import stat
import time
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from itertools import chain
from pathlib import Path
from typing import Any, BinaryIO, Callable, Iterator, Optional

from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import AppError
from app.db.base import Base
from app.db.ownership import mark_system
from app.db.session import write_transaction
from app.identity import service, tokens
from app.identity.models import (
    AuthEvent, AuthRefreshToken, AuthSession, AuthThrottle, RecoveryToken, RegistrationInvite, UserAccount, Workspace,
    WorkspaceMembership,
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


PHOTO_ROUTES = {"coffee_photo": "/api/v1/photos/{id}/file", "visit_photo": "/api/v1/visit-photos/{id}/file"}


# Memory of the streaming readers: rows are fetched ``BATCH`` at a time and each value is loaded whole, so one
# row must be small enough to hold. The assumption: every stored value is
# bounded by the existing API field limits (and by the request body caps in app.sync.limits). Rows written
# around the API (operator import, restore, hand edits) are not covered, and nothing is claimed about the
# memory the database itself uses to produce a row.
BATCH = 1


def _exported_tables() -> list:
    return [t for t in _owned_tables() if t.name not in NOT_EXPORTED and not t.name.startswith("sync_")]


def _photo_entry(table_name: str, r: Any) -> dict:
    return {"storage_key": r["storage_key"], "table": table_name, "content_type": r["content_type"],
            "byte_size": r["byte_size"], "sha256": r["sha256"], "file_url": PHOTO_ROUTES[table_name].format(id=r["id"])}


def iter_rows(db: Session, table: Any, workspace_id: int) -> Iterator[dict]:
    """One table's exportable rows of one workspace, fetched ``BATCH`` at a time."""
    query = select(table).where(table.c.workspace_id == workspace_id).execution_options(yield_per=BATCH)
    for row in db.execute(query).mappings():
        yield {k: _jsonable(v) for k, v in row.items()}


def iter_tables(db: Session, workspace_id: int) -> Iterator[tuple[str, Iterator[dict]]]:
    """``(name, rows)`` of every table with rows, in name order. Consume each before taking the next."""
    for table in sorted(_exported_tables(), key=lambda t: t.name):
        rows = iter_rows(db, table, workspace_id)
        first = next(rows, None)
        if first is not None:
            named = table.name, chain([first], rows)
            del first   # otherwise the first row stays in memory until the whole table is written
            yield named


def iter_photos(db: Session, workspace_id: int) -> Iterator[dict]:
    """The photo manifest in storage-key order (keys are hexadecimal, so SQL and Python order agree)."""
    def manifest(name: str) -> Iterator[dict]:
        t = Base.metadata.tables[name]
        query = (select(t.c.id, t.c.storage_key, t.c.content_type, t.c.byte_size, t.c.sha256)
                 .where(t.c.workspace_id == workspace_id).order_by(t.c.storage_key)
                 .execution_options(yield_per=BATCH))
        for row in db.execute(query).mappings():
            yield _photo_entry(name, row)

    return heapq.merge(*(manifest(name) for name in PHOTO_TABLES), key=lambda p: p["storage_key"])


def collect_export(db: Session, workspace_id: int) -> tuple[dict[str, list[dict]], list[dict]]:
    """Every exportable row of ONE workspace (selected by explicit workspace id) and the photo
    manifest. Never reads an identity table, so no password hash, token or other account can appear."""
    tables: dict[str, list[dict]] = {}
    photos: list[dict] = []
    for table in _exported_tables():
        rows = db.execute(select(table).where(table.c.workspace_id == workspace_id)).mappings().all()
        if not rows:
            continue
        tables[table.name] = [{k: _jsonable(v) for k, v in row.items()} for row in rows]
        if table.name in PHOTO_TABLES:
            photos += [_photo_entry(table.name, r) for r in rows]
    return tables, sorted(photos, key=lambda p: p["storage_key"])


def export_document(
    db: Session, *, workspace_id: int, email: str, display_name: Optional[str], created_at: Any,
    user_public_id: Optional[str] = None,
) -> tuple[dict, dict[str, int]]:
    """The ``beanlog-export-v1`` document and its row counts (feedback sent by the account included)."""
    from app.feedback.service import entries_of

    tables, photos = collect_export(db, workspace_id)
    workspace = db.get(Workspace, workspace_id)
    document = {
        "format": "beanlog-export-v1",
        "exported_at": clock.utcnow().isoformat(),
        "account": {"email": email, "display_name": display_name, "created_at": _jsonable(created_at)},
        "workspace": {"name": workspace.name if workspace else None},
        "tables": tables,
        "photos": photos,
        "feedback": entries_of(user_public_id) if user_public_id else [],
    }
    return document, {name: len(rows) for name, rows in tables.items()}


def write_zip(
    target: BinaryIO, db: Session, photo_keys: list[str], feedback_dir: Callable[[], Path], screenshots: list[str],
    *, write_json: Callable[[BinaryIO], None], copy_into: Callable[..., None],
) -> None:
    """The account export as a zip: ``export.json``, then the photo and screenshot files. ``photo_keys`` and
    ``screenshots`` are filled while ``write_json`` runs. The caller owns the size caps."""
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        info = zipfile.ZipInfo("export.json", date_time=time.localtime()[:6])
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o600 << 16
        with archive.open(info, "w") as entry:
            write_json(entry)
        db.rollback()   # release the snapshot before copying files
        for key in photo_keys:
            try:
                path = storage.path_for_key(key)
            except ValueError:
                continue
            # a missing file stays listed in the manifest
            copy_into(archive, path, f"photos/{key}", missing=(OSError,))
        for name in screenshots:
            # removed meanwhile (feedback purge)
            copy_into(archive, feedback_dir() / name, f"feedback/{name}", missing=(FileNotFoundError,))


def export_account(db: Session, email: str, out_dir: Path) -> ExportResult:
    """Write ``export.json`` and ``photos/`` to a new directory (mode 700). Read-only."""
    mark_system(db)   # operator session: reads one workspace by explicit id
    user, workspace_id = _user_and_workspace(db, email)
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise PortabilityError("The export directory already exists.", code="export_exists")
    out_dir.mkdir(parents=True, mode=0o700)
    document, rows = export_document(
        db, workspace_id=workspace_id, email=user.email, display_name=user.display_name, created_at=user.created_at,
        user_public_id=user.public_id,
    )
    if document["feedback"]:
        from app.feedback.service import feedback_dir

        (out_dir / "feedback").mkdir(mode=0o700)
        for entry in document["feedback"]:
            for name in entry["screenshot_files"]:
                shutil.copyfile(feedback_dir() / name, out_dir / "feedback" / name)
    result = ExportResult(out_dir, rows=rows)
    photos_dir = out_dir / "photos"
    photos_dir.mkdir(mode=0o700)
    for photo in document["photos"]:
        key = photo["storage_key"]
        try:
            shutil.copyfile(storage.path_for_key(key), photos_dir / key)
            result.photos += 1
        except (OSError, ValueError):
            pass   # a missing file is reported by `python -m app.photos.maintenance`; the row is still exported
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
    """Operator: delete the account, its sessions, every row its workspace owns and the photo files."""
    mark_system(db)   # operator session
    if service.normalise_email(confirm_email)[1] != service.normalise_email(email)[1]:
        raise PortabilityError("The confirmation e-mail does not match.", code="confirmation_mismatch")
    user, workspace_id = _user_and_workspace(db, email)
    if dry_run:
        result = DeleteResult(dry_run=True)
        for table in _owned_tables():
            n = db.scalar(select(text("count(*)")).select_from(table).where(table.c.workspace_id == workspace_id)) or 0
            if n:
                result.rows[table.name] = n
            if table.name in PHOTO_TABLES:
                result.photos += n
        return result
    return purge_account(db, user.id, workspace_id, user.email_normalized, user.public_id)


def purge_account(
    db: Session, user_id: int, workspace_id: int, email_normalized: str, user_public_id: Optional[str] = None
) -> DeleteResult:
    """Delete one account and its workspace (both backends). ``db`` must be a fresh session whose
    first access has not happened yet; operator or identity session, never workspace-bound."""
    mark_system(db)
    db.rollback()   # write_transaction must be the first access
    result = DeleteResult()
    if db.get_bind().dialect.name == "sqlite":
        photo_keys = _purge_sqlite(db, user_id, workspace_id, email_normalized, result)
    else:
        photo_keys = _purge_postgresql(db, user_id, workspace_id, result)
    if user_public_id:   # the account's feedback and screenshots go with it
        from app.feedback.service import purge_user

        try:
            result.rows["feedback"] = purge_user(user_public_id)
        except OSError:
            pass
        if not result.rows.get("feedback"):
            result.rows.pop("feedback", None)
    for key in photo_keys:   # files go only after the commit: a rolled-back purge keeps its photos
        try:
            storage.path_for_key(key).unlink(missing_ok=True)
            result.photos += 1
        except (OSError, ValueError):
            pass
    return result


def _forget_throttle(db: Session, email_normalized: str) -> None:
    db.execute(delete(AuthThrottle).where(
        AuthThrottle.scope == "login_account", AuthThrottle.key_hash == tokens.digest(email_normalized)))


def _purge_postgresql(db: Session, user_id: int, workspace_id: int, result: DeleteResult) -> list[str]:
    try:
        with write_transaction(db):
            if db.info.get("principal") is not None:
                out = db.scalar(text("SELECT public.beanlog_purge_account()"))
            else:
                out = db.scalar(text("SELECT public.beanlog_operator_purge(:u, :w)"), {"u": user_id, "w": workspace_id})
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) == "P0002":
            # The account or its live session disappeared after reauthentication.
            if db.info.get("principal") is not None:
                raise service.session_invalid() from None
            raise PortabilityError("No such account.", code="account_not_found") from None
        raise
    result.rows = {k: int(v) for k, v in out["rows"].items()}
    return list(out["photo_keys"])


def _purge_sqlite(db: Session, user_id: int, workspace_id: int, email_normalized: str, result: DeleteResult) -> list[str]:
    owned = _owned_tables()
    photo_keys: list[str] = []
    names = [t.name for t in owned] + ["workspace"]
    marks = ",".join(f"'{n}'" for n in names)
    with write_transaction(db):
        for table in owned:
            if table.name in PHOTO_TABLES:
                photo_keys += db.scalars(select(table.c.storage_key).where(table.c.workspace_id == workspace_id)).all()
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
        db.execute(update(RegistrationInvite).where(RegistrationInvite.used_by_user_id == user_id).values(used_by_user_id=None))
        db.execute(delete(RecoveryToken).where(RecoveryToken.user_id == user_id))
        sessions = select(AuthSession.id).where(AuthSession.user_id == user_id)
        db.execute(delete(AuthRefreshToken).where(AuthRefreshToken.session_id.in_(sessions)))
        db.execute(update(AuthEvent).where(AuthEvent.user_id == user_id).values(user_id=None, session_id=None))
        db.execute(delete(AuthSession).where(AuthSession.user_id == user_id))
        db.execute(delete(WorkspaceMembership).where(WorkspaceMembership.user_id == user_id))
        db.execute(delete(UserAccount).where(UserAccount.id == user_id))
        _forget_throttle(db, email_normalized)
        for _, sql in triggers:
            db.execute(text(sql))
        back = {n for (n,) in db.execute(text(
            f"SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name IN ({marks})")).all()}
        if not {n for n, _ in triggers} <= back:   # abort and roll everything back
            raise PortabilityError("A protective trigger was not restored; nothing was deleted.", code="trigger_restore_failed")
        db.add(AuthEvent(event_type="account_deleted"))
    return photo_keys
