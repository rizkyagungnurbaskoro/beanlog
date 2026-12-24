"""HTTP hardening shared by every API route (ADR-10).

* CSRF: unsafe /api requests must carry ``X-BeanLog-CSRF: 1`` unless they authenticate
  with a bearer token (no ambient credential). Browsers cannot add a custom header to
  a cross-origin request without a CORS preflight, and BeanLog has no CORS. Requests
  whose ``Sec-Fetch-Site`` says anything but same-origin/none are refused as well.
* Host allowlist (optional, ``BEANLOG_ALLOWED_HOSTS``): /api answers only on the
  canonical host, so session cookies are never issued for another host (e.g. a bare
  127.0.0.1 shared with other local services). Health endpoints stay reachable for
  probes.
* Origin (optional, ``BEANLOG_PUBLIC_BASE_URL``): a browser ``Origin`` other than the public origin is
  refused on unsafe cookie-authenticated requests (CORS stays off: no ``Access-Control-*`` header is ever sent).
* Caching: API JSON is ``no-store``; photo files are ``private, no-cache`` (the browser
  must revalidate, so the server re-checks the session before a cached image is used).
"""

import os

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_settings, normalise_origin
from app.core.errors import AppError

CSRF_HEADER = "x-beanlog-csrf"
UNSAFE = frozenset({"POST", "PUT", "PATCH", "DELETE"})
PRIVATE_REVALIDATE = "private, no-cache"
_FETCH_SITES_OK = frozenset({"same-origin", "none"})


def _refuse(status: int, code: str, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": detail, "code": code}, headers={"Cache-Control": "no-store"})


class CrossSiteRefused(AppError):
    status_code = 403
    code = "cross_site_request"

    def __init__(self) -> None:
        super().__init__("Cross-site requests are not allowed.")


def refuse_cross_site(request: Request) -> None:
    """For an expensive or budgeted GET, which the middleware does not cover: a page on another
    origin must not be able to trigger it with the user's cookie. Native clients send no header."""
    site = request.headers.get("sec-fetch-site")
    if site is not None and site not in _FETCH_SITES_OK:
        raise CrossSiteRefused()


def _origin_ok(origin: "str | None", public_base_url: "str | None") -> bool:
    """A browser sends ``Origin`` on unsafe requests. When the deployment's public origin is configured,
    a cookie-authenticated request must come from exactly that origin (native clients send no Origin)."""
    if origin is None or public_base_url is None:
        return True
    return normalise_origin(origin) == public_base_url


class ApiSecurityMiddleware:
    """Pure ASGI (request bodies stream through untouched, e.g. photo uploads)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not (scope["path"] == "/api" or scope["path"].startswith("/api/")):
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        headers = Headers(scope=scope)
        refusal = None
        allowed = get_settings().allowed_host_list
        if allowed and (request.url.hostname or "").lower() not in allowed:
            refusal = _refuse(421, "host_not_allowed", "This host does not serve the BeanLog API.")
        elif scope["method"] in UNSAFE:
            site = headers.get("sec-fetch-site")
            bearer = headers.get("authorization", "").lower().startswith("bearer ")
            if site is not None and site not in _FETCH_SITES_OK:
                refusal = _refuse(403, "cross_site_request", "Cross-site requests are not allowed.")
            elif not bearer and headers.get(CSRF_HEADER) != "1":
                refusal = _refuse(403, "csrf_header_missing", "The request is missing its anti-forgery header.")
            elif not bearer and not _origin_ok(headers.get("origin"), get_settings().public_base_url):
                refusal = _refuse(403, "cross_origin_request", "Requests from another origin are not allowed.")
        if refusal is not None:
            await refusal(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                if "cache-control" not in h:
                    h["Cache-Control"] = "no-store"
                if "x-content-type-options" not in h:
                    h["X-Content-Type-Options"] = "nosniff"
            await send(message)

        await self.app(scope, receive, send_with_headers)


def private_file(request: Request, path: "os.PathLike[str] | str", media_type: str, headers: dict[str, str]) -> "Response":
    """Serve an owned file with ``private, no-cache`` and an ETag. Called only after the
    owning row was found in the caller's workspace, so a 304 is as authorised as a 200:
    a browser cache can reuse bytes only after this check succeeds again."""
    st = os.stat(path)
    etag = f'"{st.st_size:x}-{st.st_mtime_ns:x}"'
    base = {**headers, "ETag": etag, "Cache-Control": PRIVATE_REVALIDATE}
    candidates = {t.strip() for t in request.headers.get("if-none-match", "").split(",")}
    if etag in candidates or f"W/{etag}" in candidates:
        return Response(status_code=304, headers=base)
    return FileResponse(path, media_type=media_type, headers=base, stat_result=st)
