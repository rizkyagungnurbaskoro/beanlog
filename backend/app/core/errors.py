"""Application errors, their JSON handlers and the commit/integrity helper."""

from collections.abc import Iterator
from contextlib import contextmanager
import logging
import re
import sys
from typing import Any, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class AppError(Exception):
    status_code = 500
    code = "app_error"

    def __init__(
        self,
        detail: str,
        *,
        code: Optional[str] = None,
        errors: Optional[list[dict[str, Any]]] = None,
        headers: Optional[dict[str, str]] = None,
        extra: Optional[dict[str, Any]] = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        if code is not None:
            self.code = code
        self.errors = errors
        self.headers = headers
        self.extra = extra  # additive machine-readable body fields (e.g. ``reason``)


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"

    def __init__(self, entity: str) -> None:
        super().__init__(f"{entity} not found.")


class ConflictError(AppError):
    status_code = 409

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail, code=code)


class DomainValidationError(AppError):
    status_code = 422
    code = "validation_error"

    def __init__(self, errors: list[dict[str, Any]]) -> None:
        super().__init__("Validation failed", errors=errors)


class DatabaseBusyError(AppError):
    status_code = 503
    code = "database_busy"

    def __init__(self) -> None:
        super().__init__(
            "The database is busy; retry shortly.", headers={"Retry-After": "1"}
        )


class LedgerTransactionError(RuntimeError):
    """Programming error: ledger code used outside a write transaction."""


class DatabaseUnavailableError(AppError):
    status_code = 503
    code = "database_unavailable"

    def __init__(self) -> None:
        super().__init__("The database is unavailable; retry shortly.", headers={"Retry-After": "5"})


# PostgreSQL SQLSTATEs that mean "try the whole request again later": lock_timeout
# (55P03), deadlock (40P01), serialization failure (40001), statement_timeout (57014).
_BUSY_SQLSTATES = frozenset({"55P03", "40P01", "40001", "57014"})
# unique_violation, foreign_key_violation: the client's change conflicts with data.
_CONFLICT_SQLSTATES = frozenset({"23505", "23503"})


def sqlstate(exc: BaseException) -> Optional[str]:
    """SQLSTATE of a PostgreSQL error wrapped by SQLAlchemy (None for SQLite)."""
    return getattr(getattr(exc, "orig", None), "sqlstate", None)


def error_summary(exc: BaseException) -> str:
    """What the log may say about an exception: its type and SQLSTATE. Never the message or
    traceback, which can carry SQL values, tokens or other personal data."""
    state = sqlstate(exc)
    name = type(exc).__name__
    return name if state is None else f"{name} sqlstate={state}"


class _RedactTraceback(logging.Filter):
    """For a server that logs tracebacks itself: keep a fixed label and the error summary."""

    def __init__(self, label: str) -> None:
        super().__init__()
        self.label = label

    def filter(self, record: logging.LogRecord) -> bool:
        if record.exc_info and record.exc_info[1] is not None:
            record.msg = f"{self.label}: %s"
            record.args = (error_summary(record.exc_info[1]),)
            record.exc_info = record.exc_text = None
        return True


_DEVICE_SESSION_ID = re.compile(r"(/auth/sessions/).+")


def _redact_path(path: object) -> str:
    """A logged request path without its query string or device session id."""
    return _DEVICE_SESSION_ID.sub(r"\1{session_public_id}", str(path).split("?", 1)[0])


class _RedactAccessPath(logging.Filter):
    """uvicorn's access line carries the raw query string (search terms and other private values)
    and the concrete path, which for device sessions holds the session id."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) == 5:  # client, method, path?query, http version, status
            record.args = (*args[:2], _redact_path(args[2]), *args[3:])
        return True


class _RedactLifespanFailure(logging.Filter):
    """Starlette formats a startup or shutdown failure into a string, message included, and uvicorn
    logs that string. It does so inside Starlette's ``except`` block, so the exception is still current."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not record.exc_info and "Traceback (most recent call last)" in str(record.msg):
            exc = sys.exc_info()[1]
            record.msg = "Application lifespan failed: %s"
            record.args = (error_summary(exc) if exc is not None else "unknown",)
        return True


