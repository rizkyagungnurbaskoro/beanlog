"""Application errors, their JSON handlers and the commit/integrity helper."""

from collections.abc import Iterator
from contextlib import contextmanager
import logging
import re
from typing import Any, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, OperationalError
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
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        if code is not None:
            self.code = code
        self.errors = errors
        self.headers = headers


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


def is_lock_error(exc: BaseException) -> bool:
    """True only for SQLite's write-lock timeout, not other OperationalErrors."""
    return isinstance(exc, OperationalError) and str(exc.orig) == "database is locked"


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
        if any(marker in message for marker in _CONFLICT_MARKERS):
            raise ConflictError(
                "integrity_conflict", "The change conflicts with existing data."
            ) from exc
        token = _INVENTORY_TOKEN.search(message)
        if token is not None:
            logger.error("Inventory invariant violated: %s", token.group(0), exc_info=True)
        raise
    except OperationalError as exc:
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


def _app_error_response(_request: Request, exc: AppError) -> JSONResponse:
    body: dict[str, Any] = {"detail": exc.detail, "code": exc.code}
    if exc.errors is not None:
        body["errors"] = exc.errors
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


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error_response)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, _validation_response)  # type: ignore[arg-type]
