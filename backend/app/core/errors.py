"""Application errors, their JSON handlers and the commit/integrity helper."""

from collections.abc import Iterator
from contextlib import contextmanager
import logging
import re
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
        token = _INVENTORY_TOKEN.search(message)
        if token is not None:
            logger.error("Inventory invariant violated: %s", token.group(0), exc_info=True)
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
    if is_lock_error(exc):
        state = sqlstate(exc)
        if state == "57014":  # a slow statement, not contention: keep it visible in the logs
            logger.error("Statement timeout (sqlstate=57014) on %s %s", request.method, request.url.path)
        else:
            logger.warning("Database busy (sqlstate=%s)", state)
        return _app_error_response(request, DatabaseBusyError())
    if is_connection_error(exc):
        logger.error("Database unavailable (%s)", type(exc.orig).__name__ if exc.orig is not None else "unknown")
        return _app_error_response(request, DatabaseUnavailableError())
    raise exc


def _pool_timeout_response(request: Request, exc: PoolTimeoutError) -> JSONResponse:
    """Every pooled connection is in use for longer than BEANLOG_DB_POOL_TIMEOUT_S."""
    logger.warning("Database connection pool exhausted")
    return _app_error_response(request, DatabaseBusyError())


def _unhandled_response(request: Request, exc: Exception) -> JSONResponse:
    """Any exception no handler claimed: a fixed body, never the message, type or traceback.
    The details go to the server log (type and route only; request bodies and query strings may hold secrets)."""
    logger.error("Unhandled %s on %s %s", type(exc).__name__, request.method, request.url.path, exc_info=exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error.", "code": "internal_error"},
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(Exception, _unhandled_response)
    app.add_exception_handler(AppError, _app_error_response)  # type: ignore[arg-type]
    app.add_exception_handler(DBAPIError, _database_error_response)  # type: ignore[arg-type]
    app.add_exception_handler(PoolTimeoutError, _pool_timeout_response)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, _validation_response)  # type: ignore[arg-type]
