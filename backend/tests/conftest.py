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


@pytest.fixture(scope="session", autouse=True)
def _fast_password_hashing():
    """Argon2id with tiny parameters for speed; production parameters are asserted in
    test_identity.py against the real module constants."""
    from argon2 import PasswordHasher, Type

    from app.identity import passwords

    original = passwords._hasher, passwords._DUMMY_HASH
    passwords._hasher = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1, type=Type.ID)
    passwords._DUMMY_HASH = passwords._hasher.hash("dummy-for-tests")
    yield
    passwords._hasher, passwords._DUMMY_HASH = original


@pytest.fixture
def client():
    with TestClient(app, headers={"X-BeanLog-CSRF": "1"}) as c:
        yield c
    app.dependency_overrides.clear()


# --- library fixtures --------------------------------------------------------

from datetime import datetime, timedelta, timezone  # noqa: E402
from pathlib import Path as _Path  # noqa: E402


@pytest.fixture
def migrated_db(isolated_db):
    """Run `alembic upgrade head` on the isolated temp DB (URL from the env var)."""
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(_Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")
    reset_db_state()  # fresh engine for the app under test
    engine = get_engine()
    # Workspace 1: target of raw-SQL fixtures (workspace_id = 1); the `api` account
    # claims it. Other synthetic accounts get their own workspaces.
    from sqlalchemy import text as _text

    with engine.begin() as conn:
        conn.execute(_text(
            "INSERT INTO workspace (id, public_id, name, kind, legacy_unclaimed, created_at) "
            "VALUES (1, '00000000-0000-7000-8000-000000000001', 'Fixture workspace', 'personal', 1, '2025-01-01 00:00:00')"
        ))
    return engine


@pytest.fixture
def api(migrated_db):
    """Signed in as a synthetic account in its own workspace (Phase 7A)."""
    from tests.auth_helpers import authed_client

    with authed_client(claim=True) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def api_no_raise(migrated_db):
    """Client that returns 500 responses instead of re-raising server exceptions."""
    from tests.auth_helpers import authed_client

    with authed_client(claim=True, raise_server_exceptions=False) as c:
        yield c
    app.dependency_overrides.clear()


class FakeClock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def set(self, value: datetime) -> None:
        self.now = value

    def tick(self, **kwargs) -> datetime:
        self.now = self.now + timedelta(**kwargs)
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch):
    """Fixed, advanceable clock patched into every `utcnow` binding."""
    import app.core.clock as clock_mod
    import app.library.models as models_mod
    import app.library.service as service_mod

    fake = FakeClock(datetime(2025, 6, 15, 12, 0, 0, tzinfo=timezone.utc))
    monkeypatch.setattr(clock_mod, "utcnow", fake)
    monkeypatch.setattr(service_mod, "utcnow", fake)
    monkeypatch.setattr(models_mod, "utcnow", fake)
    # Column defaults/onupdate captured the original function at class definition.
    for model in (models_mod.Roaster, models_mod.Coffee):
        for name in ("created_at", "updated_at"):
            col = model.__table__.c[name]
            for attr in ("default", "onupdate"):
                d = getattr(col, attr)
                if d is not None:
                    monkeypatch.setattr(d, "arg", lambda _ctx, _f=fake: _f(), raising=True)
    return fake
