"""Shared fixtures. Every test runs against an isolated database.

Backends (Phase 7B):
* SQLite (default): a temp file per test.
* PostgreSQL: ``BEANLOG_TEST_DATABASE=postgresql`` and ``BEANLOG_TEST_PG_ADMIN_URL``
  (a DISPOSABLE cluster, ``scripts/pg-dev.sh``). The schema is migrated once into a
  template; every test gets its own copy. The application connects as the runtime role
  ``beanlog_app`` (no ownership, no BYPASSRLS), so the whole suite runs under row-level
  security; operator tools get the maintenance role.

Markers: ``sqlite_only(reason)`` for tests of SQLite mechanics (file storage, PRAGMAs,
trigger DDL, the SQLite migration history) and ``postgresql_only`` for tests of
PostgreSQL mechanics. The other backend reports them as skipped with the reason.
"""

import itertools
from typing import Optional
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


PG_MODE = os.environ.get("BEANLOG_TEST_DATABASE", "sqlite") == "postgresql"
# Read once: isolated_db clears every BEANLOG_* variable before each test.
MIGRATE_EACH = os.environ.get("BEANLOG_TEST_MIGRATE_EACH") == "1"
_PG_ADMIN_URL = os.environ.get("BEANLOG_TEST_PG_ADMIN_URL")
_pg_counter = itertools.count(1)


def pytest_configure(config):
    config.addinivalue_line("markers", "sqlite_only(reason): exercises SQLite-specific mechanics")
    config.addinivalue_line(
        "markers",
        "serial: changes cluster-wide state (roles) or is timing-sensitive; scripts/test.sh runs it alone",
    )
    config.addinivalue_line("markers", "postgresql_only: needs BEANLOG_TEST_DATABASE=postgresql")
    if PG_MODE and not _PG_ADMIN_URL:
        raise pytest.UsageError("BEANLOG_TEST_DATABASE=postgresql needs BEANLOG_TEST_PG_ADMIN_URL (scripts/pg-dev.sh env)")


def pytest_collection_modifyitems(config, items):
    for item in items:
        if PG_MODE:
            marker = item.get_closest_marker("sqlite_only")
            if marker is not None:
                reason = marker.args[0] if marker.args else marker.kwargs.get("reason", "")
                item.add_marker(pytest.mark.skip(reason=f"SQLite-specific: {reason}"))
        elif item.get_closest_marker("postgresql_only") is not None:
            item.add_marker(pytest.mark.skip(reason="PostgreSQL-specific (BEANLOG_TEST_DATABASE=postgresql)"))


@pytest.fixture(scope="session", autouse=True)
def _no_sqlite_files_in_pg_mode():
    """PostgreSQL mode: a SQLite-only test that slipped through would make sqlite3 create
    an empty file named after the PostgreSQL database. Refuse instead of littering."""
    if not PG_MODE:
        yield
        return
    import sqlite3

    real = sqlite3.connect

    def guarded(database, *args, **kwargs):
        path = str(database).removeprefix("file:").split("?")[0]
        if path != ":memory:" and not os.path.isabs(path):
            raise RuntimeError(f"SQLite connection to relative path {path!r} in PostgreSQL mode (SQLite-only test?)")
        return real(database, *args, **kwargs)

    sqlite3.connect = guarded
    yield
    sqlite3.connect = real


@pytest.fixture(scope="session")
def pg_cluster():
    """The disposable cluster with BeanLog roles and a migrated template database."""
    if not PG_MODE:
        pytest.skip("PostgreSQL-specific (BEANLOG_TEST_DATABASE=postgresql)")
    from app.devtools.pgdev import Cluster

    cluster = Cluster.prepare(_PG_ADMIN_URL)
    cluster.reap_stale_test_databases()
    template = f"beanlog_t_tpl_{os.getpid()}"
    cluster.create_database(template)
    cluster.migrate(template)
    cluster.mark_template(template)
    cluster.template = template  # type: ignore[attr-defined]
    yield cluster
    cluster.drop_database(template)


@pytest.fixture(scope="session", autouse=True)
def _default_db_untouched():
    before = _snapshot()
    yield
    assert _snapshot() == before, "tests created or modified the default database"


@pytest.fixture(autouse=True)
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest):
    for key in [k for k in os.environ if k.startswith("BEANLOG_")]:
        monkeypatch.delenv(key)
    # Never let a real backend/.env leak into any Settings() built by a test.
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("BEANLOG_DATA_DIR", str(data_dir))
    pg_name = None
    if PG_MODE:
        cluster = request.getfixturevalue("pg_cluster")
        pg_name = next_pg_name()
        cluster.create_database(pg_name, template=cluster.template)
        use_pg_database(monkeypatch, cluster, pg_name)
    else:
        monkeypatch.setenv("BEANLOG_DATABASE_URL", f"sqlite:///{data_dir / 'test.db'}")
    reset_db_state()
    get_settings.cache_clear()
    yield
    app.dependency_overrides.clear()
    reset_db_state()
    get_settings.cache_clear()
    if pg_name is not None:
        request.getfixturevalue("pg_cluster").drop_database(pg_name)


