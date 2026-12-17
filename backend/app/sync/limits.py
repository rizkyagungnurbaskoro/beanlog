"""Request-size limit for the sync, observation and import APIs (pure ASGI).

A declared ``Content-Length`` above the limit is refused before the body is read; a
chunked or understated body is read here up to the limit and refused with 413 the moment
it exceeds it (the application never sees a partial body). A request without any
credential is refused (401) before its body is read, so an anonymous client cannot make
the server buffer and parse a large body; authentication itself stays in the routes.
"""

from __future__ import annotations

import re

from starlette.datastructures import Headers
from starlette.requests import cookie_parser
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.identity.deps import ACCESS_COOKIE

LIMITS = (
    ("/api/v1/imports/", 8 * 1024 * 1024),
    ("/api/v1/sync/", 1024 * 1024),
    ("/api/v1/brew-observations/", 64 * 1024),
)
BODY_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
# Every other JSON request is capped too, before it is read into memory (the unstorable-text guard
# reads whole JSON bodies): sign-in and the rest of /auth are tiny, normal product JSON is far below
# the default. Photo uploads are multipart and capped by their own route.
# Whatever the Content-Type (none, text/plain, a DELETE with a body ...): the cap applies to every
# /api/ write. Only the raw-image routes are exempt; they stream to disk under their own size cap.
_OWN_CAP = re.compile(r"/api/v1/(coffees/[^/]+/photos|visits/[^/]+/photos|feedback/[0-9a-f]{16}/screenshot)")
AUTH_JSON_LIMIT = 16 * 1024
DEFAULT_JSON_LIMIT = 256 * 1024


def _limit(path: str) -> int | None:
    for prefix, size in LIMITS:
        if path.startswith(prefix):
            return size
    return None


def _json(status: int, code: str, detail: str, **headers: str) -> JSONResponse:
    return JSONResponse(status_code=status, headers={"Cache-Control": "no-store", **headers},
                        content={"detail": detail, "code": code})


def _too_large(limit: int) -> JSONResponse:
    return _json(413, "request_too_large", f"The request body is larger than {limit} bytes.")


def _has_credential(headers: Headers) -> bool:
    if headers.get("authorization"):
        return True
    return bool(cookie_parser(headers.get("cookie", "")).get(ACCESS_COOKIE))


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") not in BODY_METHODS:
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        headers = Headers(scope=scope)
        limit = _limit(path)
        needs_credential = limit is not None
        if limit is None and (path == "/api" or path.startswith("/api/")) and not _OWN_CAP.fullmatch(path):
            small = path.startswith(("/api/v1/auth/", "/api/v1/account"))
            limit = AUTH_JSON_LIMIT if small else DEFAULT_JSON_LIMIT
        if limit is None:
            await self.app(scope, receive, send)
            return
        if needs_credential and not _has_credential(headers):
            await _json(401, "not_authenticated", "Sign in to continue.", **{"WWW-Authenticate": "Bearer"})(scope, receive, send)
            return
        declared = headers.get("content-length")
        if declared is not None and (not declared.isdigit() or int(declared) > limit):
            await _too_large(limit)(scope, receive, send)
            return
        chunks: list[bytes] = []
        seen = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":  # client went away
                return
            chunk = message.get("body", b"")
            seen += len(chunk)
            if seen > limit:
                await _too_large(limit)(scope, receive, send)
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": b"".join(chunks), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)
