"""Log redaction: device session ids, driver text in ``guarded()`` and connection cleanup."""

import asyncio
import logging
from types import SimpleNamespace
from contextlib import asynccontextmanager

import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.dialects.postgresql.psycopg import _log_notices
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from uvicorn import Config
from uvicorn.lifespan.on import LifespanOn

import app.main as main_module
from app.core import errors
from app.db import log_redaction
from app.db import session as db_session
from app.library import service

SECRET = "s3cret-invite-code-owner@example.com"
SESSION_ID = "9f1c2d7ab4e84c0e8d3a5b6c7d8e9f00"


@pytest.mark.parametrize("suffix", ["", "/", "?x=1"])
def test_access_log_masks_the_device_session_id(caplog, suffix):
    """Replays uvicorn's access call; importing the app installs the filter."""
    with caplog.at_level(logging.INFO, logger="uvicorn.access"):
        logging.getLogger("uvicorn.access").info(
            '%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "DELETE", f"/api/v1/auth/sessions/{SESSION_ID}{suffix}", "1.1", 204
        )
    assert '127.0.0.1:1 - "DELETE /api/v1/auth/sessions/{session_public_id} HTTP/1.1" 204' in caplog.messages
    assert SESSION_ID not in caplog.text


class _PgOrig(Exception):
    sqlstate = "23514"


@pytest.mark.parametrize(
    "orig,summary",
    [
        (Exception("brew_private_note"), "IntegrityError"),
        (_PgOrig("brew_private_note"), "IntegrityError sqlstate=23514"),
        (_PgOrig(f"check violated\\nDETAIL:  Failing row contains (brew_private_note, {SECRET})."), "IntegrityError sqlstate=23514"),
    ],
    ids=["sqlite-token", "postgresql-token", "postgresql-detail"],
)
def test_guarded_logs_class_and_sqlstate_only(caplog, orig, summary):
    with caplog.at_level(logging.DEBUG), pytest.raises(IntegrityError):
        with errors.guarded(Session()):
            raise IntegrityError("INSERT", (), orig)
    assert f"Inventory invariant violated: {summary}" in caplog.messages
    assert "brew_private_note" not in caplog.text and SECRET not in caplog.text


def _fail(*_a, **_k):
    raise RuntimeError(f"cleanup {SECRET}")


def _database_records(caplog):
    return [r for r in caplog.records if r.name.split(".")[0] in ("sqlalchemy", "psycopg")]


def _assert_cleanup_redacted(caplog):
    assert log_redaction.MESSAGE % "RuntimeError" in caplog.messages
    assert all(r.levelno >= logging.WARNING for r in _database_records(caplog))
    assert any(r.name.startswith("sqlalchemy.pool") for r in caplog.records)
    assert SECRET not in caplog.text and "Traceback" not in caplog.text


@pytest.mark.parametrize("method", ["do_rollback", "do_close"])
def test_pool_cleanup_failure_while_unwinding_is_redacted(migrated_db, monkeypatch, caplog, method):
    engine = db_session.get_engine()
    conn = engine.raw_connection()
    # SQLAlchemy sets its own WARN threshold, so the root level alone would hide its INFO records.
    with caplog.at_level(logging.DEBUG, logger="sqlalchemy.pool"), monkeypatch.context() as patch:
        patch.setattr(engine.dialect, method, _fail)
        try:
            raise ValueError(f"request {SECRET}")
        except ValueError:  # the cleanup error chains this one
            if method == "do_close":
                conn.invalidate()
            else:
                conn.close()
    _assert_cleanup_redacted(caplog)


def test_pool_connect_failure_writes_nothing_private_at_debug(migrated_db, monkeypatch, caplog):
    engine = db_session.get_engine()
    engine.dispose()
    with caplog.at_level(logging.DEBUG, logger="sqlalchemy.pool"), monkeypatch.context() as patch:
        patch.setattr(engine.dialect.loaded_dbapi, "connect", _fail)
        with pytest.raises(Exception):
            engine.raw_connection()
    assert not _database_records(caplog)  # SQLAlchemy only reports this at DEBUG
    assert SECRET not in caplog.text


