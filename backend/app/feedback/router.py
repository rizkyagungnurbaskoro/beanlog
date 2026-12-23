"""Beta feedback: bug reports and suggestions from signed-in users (Phase 8A).

Deliberately small: a feedback entry is one line in ``<data dir>/feedback/feedback.jsonl`` and an
optional screenshot beside it. It holds the user's own text, the app and platform names and the
app version, plus the account's public id so the operator can reply. It never holds a password,
token, record from the user's collection or a device identifier. The operator reads it with
``python -m app.identity.admin list-feedback``.
"""

import fcntl
import json
import os
import re
import secrets
import shutil
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from fastapi import Path as PathParam
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.core import clock
from app.core.config import get_settings
from app.core.errors import AppError, ConflictError, NotFoundError
from app.identity.deps import CurrentPrincipal
from app.photos.upload import receive_image

router = APIRouter(prefix="/api/v1/feedback", tags=["feedback"])

MAX_PER_DAY = 20
MAX_LINE_BYTES = 1 << 20   # far above any accepted entry
_ID = re.compile(r"[0-9a-f]{16}")
Version = Annotated[str, StringConstraints(min_length=1, max_length=32, pattern=r"^[0-9A-Za-z.+_-]+$")]
Platform = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[0-9A-Za-z .+_()/-]+$")]


def _no_controls(value: str) -> str:
    """Terminal escape sequences and other control characters have no place in a bug report: the operator
    reads these in a terminal. Newline and tab stay."""
    if any(unicodedata.category(c) == "Cc" and c not in "\n\t" for c in value):
        raise ValueError("control characters are not allowed")
    return value


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["bug", "idea", "other"]
    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000), AfterValidator(_no_controls)
    ]
    app: Literal["web", "ios"]
    app_version: Version
    platform: Platform


class FeedbackOut(BaseModel):
    id: str
    screenshot_allowed: bool = True


def feedback_dir() -> Path:
    path = get_settings().resolved_data_dir / "feedback"
    path.mkdir(mode=0o700, exist_ok=True)
    return path


@contextmanager
def _locked() -> Iterator[None]:
    """Serialise appends with the rewrite done by ``purge_user`` (one process: flock on a lock file)."""
    fd = os.open(feedback_dir() / ".lock", os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)   # closing releases the lock


def printable(text: str) -> str:
    """``text`` safe for a terminal: control and format characters (Cc, Cf: ESC, bidi overrides, zero-width) are
    shown as \\uXXXX escapes, except newline."""
    return "".join(
        c if c == "\n" or unicodedata.category(c) not in ("Cc", "Cf") else f"\\u{ord(c):04x}" for c in text
    )


def entries_of(user_public_id: str) -> list[dict]:
    """The caller's own entries (without the account id), each with the names of its screenshot files."""
    return list(iter_entries_of(user_public_id))


def iter_entries_of(user_public_id: str) -> Iterator[dict]:
    """``entries_of`` one at a time, from one pass over the log."""
    for entry in iter_entries():
        if entry.get("user") != user_public_id:
            continue
        shots = sorted(p.name for p in feedback_dir().glob(f"{entry['id']}.*"))
        yield {**{k: v for k, v in entry.items() if k != "user"}, "screenshot_files": shots}


def purge_user(user_public_id: str) -> int:
    """Account deletion: remove every entry of the account and its screenshots. Returns the entry count."""
    with _locked():
        entries = read_entries()
        mine = [e for e in entries if e.get("user") == user_public_id]
        for entry in mine:
            for shot in feedback_dir().glob(f"{entry['id']}.*"):
                shot.unlink(missing_ok=True)
        if mine:
            keep = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries if e.get("user") != user_public_id)
            log = feedback_dir() / "feedback.jsonl"
            tmp = log.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.write(fd, keep.encode())
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(tmp, log)
        return len(mine)


def read_entries() -> list[dict]:
    return list(iter_entries())


def iter_entries() -> Iterator[dict]:
    """The shared log, line by line: neither the log nor an overlong line is ever held in memory."""
    try:
        log = (feedback_dir() / "feedback.jsonl").open("rb")
    except FileNotFoundError:
        return
    with log:
        while line := log.readline(MAX_LINE_BYTES):
            if len(line) == MAX_LINE_BYTES and not line.endswith(b"\n"):   # not an entry: skip all of it
                while (rest := log.readline(MAX_LINE_BYTES)) and not rest.endswith(b"\n"):
                    pass
                continue
            try:
                yield json.loads(line)
            except ValueError:
                continue


class TooMuchFeedback(AppError):
    status_code = 429


@router.post("", response_model=FeedbackOut, status_code=201)
def submit(data: FeedbackIn, principal: CurrentPrincipal) -> FeedbackOut:
    now = clock.utcnow()
    today = [e for e in read_entries() if e.get("user") == principal.user_public_id and e.get("at", "") >= (now - timedelta(days=1)).isoformat()]
    if len(today) >= MAX_PER_DAY:
        raise TooMuchFeedback("Too much feedback today; try again tomorrow.", code="feedback_limit", headers={"Retry-After": "3600"})
    entry = {"id": secrets.token_hex(8), "at": now.isoformat(), "user": principal.user_public_id,
             **data.model_dump()}
    with _locked():
        fd = os.open(feedback_dir() / "feedback.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (json.dumps(entry, ensure_ascii=False) + "\n").encode())   # one write: appends do not interleave
        finally:
            os.close(fd)
    return FeedbackOut(id=entry["id"])


@router.post("/{feedback_id}/screenshot", status_code=204)
async def screenshot(feedback_id: Annotated[str, PathParam(pattern=r"^[0-9a-f]{16}$")], request: Request, principal: CurrentPrincipal) -> None:
    mine = [e for e in read_entries() if e["id"] == feedback_id and e.get("user") == principal.user_public_id]
    if not mine:
        raise NotFoundError("Feedback")
    if any(feedback_dir().glob(f"{feedback_id}.*")):
        raise ConflictError("screenshot_exists", "A screenshot is already attached.")
    async with receive_image(request, None) as upload:   # same checks as photos: type, size, signature, metadata stripped
        ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[upload.info.content_type]
        target = feedback_dir() / f"{feedback_id}.{ext}"
        shutil.copyfile(upload.path, target)
        target.chmod(0o600)