def use_pg_database(monkeypatch, cluster, name: str) -> None:
    """Point the app (all three roles) at another per-test PostgreSQL database."""
    monkeypatch.setenv("BEANLOG_DATABASE_URL", cluster.url("beanlog_app", name))
    monkeypatch.setenv("BEANLOG_ADMIN_DATABASE_URL", cluster.url("beanlog_maint", name))
    monkeypatch.setenv("BEANLOG_MIGRATION_DATABASE_URL", cluster.url("beanlog_owner", name))
    reset_db_state()
    get_settings.cache_clear()


def next_pg_name() -> str:
    """A per-test database name that the stale-database reaper recognises."""
    return f"beanlog_t_{os.getpid()}_{next(_pg_counter)}"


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


def _alembic_upgrade_head() -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(_Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
def sqlite_template(tmp_path_factory):
    """One SQLite database migrated to head per test session; each test gets a private
    byte-for-byte copy (the SQLite counterpart of the PostgreSQL template database).
    Migrating an empty database is deterministic (no rows, so no time- or id-dependent
    data), so the copy is identical to a per-test `alembic upgrade head`, about 100 times
    cheaper. BEANLOG_TEST_MIGRATE_EACH=1 restores a full migration per test (release tier)."""
    path = tmp_path_factory.mktemp("sqlite-template") / "template.db"
    with pytest.MonkeyPatch.context() as mp:  # same guards as isolated_db: no shell or .env leaks
        for key in [k for k in os.environ if k.startswith("BEANLOG_")]:
            mp.delenv(key)
        mp.setitem(Settings.model_config, "env_file", None)
        mp.setenv("BEANLOG_DATA_DIR", str(path.parent))
        mp.setenv("BEANLOG_DATABASE_URL", f"sqlite:///{path}")
        get_settings.cache_clear()
        try:
            _alembic_upgrade_head()
        finally:
            reset_db_state()
    get_settings.cache_clear()
    path.chmod(0o444)  # copies are writable; a test that tried to write the template fails loudly
    return path


@pytest.fixture
def migrated_db(isolated_db, request):
    """The isolated temp DB at Alembic head: a private copy of the session template (or a
    full per-test migration with BEANLOG_TEST_MIGRATE_EACH=1); PostgreSQL copies its own
    migrated template database in `isolated_db`."""
    if not PG_MODE:
        target = _Path(os.environ["BEANLOG_DATABASE_URL"].removeprefix("sqlite:///"))
        if MIGRATE_EACH or target.exists():
            _alembic_upgrade_head()  # a test that prepared its own database first
        else:
            import shutil

            shutil.copyfile(request.getfixturevalue("sqlite_template"), target)  # mode: default, writable
    reset_db_state()  # fresh engine for the app under test
    return seed_fixture_workspace()


def seed_fixture_workspace():
    """Workspace 1: target of raw-SQL fixtures (workspace_id = 1); the `api` account
    claims it. Other synthetic accounts get their own workspaces."""
    from sqlalchemy import text as _text

    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(_text(
            "INSERT INTO workspace (id, public_id, name, kind, legacy_unclaimed, created_at) "
            "VALUES (1, '00000000-0000-7000-8000-000000000001', 'Fixture workspace', 'personal', :legacy, :created)"
        ), {"legacy": True, "created": datetime(2025, 1, 1, tzinfo=timezone.utc) if PG_MODE else "2025-01-01 00:00:00"})
    if PG_MODE:  # an explicit id does not advance the identity sequence (owner-only);
        # only workspace.id was given explicitly, so only its sequence needs to move
        advance_sequences(["workspace"])
        return raw_engine()
    return engine


def raw_engine(workspace_id: int = 1):
    """PostgreSQL stand-in for a raw SQLite connection in tests: the runtime role with the
    workspace context pinned for the whole connection (test-only; the app sets it per
    transaction). Constraints, triggers and RLS still apply; other workspaces stay hidden."""
    from sqlalchemy import create_engine, event
    from sqlalchemy.pool import NullPool

    eng = create_engine(os.environ["BEANLOG_DATABASE_URL"], poolclass=NullPool, connect_args={"options": "-c TimeZone=UTC"})

    @event.listens_for(eng, "connect")
    def _pin(dbapi_conn, _record):
        with dbapi_conn.cursor() as cur:
            cur.execute("SELECT set_config('beanlog.workspace_id', %s, false)", (str(workspace_id),))
        dbapi_conn.commit()

    return eng


def owner_engine():
    """PostgreSQL schema-owner connection for test setup that the runtime role may not do."""
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool

    return create_engine(os.environ["BEANLOG_MIGRATION_DATABASE_URL"], poolclass=NullPool)


def advance_sequences(tables: Optional[list[str]] = None) -> None:
    """After raw inserts with explicit ids (PostgreSQL): move the identity sequences (of
    ``tables``, default all) past the highest id, as the SQLite import tool does."""
    from sqlalchemy import text as _text

    eng = owner_engine()
    try:
        with eng.begin() as conn:
            rows = conn.execute(_text(
                "SELECT c.relname, a.attname FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
                "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND a.attidentity <> ''"
            )).all()
            if tables is not None:
                rows = [r for r in rows if r[0] in tables]
            for table, column in rows:
                conn.execute(_text(
                    f"SELECT setval(pg_get_serial_sequence('{table}', '{column}'), "
                    f"GREATEST((SELECT max({column}) FROM {table}), 0) + 1, false)"
                ))
    finally:
        eng.dispose()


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