def test_request_session_cleanup_failure_is_redacted(api_no_raise, monkeypatch, caplog):
    """The rollback in ``get_db`` fails while the request's own error is unwinding."""

    def boom(db, *_a, **_k):
        db.execute(text("SELECT 1"))
        monkeypatch.setattr(db_session.get_engine().dialect, "do_rollback", _fail)
        raise ValueError(f"request {SECRET}")

    monkeypatch.setattr(service, "list_coffees", boom)
    with caplog.at_level(logging.DEBUG), caplog.at_level(logging.DEBUG, logger="sqlalchemy.pool"):
        resp = api_no_raise.get("/api/v1/coffees")
    monkeypatch.undo()
    assert resp.status_code == 500 and resp.json() == {"detail": "Internal server error.", "code": "internal_error"}
    assert any(m.startswith("Unhandled ") for m in caplog.messages)
    assert SECRET not in caplog.text and "Traceback" not in caplog.text


@pytest.mark.parametrize(
    "pgcode,status,label",
    [("57014", 503, "Statement timeout"), ("55P03", 503, "Database busy"), ("08006", 503, "Database unavailable")],
    ids=["statement-timeout", "contention", "connection"],
)
def test_handled_database_errors_log_class_sqlstate_and_route(api_no_raise, monkeypatch, caplog, pgcode, status, label):
    orig = type("_Orig", (Exception,), {"sqlstate": pgcode})(SECRET)

    def boom(*_a, **_k):
        raise OperationalError("SELECT 1", (SECRET,), orig)

    monkeypatch.setattr(service, "get_coffee", boom)
    with caplog.at_level(logging.DEBUG):
        resp = api_no_raise.get("/api/v1/coffees/987654")
    assert resp.status_code == status
    assert f"{label}: OperationalError sqlstate={pgcode} on GET /api/v1/coffees/{{coffee_id}}" in caplog.messages
    assert SECRET not in caplog.text


@pytest.mark.parametrize(
    "msg,extra",
    [('%s - "WebSocket %s" 403', ()), ('%s - "WebSocket %s" [accepted]', ()), ('%s - "WebSocket %s" %d', (401,))],
    ids=["rejected", "accepted", "status"],
)
def test_websocket_log_drops_query_and_session_id(caplog, msg, extra):
    """Replays uvicorn's upgrade records, which go to ``uvicorn.error`` without an exception."""
    path = f"/api/v1/auth/sessions/{SESSION_ID}?token={SECRET}"
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        logging.getLogger("uvicorn.error").info(msg, "127.0.0.1:1", path, *extra)
    assert any('"WebSocket /api/v1/auth/sessions/{session_public_id}"' in m for m in caplog.messages)
    assert SESSION_ID not in caplog.text and SECRET not in caplog.text


def test_engine_debug_logging_never_writes_result_rows(migrated_db, caplog):
    with caplog.at_level(logging.DEBUG, logger="sqlalchemy.engine"):
        with db_session.get_engine().connect() as conn:
            row = conn.execute(text("SELECT :v AS private_note"), {"v": SECRET}).one()
    assert row.private_note == SECRET
    assert not _database_records(caplog)
    assert SECRET not in caplog.text


def _run_lifespan(application):
    """uvicorn's own lifespan driver, without binding a port."""

    async def run():
        config = Config(application, lifespan="on", log_config=None)
        config.load()
        lifespan = LifespanOn(config)
        await lifespan.startup()
        if not lifespan.should_exit:
            await lifespan.shutdown()

    asyncio.run(run())


def test_startup_failure_logs_the_class_only(monkeypatch, caplog):
    monkeypatch.setattr(main_module, "_settings_or_none", _fail)
    with caplog.at_level(logging.DEBUG, logger="uvicorn.error"):
        _run_lifespan(main_module.app)
    assert "Application lifespan failed: RuntimeError" in caplog.messages
    assert SECRET not in caplog.text and "Traceback" not in caplog.text


