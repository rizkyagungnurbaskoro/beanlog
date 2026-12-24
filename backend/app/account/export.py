"""Writes one account export into a file, row by row, capped on the bytes actually produced.

Nothing is predicted: the JSON is encoded and written piece by piece, and the export stops with
``export_too_large`` the moment a cap is passed, whether the bytes come from escaping, a file larger
than recorded or a log that grew. The document is never held in memory as a whole.

The caller's feedback is read first, from the shared log and outside any database transaction, into
its own file. Everything from the database, the account's identity included, then comes from one read
snapshot, which is released before photo files are copied (on SQLite it blocks writers). The identity
is checked again when the export is complete.
"""

import io
import json
import shutil
import tempfile
import time
import zipfile
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any, BinaryIO, TextIO

from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import AppError
from app.db.session import read_snapshot
from app.feedback.router import feedback_dir, iter_entries_of
from app.identity import service
from app.identity.models import UserAccount, Workspace
from app.identity.service import Principal
from app.ops import account_portability as portability
from app.photos import storage

CHUNK = 1 << 16


class ExportRefused(AppError):
    def __init__(self, status: int, code: str, detail: str, retry_after: int | None = None) -> None:
        self.status_code = status
        super().__init__(detail, code=code, headers={"Retry-After": str(retry_after)} if retry_after else None)


def _json_too_large() -> ExportRefused:
    return ExportRefused(413, "export_too_large", "The export is too large to build. Ask the operator for it.")


def _zip_too_large() -> ExportRefused:
    return ExportRefused(413, "export_too_large",
                         "The export is too large for one zip; download the JSON and fetch photos one by one.")


class _Object:
    """A JSON object whose members are produced on demand; the pairs must already be in key order."""

    def __init__(self, pairs: Iterable[tuple[str, Any]]) -> None:
        self.pairs = pairs


class _Encoded:
    """A value that is already JSON text in a file, indented for the depth it is spliced in at."""

    def __init__(self, file: TextIO) -> None:
        self.file = file


def _string(text: str) -> Iterator[str]:
    """A JSON string, a slice at a time: a long value must not be escaped whole before the cap is
    checked. Escaping is per character, so the slices join to what ``json.dumps`` writes."""
    if len(text) <= CHUNK:
        yield json.dumps(text, ensure_ascii=False)
        return
    yield '"'
    for start in range(0, len(text), CHUNK):
        yield json.dumps(text[start:start + CHUNK], ensure_ascii=False)[1:-1]
    yield '"'


def _encode(value: Any, depth: int = 0) -> Iterator[str]:
    """``json.dumps(value, indent=1, ensure_ascii=False, sort_keys=True)`` in pieces, also for
    ``_Object`` and iterators (written as arrays)."""
    if isinstance(value, _Encoded):
        while chunk := value.file.read(CHUNK):
            yield chunk
        return
    if isinstance(value, dict):
        value = _Object(sorted(value.items()))
    if isinstance(value, _Object):
        opening, closing = "{", "}"
        items = value.pairs
    elif isinstance(value, (list, Iterator)):
        opening, closing = "[", "]"
        items = ((None, item) for item in value)
    elif isinstance(value, str):
        yield from _string(value)
        return
    else:
        yield json.dumps(value, ensure_ascii=False)
        return
    pad = "\n" + " " * (depth + 1)
    separator = opening + pad
    empty = True
    for key, item in items:
        yield separator
        if key is not None:
            yield from _string(key)
            yield ": "
        yield from _encode(item, depth + 1)
        separator, empty = "," + pad, False
    yield opening + closing if empty else "\n" + " " * depth + closing


def _write_json(target: BinaryIO, value: Any, limit: int, depth: int = 0) -> None:
    size = 0
    buffer = bytearray()
    for piece in _encode(value, depth):
        data = piece.encode()
        size += len(data)
        if size > limit:
            raise _json_too_large()
        buffer += data
        if len(buffer) >= CHUNK:
            target.write(bytes(buffer))
            buffer.clear()
    target.write(bytes(buffer))


class _CappedFile:
    """What ``zipfile`` writes through: refuses the write that would make the file longer than ``limit``.
    Later writes are dropped, so that closing the abandoned archive does not fail a second time."""

    def __init__(self, file: BinaryIO, limit: int) -> None:
        self.file, self.limit, self.refused = file, limit, False
        self.tell, self.seek, self.flush = file.tell, file.seek, file.flush

    def write(self, data) -> int:
        if self.refused:
            return len(data)
        if self.file.tell() + len(data) > self.limit:
            self.refused = True
            raise _zip_too_large()
        return self.file.write(data)


