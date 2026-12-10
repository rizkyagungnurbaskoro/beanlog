"""Refuse text that a database cannot store, at the request boundary (pure ASGI).

PostgreSQL ``text`` cannot hold NUL (U+0000) and a lone UTF-16 surrogate cannot be encoded
as UTF-8. Without this guard the desktop API accepted such values and PostgreSQL answered
with a 500 (``DataError``); SQLite stored them silently. Every ``/api`` request carrying
NUL in its path or query string, or NUL / an unpaired surrogate in a JSON body, is answered
with the standard ``422 validation_error`` shape (``code: unstorable_text``), before any
route runs, on both backends.

Excluded: the sync and import APIs. They already validate every string themselves and
report a refused value *per operation* (``rejected``) or *per record* (an invalid import
record), which is part of the sync contract; a batch-level 422 would hide that.
Multipart bodies (photo uploads) carry binary data and are not inspected.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import UNKNOWN_FIELD

EXEMPT = ("/api/v1/sync/", "/api/v1/imports/")
BODY_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_UNSTORABLE = re.compile("[\x00\ud800-\udfff]")
# A JSON escape that can decode to NUL or to a surrogate half. Bodies without one cannot
# contain either (a raw NUL byte is already invalid JSON), so they are never parsed twice.
_SUSPECT = re.compile(rb"\\u(?:0000|[dD][89a-fA-F])")
_RAW_NUL = re.compile(rb"%00|\x00")
_SAFE = re.compile(r"[A-Za-z0-9_-]{1,64}")
MESSAGE = "Text must not contain NUL characters or unpaired surrogates."


def _refuse(source: str, field: str) -> JSONResponse:
    return JSONResponse(status_code=422, headers={"Cache-Control": "no-store"}, content={
        "detail": "Validation failed", "code": "validation_error",
        "errors": [{"in": source, "field": field, "code": "unstorable_text", "message": MESSAGE}],
    })


def _name(key: str) -> str:
    return key if _SAFE.fullmatch(key) else UNKNOWN_FIELD


def find_unstorable(value: Any, path: str = "") -> Optional[str]:
    """Dotted path of the first string value that cannot be stored, or None. Keys are not
    inspected: an unknown key is already refused (``extra_forbidden``) before anything is
    written, and known keys never contain NUL. Untrusted key names in the path are masked."""
    stack: list[tuple[Any, str]] = [(value, path)]
    while stack:
        item, where = stack.pop()
        if isinstance(item, str):
            if _UNSTORABLE.search(item):
                return where
        elif isinstance(item, dict):
            for key, child in item.items():
                child_path = f"{where}.{_name(key)}" if where else _name(key)
                stack.append((child, child_path))
        elif isinstance(item, list):
            stack.extend((child, f"{where}[{i}]") for i, child in enumerate(item))
    return None


def _is_json(headers: Headers) -> bool:
    kind = headers.get("content-type", "").split(";", 1)[0].strip().lower()
    return kind == "application/json" or kind.endswith("+json")


class UnstorableTextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "") if scope["type"] == "http" else ""
        if not path.startswith("/api/") or path.startswith(EXEMPT):
            await self.app(scope, receive, send)
            return
        if "\x00" in path or _RAW_NUL.search(scope.get("raw_path") or b""):
            await _refuse("path", "")(scope, receive, send)
            return
        if _RAW_NUL.search(scope.get("query_string") or b""):
            await _refuse("query", "")(scope, receive, send)
            return
        headers = Headers(scope=scope)
        if scope.get("method") not in BODY_METHODS or not _is_json(headers):
            await self.app(scope, receive, send)
            return
        chunks: list[bytes] = []
        while True:
            message = await receive()
            if message["type"] != "http.request":  # client went away
                return
            chunks.append(message.get("body", b""))
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)
        if _SUSPECT.search(body):
            try:
                parsed = json.loads(body)
            except ValueError:
                parsed = None  # malformed JSON: the route's own parser reports it
            field = None if parsed is None else find_unstorable(parsed)
            if field is not None:
                await _refuse("body", field)(scope, receive, send)
                return
        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)