class _RedactWebSocketPath(logging.Filter):
    """uvicorn logs each upgrade's outcome, with path and query, to ``uvicorn.error``, not the access log."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if '"WebSocket %s"' in str(record.msg) and isinstance(args, tuple) and len(args) >= 2:
            record.args = (args[0], _redact_path(args[1]), *args[2:])
        return True


_websocket_log_filter = _RedactWebSocketPath()
_server_log_filter = _RedactTraceback("Exception in ASGI application")
_access_log_filter = _RedactAccessPath()
_lifespan_log_filter = _RedactLifespanFailure()


def route_template(request: Request) -> str:
    """The matched route's template, never the concrete path (it holds client-chosen values)."""
    # FastAPI keeps an included router's prefix on the effective context, not on ``route``.
    context = request.scope.get("fastapi", {}).get("effective_route_context")
    route = context if context is not None else request.scope.get("route")
    return getattr(route, "path", None) or "(unmatched route)"


def is_lock_error(exc: BaseException) -> bool:
    """SQLite's write-lock timeout, or a PostgreSQL lock/serialisation/timeout failure.
    Other OperationalErrors (I/O, connection loss) are not lock errors."""
    if not isinstance(exc, DBAPIError):
        return False
    if sqlstate(exc) in _BUSY_SQLSTATES:
        return True
    return isinstance(exc, OperationalError) and str(exc.orig) == "database is locked"


def is_connection_error(exc: BaseException) -> bool:
    """The database could not be reached or the connection broke mid-request."""
    if not isinstance(exc, DBAPIError):
        return False
    if exc.connection_invalidated:
        return True
    state = sqlstate(exc)
    if state is not None:
        return state.startswith("08") or state in {"57P01", "57P02", "57P03"}
    orig = getattr(exc, "orig", None)
    return type(orig).__module__.startswith("psycopg") and isinstance(exc, OperationalError)


# Stable abort tokens raised by the inventory triggers (e.g. inventory_bag_closed).
# A hit means the service layer let an invalid write through: log, never expose.
_INVENTORY_TOKEN = re.compile(r"\b(?:inventory|coffee_bag|coffee_photo|brew|sensory|workspace)_[a-z_]+\b(?!\.)")

_CONFLICT_MARKERS = ("FOREIGN KEY constraint failed", "UNIQUE constraint failed")


@contextmanager
def guarded(session: Session) -> Iterator[None]:
    """Roll back on any failure; map FK/UNIQUE violations to a 409 and
    SQLite lock timeouts to a 503 (DatabaseBusyError).

    CHECK / NOT NULL failures are re-raised unchanged: they indicate a bug,
    not a client error, and must surface as 500.
    """
    try:
        yield
    except IntegrityError as exc:
        session.rollback()
        message = str(exc.orig)
        if sqlstate(exc) in _CONFLICT_SQLSTATES or any(marker in message for marker in _CONFLICT_MARKERS):
            raise ConflictError(
                "integrity_conflict", "The change conflicts with existing data."
            ) from exc
        # The token only classifies the failure. No driver text is logged: it can quote request values.
        if _INVENTORY_TOKEN.search(message) is not None:
            logger.error("Inventory invariant violated: %s", error_summary(exc))
        raise
    except DBAPIError as exc:
        session.rollback()
        if is_lock_error(exc):
            raise DatabaseBusyError() from exc
        raise
    except Exception:
        session.rollback()
        raise


def commit(session: Session) -> None:
    with guarded(session):
        session.commit()


class WorkspaceGoneError(AppError):
    """The request lost access to its workspace while in flight."""

    status_code = 401

    def __init__(self) -> None:
        super().__init__("Your session has ended. Sign in again.", code="session_invalid",
                         headers={"WWW-Authenticate": "Bearer"})


