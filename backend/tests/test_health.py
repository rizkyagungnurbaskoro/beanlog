from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.db import session as session_mod
from app.main import app, get_readiness_check

UNAVAILABLE = {"status": "unavailable", "database": "error"}


def assert_sanitized(resp, *secrets):
    """503 with the fixed body; no secret/path/driver detail anywhere in it."""
    assert resp.status_code == 503
    assert resp.json() == UNAVAILABLE
    for bad in ("sqlite", "Traceback", *secrets):
        assert bad not in resp.text


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "service": "beanlog"}


def test_api_v1(client):
    r = client.get("/api/v1")
    assert r.status_code == 200
    assert r.json() == {"message": "Welcome to BeanLog!"}


def test_docs(client):
    assert client.get("/docs").status_code == 200


def test_ready_ok(client):
    r = client.get("/health/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "ok"}


def test_ready_503_when_check_returns_false(client):
    app.dependency_overrides[get_readiness_check] = lambda: (lambda: False)
    assert_sanitized(client.get("/health/ready"))


def test_ready_503_engine_init_failure(client, monkeypatch, tmp_path):
    bad = str(tmp_path / "missing" / "x" / "beanlog.db")  # parent dirs never created
    assert not Path(bad).parent.exists()
    monkeypatch.setenv("BEANLOG_DATABASE_URL", f"sqlite:///{bad}")
    session_mod.reset_db_state()
    from app.core.config import get_settings

    get_settings.cache_clear()
    assert_sanitized(client.get("/health/ready"), bad, str(tmp_path), "missing")


def test_ready_503_missing_explicit_data_dir(client, monkeypatch, tmp_path):
    from app.core.config import get_settings

    missing = tmp_path / "missing_dir"
    monkeypatch.delenv("BEANLOG_DATABASE_URL")
    monkeypatch.setenv("BEANLOG_DATA_DIR", str(missing))
    session_mod.reset_db_state()
    get_settings.cache_clear()
    assert_sanitized(client.get("/health/ready"), str(missing), "missing_dir")


def test_ready_503_query_failure(client, monkeypatch, tmp_path):
    secret = str(tmp_path / "secret" / "path.db")

    class BoomSession:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, *a, **k):
            raise OperationalError("SELECT 1", {}, Exception("unable to open " + secret))

    # context: undo the patch before fixture teardown
    with monkeypatch.context() as m:
        m.setattr(session_mod, "get_session_factory", lambda: BoomSession)
        resp = client.get("/health/ready")
    assert_sanitized(resp, secret, "secret")


def test_ready_503_invalid_settings_value(client, monkeypatch):
    monkeypatch.setenv("BEANLOG_ENV", "bogus")
    monkeypatch.delenv("BEANLOG_DATABASE_URL", raising=False)
    session_mod.reset_db_state()
    from app.core.config import get_settings

    get_settings.cache_clear()
    assert_sanitized(client.get("/health/ready"), "bogus")


def test_unexpected_error_is_not_swallowed(monkeypatch):
    def boom():
        raise RuntimeError("programming error")

    with monkeypatch.context() as m:
        m.setattr(session_mod, "get_session_factory", boom)
        with TestClient(app, raise_server_exceptions=True) as c:
            with pytest.raises(RuntimeError):
                c.get("/health/ready")
