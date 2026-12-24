"""Server logs record an exception's type and SQLSTATE, never its message or SQL parameters."""

import logging

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.core import errors

from app.db import session as db_session
from app.library import service
from app.ops import readiness

SECRET = "s3cret-invite-code-owner@example.com"
BODY = {"detail": "Internal server error.", "code": "internal_error"}


class _PgOrig(Exception):
    sqlstate = "22001"


def _db_error(orig_type=Exception):
    return OperationalError("INSERT INTO t VALUES (?)", (SECRET,), orig_type(f"Key (email)=({SECRET})"))


def _raiser(exc):
    def boom(*_a, **_k):
        raise exc

    return boom


def test_engine_errors_do_not_carry_bound_parameters(migrated_db):
    with pytest.raises(DBAPIError) as caught:  # the subclass differs by backend
        with db_session.get_engine().connect() as conn:
            conn.execute(text("SELECT * FROM no_such_table WHERE x = :v"), {"v": SECRET})
    assert SECRET not in str(caught.value)


@pytest.mark.parametrize(
    "error,summary",
    [
        (RuntimeError(f"boom {SECRET}"), "RuntimeError"),
        (_db_error(), "OperationalError"),
        (_db_error(_PgOrig), "OperationalError sqlstate=22001"),
    ],
    ids=["unhandled", "database", "database-sqlstate"],
)
def test_500_log_has_type_route_and_sqlstate_only(api_no_raise, monkeypatch, caplog, error, summary):
    monkeypatch.setattr(service, "list_coffees", _raiser(error))
    with caplog.at_level(logging.DEBUG):
        resp = api_no_raise.get("/api/v1/coffees")
    assert resp.status_code == 500 and resp.json() == BODY
    assert f"Unhandled {summary} on GET /api/v1/coffees" in caplog.messages
    assert SECRET not in caplog.text and "Traceback" not in caplog.text


def test_server_traceback_of_a_reraised_error_is_redacted(api, monkeypatch, caplog):
    """uvicorn logs what Starlette re-raises; replay that call with the real exception."""
    monkeypatch.setattr(service, "list_coffees", _raiser(_db_error(_PgOrig)))
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(OperationalError) as caught:
            api.get("/api/v1/coffees")
        logging.getLogger("uvicorn.error").error("Exception in ASGI application\n", exc_info=caught.value)
    assert "Exception in ASGI application: OperationalError sqlstate=22001" in caplog.messages
    assert SECRET not in caplog.text and "Traceback" not in caplog.text


@pytest.mark.parametrize(
    "target,name,check",
    [
        (db_session, "get_session_factory", db_session.check_database),
        (readiness, "schema_state", readiness._check_ready_sqlite),
        (readiness, "get_settings", readiness.check_ready),
    ],
    ids=["database", "schema", "settings"],
)
def test_readiness_failure_logs_type_only(monkeypatch, caplog, target, name, check):
    error = OSError(SECRET) if name != "get_settings" else readiness.ConfigError(SECRET)
    monkeypatch.setattr(target, name, _raiser(error))
    with caplog.at_level(logging.DEBUG):
        assert check() is False
    assert any(type(error).__name__ in m for m in caplog.messages)
    assert SECRET not in caplog.text and "Traceback" not in caplog.text


@pytest.mark.parametrize(
    "error,line",
    [
        (RuntimeError("x"), "Unhandled RuntimeError on GET /api/v1/coffees/{coffee_id}"),
        (
            OperationalError("SELECT 1", (), type("_Timeout", (Exception,), {"sqlstate": "57014"})()),
            "Statement timeout: OperationalError sqlstate=57014 on GET /api/v1/coffees/{coffee_id}",
        ),
    ],
    ids=["unhandled", "statement-timeout"],
)
def test_error_logs_use_the_route_template(api_no_raise, monkeypatch, caplog, error, line):
    monkeypatch.setattr(service, "get_coffee", _raiser(error))
    with caplog.at_level(logging.DEBUG):
        api_no_raise.get("/api/v1/coffees/987654")
    assert line in caplog.messages
    assert not any("987654" in r.getMessage() for r in caplog.records if r.name.startswith("app."))


def test_access_log_drops_the_query_string(caplog):
    """Replays uvicorn's access call; importing the app installs the filter."""
    with caplog.at_level(logging.INFO, logger="uvicorn.access"):
        logging.getLogger("uvicorn.access").info(
            '%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "GET", f"/api/v1/coffees?q={SECRET}", "1.1", 500
        )
    assert '127.0.0.1:1 - "GET /api/v1/coffees HTTP/1.1" 500' in caplog.messages
    assert SECRET not in caplog.text