def _app_error_response(_request: Request, exc: AppError) -> JSONResponse:
    body: dict[str, Any] = {"detail": exc.detail, "code": exc.code}
    if exc.errors is not None:
        body["errors"] = exc.errors
    if exc.extra:
        body.update(exc.extra)
    return JSONResponse(status_code=exc.status_code, content=body, headers=exc.headers)


_SAFE_FIELD_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
UNKNOWN_FIELD = "(unknown field)"


def _field_path(loc: tuple[Any, ...]) -> str:
    """Dotted field path. Unknown request keys are untrusted input: names that are
    not short ASCII identifiers (long, control characters, dots, non-ASCII) are
    replaced by a generic marker instead of being echoed."""
    field = ""
    for part in loc:
        if isinstance(part, int):
            field += f"[{part}]"
            continue
        name = str(part) if _SAFE_FIELD_NAME.fullmatch(str(part)) else UNKNOWN_FIELD
        field += f".{name}" if field else name
    return field


def _validation_response(_request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = []
    for err in exc.errors():
        loc = tuple(err.get("loc", ()))
        source = loc[0] if loc and loc[0] in ("body", "query", "path", "header") else "body"
        # Deliberately omit `input` and `ctx`: never echo submitted values.
        errors.append(
            {
                "in": source,
                "field": _field_path(loc[1:] if loc else ()),
                "code": err.get("type", "invalid"),
                "message": err.get("msg", "Invalid value."),
            }
        )
    return JSONResponse(
        status_code=422,
        content={"detail": "Validation failed", "code": "validation_error", "errors": errors},
    )


def _database_error_response(request: Request, exc: DBAPIError) -> JSONResponse:
    """An invalidated binding ends the request with 401. Lock failures and lost
    connections return 503 with Retry-After. Unrecognised errors stay a 500."""
    if sqlstate(exc) == "PBL01":
        return _app_error_response(request, WorkspaceGoneError())
    state = sqlstate(exc)
    summary = f"{type(exc).__name__} sqlstate={state or 'none'}"  # the field is always present
    if is_lock_error(exc):
        if state == "57014":  # a slow statement, not contention: keep it visible in the logs
            logger.error("Statement timeout: %s on %s %s", summary, request.method, route_template(request))
        else:
            logger.warning("Database busy: %s on %s %s", summary, request.method, route_template(request))
        return _app_error_response(request, DatabaseBusyError())
    if is_connection_error(exc):
        logger.error("Database unavailable: %s on %s %s", summary, request.method, route_template(request))
        return _app_error_response(request, DatabaseUnavailableError())
    raise exc


def _pool_timeout_response(request: Request, exc: PoolTimeoutError) -> JSONResponse:
    """Every pooled connection is in use for longer than BEANLOG_DB_POOL_TIMEOUT_S."""
    logger.warning("Database connection pool exhausted")
    return _app_error_response(request, DatabaseBusyError())


def _unhandled_response(request: Request, exc: Exception) -> JSONResponse:
    """Any exception no handler claimed: a fixed body, never the message, type or traceback.
    The server log gets the type, SQLSTATE and route only: messages, request bodies and query strings may hold secrets."""
    logger.error("Unhandled %s on %s %s", error_summary(exc), request.method, route_template(request))
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error.", "code": "internal_error"},
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


def register_exception_handlers(app: FastAPI) -> None:
    logging.getLogger("uvicorn.error").addFilter(_server_log_filter)
    logging.getLogger("uvicorn.error").addFilter(_websocket_log_filter)
    logging.getLogger("uvicorn.error").addFilter(_lifespan_log_filter)
    logging.getLogger("uvicorn.access").addFilter(_access_log_filter)
    app.add_exception_handler(Exception, _unhandled_response)
    app.add_exception_handler(AppError, _app_error_response)  # type: ignore[arg-type]
    app.add_exception_handler(DBAPIError, _database_error_response)  # type: ignore[arg-type]
    app.add_exception_handler(PoolTimeoutError, _pool_timeout_response)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, _validation_response)  # type: ignore[arg-type]