def _copy_into(archive: zipfile.ZipFile, path: Path, name: str, missing: tuple[type[Exception], ...]) -> None:
    """Add one file, uncompressed. Only failing to open it (``missing``) leaves it out: once its member
    has begun, a read or write error fails the export instead of leaving a truncated file in it."""
    try:
        info = zipfile.ZipInfo.from_file(path, name)
        source = path.open("rb")
    except missing:
        return
    with source, archive.open(info, "w") as entry:
        shutil.copyfileobj(source, entry, CHUNK)


def _authenticate(db: Session, principal: Principal, access_token: str) -> Principal:
    """Authenticate again: refuses (401) an account that was deleted, or a session that ended, since the
    request came in."""
    current = service.authenticate_access(db, access_token)
    if (current.user_id, current.workspace_id) != (principal.user_id, principal.workspace_id):
        raise service.session_invalid()
    return current


def _confirm(db: Session, principal: Principal, access_token: str) -> None:
    """Check the account as it is now: a snapshot cannot see a sign-out, token refresh or deletion that
    happened after it began, so any open one is ended first. The check's own transaction is ended too:
    the file is delivered without holding a database connection."""
    db.rollback()
    _authenticate(db, principal, access_token)
    db.rollback()


def _account(db: Session, principal: Principal, access_token: str) -> dict:
    """The account as the current snapshot sees it."""
    current = _authenticate(db, principal, access_token)
    created_at = current.account_created or db.get(UserAccount, current.user_id).created_at
    return {"email": current.email, "display_name": current.display_name,
            "created_at": portability._jsonable(created_at)}


def write_export(
    target: BinaryIO, db: Session, principal: Principal, *, access_token: str, format: str,
    json_limit: int, zip_limit: int,
) -> None:
    """Write the JSON document, or the zip with it and the files, to ``target``. ``db`` must not have been
    used yet. ``json_limit`` caps the JSON text in both formats, ``zip_limit`` the zip file.

    The account is checked once more when everything has been written, and before an export is refused
    for its size: one that is gone by then is answered with 401, never with the export or its size.
    That check is the decision point: a deletion that commits after it, before the response starts, is not
    detected. Closing that gap would mean holding deletion back until delivery begins."""
    screenshots: list[str] = []

    def feedback() -> Iterator[dict]:
        if principal.user_public_id:
            for entry in iter_entries_of(principal.user_public_id):
                screenshots.extend(entry["screenshot_files"])
                yield entry

    try:
        with tempfile.TemporaryFile() as spooled:
            _write_json(spooled, feedback(), json_limit, depth=1)
            spooled.seek(0)
            with io.TextIOWrapper(spooled, encoding="utf-8", newline="") as feedback_json:
                read_snapshot(db)   # the first database access; everything read from here on shares it
                account = _account(db, principal, access_token)
                _write_document(target, db, principal.workspace_id, account, feedback_json, screenshots,
                                format=format, json_limit=json_limit, zip_limit=zip_limit)
    except ExportRefused:
        _confirm(db, principal, access_token)
        raise
    _confirm(db, principal, access_token)


def _write_document(
    target: BinaryIO, db: Session, workspace_id: int, account: dict, feedback_json: TextIO,
    screenshots: list[str], *, format: str, json_limit: int, zip_limit: int,
) -> None:
    photo_keys: list[str] = []

    def photos() -> Iterator[dict]:
        for photo in portability.iter_photos(db, workspace_id):
            photo_keys.append(photo["storage_key"])
            yield photo

    def tables() -> Iterator[tuple[str, Iterator[dict]]]:
        yield from portability.iter_tables(db, workspace_id)

    def workspace() -> Iterator[tuple[str, Any]]:
        row = db.get(Workspace, workspace_id)
        yield "name", row.name if row else None

    document = _Object([
        ("account", account),
        ("exported_at", clock.utcnow().isoformat()),
        ("feedback", _Encoded(feedback_json)),
        ("format", "beanlog-export-v1"),
        ("photos", photos()),
        ("tables", _Object(tables())),
        ("workspace", _Object(workspace())),
    ])

    if format == "json":
        _write_json(target, document, json_limit)
        return
    with zipfile.ZipFile(_CappedFile(target, zip_limit), "w", zipfile.ZIP_DEFLATED) as archive:
        info = zipfile.ZipInfo("export.json", date_time=time.localtime()[:6])
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o600 << 16
        with archive.open(info, "w") as entry:
            _write_json(entry, document, json_limit)
        db.rollback()   # release the snapshot before copying files
        for key in photo_keys:
            try:
                path = storage.path_for_key(key)
            except ValueError:
                continue
            # a missing file stays listed in the manifest
            _copy_into(archive, path, f"photos/{key}", missing=(OSError,))
        for name in screenshots:
            # removed meanwhile (feedback purge)
            _copy_into(archive, feedback_dir() / name, f"feedback/{name}", missing=(FileNotFoundError,))
