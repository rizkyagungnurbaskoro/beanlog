"""Opaque change-feed cursors (docs/sync.md section 3).

A cursor is ``base64url(JSON) + "." + checksum``; the JSON names the cursor format
version, the workspace's public id, the workspace's cursor epoch, the last revision the
client has seen and whether the client is still bootstrapping. Clients must treat it as
opaque. It is not a secret and confers nothing: the server always reads the caller's
workspace from the verified session and refuses a cursor minted for another workspace
(``cursor_invalid``, 400, the same answer as a corrupted cursor). The checksum only
detects accidental corruption.

* epoch differs (the workspace was restored from a backup or its log was reset), or the
  revision is below the compaction floor (tombstones it needed were purged) or above the
  newest revision (the server went back in time): ``410 cursor_expired`` -> the client
  discards its cursor and bootstraps again.
"""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass

from app.core.errors import AppError

VERSION = 1
MAX_LENGTH = 512


class CursorInvalid(AppError):
    status_code = 400

    def __init__(self) -> None:
        super().__init__("The sync cursor is not valid for this workspace.", code="cursor_invalid")


class CursorExpired(AppError):
    status_code = 410

    REASONS = ("epoch_changed", "below_floor", "ahead_of_server")

    def __init__(self, reason: str) -> None:
        assert reason in self.REASONS
        self.reason = reason
        super().__init__(
            "The sync cursor has expired; discard local sync state and bootstrap again.",
            code="cursor_expired", extra={"reason": reason},
        )


@dataclass(frozen=True)
class Cursor:
    workspace: str
    epoch: str
    rev: int
    bootstrap: bool


def _check(payload: bytes) -> str:
    return hashlib.sha256(b"beanlog-cursor:" + payload).hexdigest()[:16]


def encode(c: Cursor) -> str:
    payload = json.dumps(
        {"v": VERSION, "w": c.workspace, "e": c.epoch, "r": c.rev, "b": int(c.bootstrap)},
        separators=(",", ":"), sort_keys=True,
    ).encode()
    return base64.urlsafe_b64encode(payload).rstrip(b"=").decode() + "." + _check(payload)


def decode(text: str, workspace: str) -> Cursor:
    if not text or len(text) > MAX_LENGTH or text.count(".") != 1:
        raise CursorInvalid()
    body, check = text.split(".")
    try:
        payload = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
        data = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        raise CursorInvalid() from None
    if _check(payload) != check or not isinstance(data, dict) or data.get("v") != VERSION:
        raise CursorInvalid()
    rev, epoch, ws, boot = data.get("r"), data.get("e"), data.get("w"), data.get("b")
    if (not isinstance(rev, int) or isinstance(rev, bool) or rev < 0 or rev > 2**62
            or not isinstance(epoch, str) or not isinstance(ws, str) or boot not in (0, 1)):
        raise CursorInvalid()
    if ws != workspace:
        raise CursorInvalid()
    return Cursor(workspace=ws, epoch=epoch, rev=rev, bootstrap=bool(boot))
