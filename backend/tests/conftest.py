"""Shared fixtures. Every test runs against an isolated temp SQLite DB."""

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import config
from app.core.config import Settings, get_settings
from app.db.session import get_engine, get_session_factory, reset_db_state
from app.main import app

_DEFAULT_DB = config.DEFAULT_DATA_DIR / config.DATABASE_FILENAME


def _snapshot() -> tuple[bool, int | None]:
    if _DEFAULT_DB.exists():
        return True, _DEFAULT_DB.stat().st_mtime_ns
    return False, None


@pytest.fixture(scope="session", autouse=True)
def _default_db_untouched():
    before = _snapshot()
    yield
    assert _snapshot() == before, "tests created or modified the default database"


@pytest.fixture(autouse=True)
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    for key in [k for k in os.environ if k.startswith("BEANLOG_")]:
        monkeypatch.delenv(key)
    # Never let a real backend/.env leak into any Settings() built by a test.
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("BEANLOG_DATA_DIR", str(data_dir))
    monkeypatch.setenv("BEANLOG_DATABASE_URL", f"sqlite:///{data_dir / 'test.db'}")
    reset_db_state()
    get_settings.cache_clear()
    yield
    app.dependency_overrides.clear()
    reset_db_state()
    get_settings.cache_clear()


@pytest.fixture
def settings():
    return get_settings()


@pytest.fixture
def engine():
    return get_engine()


@pytest.fixture
def db_session():
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
