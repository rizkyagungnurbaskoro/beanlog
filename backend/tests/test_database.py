import threading

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import QueuePool

from app.core.config import DEFAULT_DATA_DIR, DATABASE_FILENAME, get_settings
from app.db import session as session_mod
from app.db.session import (
    create_db_engine,
    get_db,
    get_engine,
    get_session_factory,
    is_engine_initialized,
    reset_db_state,
)


def make_tables(engine):
    with engine.begin() as c:
        c.execute(text("CREATE TABLE parent (id INTEGER PRIMARY KEY)"))
        c.execute(
            text(
                "CREATE TABLE child (id INTEGER PRIMARY KEY, "
                "parent_id INTEGER NOT NULL REFERENCES parent(id))"
            )
        )
        c.execute(text("CREATE TABLE t (v INTEGER)"))


def count(engine, table="t"):
    with engine.connect() as c:
        return c.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()


def test_connectivity(engine):
    with engine.connect() as c:
        assert c.execute(text("SELECT 1")).scalar() == 1


@pytest.mark.sqlite_only("SQLite file paths and PRAGMA foreign_keys (always on in PostgreSQL)")
def test_foreign_keys_pragma_on_all_connections(engine):
    for _ in range(2):
        with engine.connect() as c:
            assert c.execute(text("PRAGMA foreign_keys")).scalar() == 1
    c1, c2 = engine.connect(), engine.connect()  # two distinct pooled connections
    try:
        for c in (c1, c2):
            assert c.execute(text("PRAGMA foreign_keys")).scalar() == 1
    finally:
        c1.close()
        c2.close()


@pytest.mark.sqlite_only("SQLite file paths and PRAGMA foreign_keys (always on in PostgreSQL)")
def test_foreign_keys_pragma_on_factory_sessions():
    for _ in range(2):
        with get_session_factory()() as s:
            assert s.execute(text("PRAGMA foreign_keys")).scalar() == 1


@pytest.mark.sqlite_only("creates scratch tables; the PostgreSQL runtime role has no DDL privilege (tests/test_pg_security.py), session semantics: tests/test_pg_concurrency.py")
def test_foreign_key_violation_raises(engine, db_session):
    make_tables(engine)
    with pytest.raises(IntegrityError):
        db_session.execute(text("INSERT INTO child (parent_id) VALUES (999)"))
        db_session.commit()
    db_session.rollback()
    db_session.execute(text("INSERT INTO parent (id) VALUES (1)"))
    db_session.execute(text("INSERT INTO child (parent_id) VALUES (1)"))
    db_session.commit()


@pytest.mark.sqlite_only("creates scratch tables; the PostgreSQL runtime role has no DDL privilege (tests/test_pg_security.py), session semantics: tests/test_pg_concurrency.py")
def test_failed_request_persists_nothing_and_releases_write_lock(engine):
    make_tables(engine)
    gen = get_db()
    s = next(gen)
    s.execute(text("INSERT INTO t VALUES (1)"))  # takes the SQLite write lock
    with pytest.raises(ValueError):
        gen.throw(ValueError("boom"))
    assert count(engine) == 0
    # A later request can write immediately (a leaked lock would block until the
    # 5 s busy timeout and then fail) and sees only its own data.
    gen2 = get_db()
    s2 = next(gen2)
    s2.execute(text("INSERT INTO t VALUES (2)"))
    s2.commit()
    gen2.close()
    assert count(engine) == 1
    assert engine.pool.checkedout() == 0


@pytest.mark.sqlite_only("creates scratch tables; the PostgreSQL runtime role has no DDL privilege (tests/test_pg_security.py), session semantics: tests/test_pg_concurrency.py")
def test_get_db_explicit_commit_persists(engine):
    make_tables(engine)
    gen = get_db()
    s = next(gen)
    s.execute(text("INSERT INTO t VALUES (1)"))
    s.commit()
    gen.close()
    assert count(engine) == 1


