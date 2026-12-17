"""Production hardening that does not depend on a route (Phase 8A, S-5, DB-5).

* ``SecurityHeadersMiddleware``: ``X-Content-Type-Options``, ``X-Frame-Options: DENY``, a
  ``Referrer-Policy``, a ``Permissions-Policy`` and a Content-Security-Policy on every response
  (the SPA policy on HTML pages, a locked-down one on everything else); HSTS only when
  ``BEANLOG_PUBLIC_BASE_URL`` is https (never on plain HTTP, where it would be ignored or harmful).
  A header a route already set (the photo files carry their own CSP) is kept.
* ``startup_problems``: configuration that makes a production deployment unsafe. Warnings are logged
  at start-up; errors make the production preflight refuse to start.
* ``scrub_privileged_environment``: the serving process drops the migration and maintenance
  credentials from its own environment. Limits (documented in docs/beta-readiness.md): it does not
  change ``/proc/<pid>/environ`` or the container configuration, so the entrypoint must still unset them
  before ``exec`` (``python -m app.ops.runtime_env`` prints the ``unset`` lines).
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from typing import MutableMapping

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings

logger = logging.getLogger(__name__)

# The SPA is a Vite build: one module script, bundled CSS, fonts and the favicon from its own origin; React
# sets inline style attributes; photographs may be shown from blob:/data: URLs before upload.
SPA_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; object-src 'none'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
LOCKED_CSP = "default-src 'none'; frame-ancestors 'none'"
HSTS = "max-age=15552000"   # six months; no includeSubDomains/preload on a beta host

PRIVILEGED_ENV = (
    "BEANLOG_MIGRATION_DATABASE_URL", "BEANLOG_MIGRATION_DATABASE_PASSWORD_FILE", "BEANLOG_MIGRATE",
    "BEANLOG_MIGRATE_BACKUP", "BEANLOG_ADMIN_DATABASE_URL", "BEANLOG_ADMIN_DATABASE_PASSWORD_FILE",
)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, hsts: bool = False) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                h.setdefault("X-Content-Type-Options", "nosniff")
                h.setdefault("X-Frame-Options", "DENY")
                h.setdefault("Referrer-Policy", "no-referrer")
                h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()")
                html = h.get("content-type", "").lower().startswith("text/html")
                h.setdefault("Content-Security-Policy", SPA_CSP if html else LOCKED_CSP)
                if self.hsts:
                    h.setdefault("Strict-Transport-Security", HSTS)
            await send(message)

        await self.app(scope, receive, send_with_headers)


@dataclass
class Problems:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def startup_problems(settings: Settings) -> Problems:
    """Unsafe production configuration. Errors only for a public (https) deployment, where the
    consequence is real; a loopback or tailnet alpha gets warnings."""
    out = Problems()
    if settings.env != "production":
        return out
    public = settings.public_https
    sink = out.errors if public else out.warnings
    if not (settings.forwarded_allow_ips or "").strip():
        sink.append(
            "BEANLOG_FORWARDED_ALLOW_IPS is not set: every client shares the proxy's address, so the sign-in "
            "failure counters are shared by all users (one person can lock everybody out). List the ingress address."
        )
    if not settings.secure_cookies:
        sink.append("session cookies are not marked Secure (BEANLOG_COOKIE_SECURE=false)")
    if public and not settings.allowed_host_list:
        out.warnings.append("BEANLOG_ALLOWED_HOSTS is empty: the API answers on any Host header")
    if not settings.public_base_url:
        out.warnings.append("BEANLOG_PUBLIC_BASE_URL is not set: no HSTS header and no browser Origin check")
    return out


def scrub_privileged_environment(environ: MutableMapping[str, str] | None = None) -> list[str]:
    """Remove the migration and maintenance credentials from this process's environment; returns the names removed."""
    env = os.environ if environ is None else environ
    removed = [name for name in PRIVILEGED_ENV if env.pop(name, None) is not None]
    return removed
