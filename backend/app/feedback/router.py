"""Beta feedback: bug reports and suggestions from signed-in users (Phase 8A).

Deliberately small: a feedback entry is one line in ``<data dir>/feedback/feedback.jsonl`` and an
optional screenshot beside it. It holds the user's own text, the app and platform names and the
app version, plus the account's public id so the operator can reply. It never holds a password,
token, record from the user's collection or a device identifier. The operator reads it with
``python -m app.identity.admin list-feedback``.
"""

import json
import os
import re
import secrets
import shutil
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core import clock
from app.core.config import get_settings
from app.core.errors import AppError, ConflictError, NotFoundError
from app.identity.deps import CurrentPrincipal
from app.photos.upload import receive_image

router = APIRouter(prefix="/api/v1/feedback", tags=["feedback"])

MAX_PER_DAY = 20
_ID = re.compile(r"[0-9a-f]{16}")
Version = Annotated[str, StringConstraints(min_length=1, max_length=32, pattern=r"^[0-9A-Za-z.+_-]+$")]
Platform = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[0-9A-Za-z .+_()/-]+$")]


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["bug", "idea", "other"]
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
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


def read_entries() -> list[dict]:
    log = feedback_dir() / "feedback.jsonl"
    if not log.exists():
        return []
    out = []
    for line in log.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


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