@pytest.mark.sqlite_only("creates scratch tables; the PostgreSQL runtime role has no DDL privilege (tests/test_pg_security.py), session semantics: tests/test_pg_concurrency.py")
def test_get_db_never_autocommits(engine):
    make_tables(engine)
    gen = get_db()
    s = next(gen)
    s.execute(text("INSERT INTO t VALUES (1)"))
    with get_session_factory()() as other:
        assert other.execute(text("SELECT COUNT(*) FROM t")).scalar() == 0
    with pytest.raises(StopIteration):
        next(gen)  # normal completion: still no commit
    assert count(engine) == 0


def test_get_db_closes_session_on_exit_and_error(engine):
    assert isinstance(engine.pool, QueuePool)
    gen = get_db()
    s = next(gen)
    s.execute(text("SELECT 1"))
    assert engine.pool.checkedout() == 1
    gen.close()
    assert engine.pool.checkedout() == 0
    assert not s.in_transaction()

    gen = get_db()
    s = next(gen)
    s.execute(text("SELECT 1"))
    with pytest.raises(RuntimeError):
        gen.throw(RuntimeError("x"))
    assert engine.pool.checkedout() == 0


def test_get_db_yields_distinct_sessions():
    g1, g2 = get_db(), get_db()
    s1, s2 = next(g1), next(g2)
    assert s1 is not s2
    g1.close()
    g2.close()


@pytest.mark.sqlite_only("SQLite file paths and PRAGMA foreign_keys (always on in PostgreSQL)")
def test_two_databases_are_isolated(engine, tmp_path):
    other = create_db_engine(f"sqlite:///{tmp_path / 'other.db'}")
    try:
        with engine.begin() as c:
            c.execute(text("CREATE TABLE only_here (id INTEGER)"))
        with other.connect() as c:
            names = c.execute(
                text("SELECT name FROM sqlite_master WHERE name='only_here'")
            ).all()
        assert names == []
    finally:
        other.dispose()


@pytest.mark.sqlite_only("SQLite file paths and PRAGMA foreign_keys (always on in PostgreSQL)")
def test_active_db_is_under_tmp_path_not_default(engine, tmp_path):
    path = engine.url.database
    assert path.startswith(str(tmp_path))
    assert path != str(DEFAULT_DATA_DIR / DATABASE_FILENAME)
    assert get_settings().resolved_database_url.endswith(path)


def test_reset_db_state_disposes_then_clears(monkeypatch):
    old = get_engine()
    calls = []
    real = old.dispose
    monkeypatch.setattr(old, "dispose", lambda *a, **k: (calls.append(1), real())[1])
    reset_db_state()
    assert calls == [1]
    assert not is_engine_initialized()
    assert get_engine() is not old


def test_reset_without_engine_is_safe():
    reset_db_state()
    assert not is_engine_initialized()


def test_concurrent_first_use_creates_one_engine(monkeypatch):
    reset_db_state()
    created = []
    real_create = session_mod.create_db_engine

    def slow_create(*args, **kwargs):
        created.append(1)
        threading.Event().wait(0.05)  # widen the race window
        return real_create(*args, **kwargs)

    monkeypatch.setattr(session_mod, "create_db_engine", slow_create)
    n = 8
    barrier = threading.Barrier(n)
    seen = []

    def worker():
        barrier.wait()
        seen.append((get_engine(), get_session_factory()))

    threads = [threading.Thread(target=worker) for _ in range(n)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert len(created) == 1
    assert len({id(e) for e, _ in seen}) == 1
    assert len({id(f) for _, f in seen}) == 1


def test_check_database_true_and_false(monkeypatch, tmp_path):
    assert session_mod.check_database() is True
    missing = tmp_path / "missing" / "x" / "b.db"  # parent dirs never created
    monkeypatch.setenv("BEANLOG_DATABASE_URL", f"sqlite:///{missing}")
    get_settings.cache_clear()
    reset_db_state()
    assert session_mod.check_database() is False