def test_shutdown_failure_logs_the_class_only(caplog):
    @asynccontextmanager
    async def lifespan(_app):
        yield
        _fail()

    with caplog.at_level(logging.DEBUG, logger="uvicorn.error"):
        _run_lifespan(FastAPI(lifespan=lifespan))
    assert "Application lifespan failed: RuntimeError" in caplog.messages
    assert SECRET not in caplog.text and "Traceback" not in caplog.text


class _Connection:
    def __repr__(self):
        return "<psycopg.Connection (host=db.internal user=beanlog_app database=beanlog_private)>"


class _DriverConnectionError(Exception):
    """Like a psycopg connection failure before the server sent any SQLSTATE."""


_DriverConnectionError.__module__ = "psycopg"


@pytest.mark.parametrize(
    "orig,label",
    [(Exception("database is locked"), "Database busy"), (_DriverConnectionError(SECRET), "Database unavailable")],
    ids=["sqlite-lock", "connection-without-code"],
)
def test_handled_database_errors_without_a_code_log_sqlstate_none(api_no_raise, monkeypatch, caplog, orig, label):
    def boom(*_a, **_k):
        raise OperationalError("SELECT 1", (SECRET,), orig)

    monkeypatch.setattr(service, "get_coffee", boom)
    with caplog.at_level(logging.DEBUG):
        resp = api_no_raise.get("/api/v1/coffees/987654")
    assert resp.status_code == 503
    assert f"{label}: OperationalError sqlstate=none on GET /api/v1/coffees/{{coffee_id}}" in caplog.messages
    assert SECRET not in caplog.text


def test_every_database_logger_withholds_messages_arguments_and_tracebacks(migrated_db, caplog, monkeypatch):
    names = sorted(
        name
        for name, logger in logging.root.manager.loggerDict.items()
        if name.split(".")[0] in ("sqlalchemy", "psycopg") and isinstance(logger, logging.Logger)
    )
    names += ["psycopg.created_later", "sqlalchemy.created.later"]
    assert {"sqlalchemy.dialects.postgresql", "sqlalchemy.engine.Engine", "psycopg.created_later"} <= set(names)
    for name in names:
        logger = logging.getLogger(name)
        monkeypatch.setattr(logger, "disabled", False)  # alembic's fileConfig disables some
        with caplog.at_level(logging.DEBUG, logger=name):
            caplog.clear()
            try:
                raise RuntimeError(SECRET)
            except RuntimeError as exc:
                logger.debug("debug %s", SECRET)
                logger.info("info %s", SECRET)
                logger.error(f"message {SECRET} %s %r", SECRET, _Connection(), exc_info=exc, stack_info=True)
        assert [(r.name, r.levelno, r.getMessage()) for r in caplog.records] == [
            (name, logging.ERROR, log_redaction.MESSAGE % "RuntimeError")
        ], name
        assert SECRET not in caplog.text and "db.internal" not in caplog.text, name


class _Connection:
    def __repr__(self):
        return "<psycopg.Connection (host=db.internal user=beanlog_app database=beanlog_private)>"


@pytest.mark.parametrize(
    "emit,expected",
    [
        (lambda: _log_notices(SimpleNamespace(severity="NOTICE", message_primary=SECRET)), []),
        (
            lambda: logging.getLogger("psycopg").warning(
                "error ignored terminating %r: %s", _Connection(), ValueError(SECRET)
            ),
            ["ValueError"],
        ),
        (lambda: logging.getLogger("psycopg").warning("notice %s", SECRET), ["none"]),
        (
            lambda: logging.getLogger("sqlalchemy.pool.impl.QueuePool").error(
                f"The garbage collector is cleaning up {_Connection()!r}"
            ),
            ["none"],
        ),
    ],
    ids=["postgresql-diagnostic", "psycopg-pipeline-cleanup", "no-exception", "preformatted-connection"],
)
def test_database_library_call_sites(caplog, emit, expected):
    with caplog.at_level(logging.DEBUG, logger="sqlalchemy"), caplog.at_level(logging.DEBUG, logger="psycopg"):
        emit()
    assert caplog.messages == [log_redaction.MESSAGE % name for name in expected]
    for private in (SECRET, "db.internal", "beanlog_app", "beanlog_private"):
        assert private not in caplog.text
