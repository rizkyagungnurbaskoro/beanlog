"""write_transaction / require_write: lock discipline, cleanup and busy mapping."""

import sqlite3

from app.db.ownership import bind_workspace
import threading

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from app.core.errors import DatabaseBusyError, LedgerTransactionError, is_lock_error
from app.db import session as session_mod
from app.db.session import create_db_engine, require_write, write_transaction

pytestmark = pytest.mark.sqlite_only("BEGIN IMMEDIATE write-lock mechanics; PostgreSQL advisory lock: tests/test_pg_concurrency.py")

NOW = "2026-01-01 00:00:00"


@pytest.fixture
def db_file(migrated_db):
    return migrated_db.url.database


@pytest.fixture
def make_session(db_file):
    engines = []

    def factory(busy_timeout_s=5.0):
        eng = create_db_engine(f"sqlite:///{db_file}", busy_timeout_s=busy_timeout_s)
        engines.append(eng)
        s = sessionmaker(bind=eng)()
        bind_workspace(s, 1)  # workspace 1 is created by `migrated_db`
        return s

    yield factory
    for e in engines:
        e.dispose()


@pytest.fixture
def session(make_session):
    s = make_session()
    yield s
    s.close()


def raw(db_file, timeout=0.1):
    con = sqlite3.connect(db_file, timeout=timeout, isolation_level=None)
    con.execute("PRAGMA foreign_keys=ON")
    return con


def roaster_count(db_file):
    con = raw(db_file)
    try:
        return con.execute("SELECT count(*) FROM roaster").fetchone()[0]
    finally:
        con.close()


def add_roaster(s, name="R"):
    s.execute(
        text("INSERT INTO roaster (workspace_id, public_id, name,is_favorite,created_at,updated_at) VALUES (:ws, substr(lower(hex(randomblob(18))),1,36), :n,0,:t,:t)"),
        {"n": name, "t": NOW, "ws": 1},
    )


def test_lock_held_before_any_read(session, db_file):
    other = raw(db_file, timeout=0.05)
    try:
        with write_transaction(session):
            session.execute(text("SELECT 1")).all()
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                other.execute("INSERT INTO roaster (workspace_id, public_id, name,is_favorite,created_at,updated_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), 'x',0,'a','a')")
            assert other.execute("SELECT count(*) FROM roaster").fetchone()[0] == 0  # reads still work
        other.execute("INSERT INTO roaster (workspace_id, public_id, name,is_favorite,created_at,updated_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), 'x',0,'a','a')")
    finally:
        other.close()


def test_lock_is_taken_by_context_entry_itself(session, db_file):
    """No query inside the block: the lock must already be held on entry."""
    other = raw(db_file, timeout=0.05)
    try:
        with write_transaction(session):
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                other.execute("BEGIN IMMEDIATE")
    finally:
        other.close()


def test_commit_path_persists_and_releases_lock(session, db_file):
    with write_transaction(session):
        add_roaster(session)
    assert roaster_count(db_file) == 1
    other = raw(db_file)
    other.execute("BEGIN IMMEDIATE")  # lock is free
    other.execute("ROLLBACK")
    other.close()
    assert "write_tx" not in session.info


def test_exception_rolls_back_and_releases(session, db_file):
    with pytest.raises(ValueError):
        with write_transaction(session):
            add_roaster(session)
            raise ValueError("boom")
    assert roaster_count(db_file) == 0
    assert "write_tx" not in session.info
    other = raw(db_file)
    other.execute("BEGIN IMMEDIATE")
    other.execute("ROLLBACK")
    other.close()


def test_session_reusable_after_write_transaction(session, db_file):
    with write_transaction(session):
        add_roaster(session, "a")
    with write_transaction(session):
        add_roaster(session, "b")
    assert roaster_count(db_file) == 2


def test_info_flag_present_inside_and_cleaned_in_all_paths(session, monkeypatch, make_session, db_file):
    with write_transaction(session):
        assert "write_tx" in session.info
    assert "write_tx" not in session.info
    with pytest.raises(RuntimeError):
        with write_transaction(session):
            raise RuntimeError("x")
    assert "write_tx" not in session.info
    with write_transaction(session):
        session.rollback()  # caller (wrongly) rolls back; flag must still be cleaned
    assert "write_tx" not in session.info
    s2 = make_session()
    monkeypatch.setattr(s2, "commit", lambda: (_ for _ in ()).throw(RuntimeError("commit failed")))
    with pytest.raises(RuntimeError, match="commit failed"):
        with write_transaction(s2):
            add_roaster(s2)
    assert "write_tx" not in s2.info
    assert roaster_count(db_file) == 0
    s2.close()


def test_info_flag_cleaned_on_busy_failure(make_session, db_file):
    holder = raw(db_file)
    holder.execute("BEGIN IMMEDIATE")
    s = make_session(busy_timeout_s=0.1)
    try:
        with pytest.raises(DatabaseBusyError):
            with write_transaction(s):
                pytest.fail("body must not run")
        assert "write_tx" not in s.info
        assert not s.in_transaction()
    finally:
        holder.execute("ROLLBACK")
        holder.close()
        s.close()


def test_refuses_after_prior_read(session):
    session.execute(text("SELECT 1"))
    with pytest.raises(LedgerTransactionError):
        with write_transaction(session):
            pytest.fail("body must not run")


def test_refuses_nested(session):
    with write_transaction(session):
        with pytest.raises(LedgerTransactionError):
            with write_transaction(session):
                pytest.fail("body must not run")
        # the outer transaction is intact
        assert session.in_transaction()
        add_roaster(session)


def test_require_write(session, db_file):
    with pytest.raises(LedgerTransactionError):
        require_write(session)  # outside
    with write_transaction(session):
        require_write(session)  # inside: fine
    with pytest.raises(LedgerTransactionError):
        require_write(session)  # after commit
    session.execute(text("SELECT 1"))  # an ordinary transaction is not a write transaction
    with pytest.raises(LedgerTransactionError):
        require_write(session)
    session.rollback()


def test_require_write_rejects_different_transaction(session):
    with write_transaction(session):
        require_write(session)
        session.info["write_tx"] = object()  # stale marker from some other transaction
        with pytest.raises(LedgerTransactionError):
            require_write(session)
        session.info["write_tx"] = session.get_transaction()  # restore for clean exit


def test_require_write_inactive_transaction(session):
    with write_transaction(session):
        tx = session.get_transaction()
        sp = session.begin_nested()
        sp.rollback()
        # outer still active
        require_write(session)
        assert tx.is_active


def test_busy_at_begin_maps_to_503_error(make_session, db_file):
    holder = raw(db_file)
    holder.execute("BEGIN IMMEDIATE")
    s = make_session(busy_timeout_s=0.1)
    try:
        with pytest.raises(DatabaseBusyError) as ei:
            with write_transaction(s):
                pass
    finally:
        holder.execute("ROLLBACK")
        holder.close()
        s.close()
    err = ei.value
    assert err.status_code == 503
    assert err.code == "database_busy"
    assert err.headers == {"Retry-After": "1"}
    assert "locked" not in err.detail.lower() and "sqlite" not in err.detail.lower()
    assert isinstance(err.__cause__, OperationalError)


def test_commit_time_lock_maps_to_busy(session, monkeypatch):
    def locked_commit():
        raise OperationalError("COMMIT", {}, sqlite3.OperationalError("database is locked"))

    monkeypatch.setattr(session, "commit", locked_commit)
    with pytest.raises(DatabaseBusyError):
        with write_transaction(session):
            add_roaster(session)
    assert "write_tx" not in session.info


def test_unrelated_operational_error_not_mapped(session):
    with pytest.raises(OperationalError) as ei:
        with write_transaction(session):
            session.execute(text("SELECT * FROM no_such_table"))
    assert not isinstance(ei.value, DatabaseBusyError)
    assert "no such table" in str(ei.value)
    assert "write_tx" not in session.info


@pytest.mark.parametrize(
    "exc,expected",
    [
        (OperationalError("s", {}, sqlite3.OperationalError("database is locked")), True),
        (OperationalError("s", {}, sqlite3.OperationalError("no such table: x")), False),
        (OperationalError("s", {}, sqlite3.OperationalError("database table is locked")), False),
        (OperationalError("s", {}, sqlite3.OperationalError("unable to open database file")), False),
        (sqlite3.OperationalError("database is locked"), False),  # not wrapped by SQLAlchemy
        (RuntimeError("database is locked"), False),
        (KeyboardInterrupt(), False),
    ],
)
def test_is_lock_error_truth_table(exc, expected):
    assert is_lock_error(exc) is expected


def test_read_sessions_hold_no_lock_and_do_not_block_writers(session, make_session, db_file):
    session.execute(text("SELECT count(*) FROM roaster WHERE roaster.workspace_id = :ws"), {"ws": 1}).all()  # ordinary read, tx left open
    other = make_session()
    with write_transaction(other):
        add_roaster(other)
    other.close()
    assert roaster_count(db_file) == 1
    session.rollback()


def test_reader_unaffected_while_write_lock_held(session, make_session):
    reader = make_session()
    with write_transaction(session):
        add_roaster(session)
        assert reader.execute(text("SELECT count(*) FROM roaster WHERE roaster.workspace_id = :ws"), {"ws": 1}).scalar() == 0
    reader.rollback()
    assert reader.execute(text("SELECT count(*) FROM roaster WHERE roaster.workspace_id = :ws"), {"ws": 1}).scalar() == 1
    reader.close()


def test_default_get_db_session_unaffected(migrated_db):
    gen = session_mod.get_db()
    s = next(gen)
    s.execute(text("SELECT 1"))
    assert "write_tx" not in s.info
    gen.close()


def test_two_writers_serialize_on_last_grams(make_session, db_file):
    """Both read the balance then consume it all; the lock forces one to see the other's write."""
    con = raw(db_file, timeout=5)
    con.execute("INSERT INTO coffee (workspace_id, public_id, name,is_blend,is_favorite,created_at,updated_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), 'c',0,0,'a','a')")
    con.execute("INSERT INTO coffee_bag (workspace_id, public_id, coffee_id,purchased_weight_mg,created_at,updated_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), 1,10000,'a','a')")
    con.execute(
        "INSERT INTO inventory_event (workspace_id, public_id, bag_id,event_type,delta_mg,occurred_at,created_at) "
        "VALUES (1, substr(lower(hex(randomblob(18))),1,36), 1,'purchase',10000,'a','a')"
    )
    con.close()

    first_in = threading.Event()
    release = threading.Event()
    results: dict[str, str] = {}

    def consume(name, wait_first):
        s = make_session(busy_timeout_s=5)
        try:
            with write_transaction(s):
                if wait_first:
                    first_in.set()
                    assert release.wait(5)
                else:
                    pass
                bal = s.execute(text("SELECT coalesce(sum(delta_mg),0) FROM inventory_event WHERE bag_id=1 AND inventory_event.workspace_id = :ws"), {"ws": 1}).scalar()
                if bal < 10000:
                    results[name] = "saw_updated_balance"
                    return
                s.execute(
                    text(
                        "INSERT INTO inventory_event (workspace_id, public_id, bag_id,event_type,delta_mg,occurred_at,created_at) "
                        "VALUES (:ws, substr(lower(hex(randomblob(18))),1,36), 1,'consumption',-10000,'a','a')"
                    ),
                    {"ws": 1},
                )
                results[name] = "consumed"
        except Exception as exc:  # noqa: BLE001
            results[name] = f"error:{type(exc).__name__}"
        finally:
            s.close()

    t1 = threading.Thread(target=consume, args=("a", True))
    t1.start()
    assert first_in.wait(5)
    t2 = threading.Thread(target=consume, args=("b", False))
    t2.start()
    t2.join(0.2)
    assert t2.is_alive(), "second writer must be blocked while the first holds the lock"
    release.set()
    t1.join(5)
    t2.join(5)
    assert results["a"] == "consumed"
    assert results["b"] == "saw_updated_balance"
    con = raw(db_file)
    assert con.execute("SELECT sum(delta_mg) FROM inventory_event").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM inventory_event WHERE event_type='consumption'").fetchone()[0] == 1
    con.close()


def test_race_without_reading_loser_fails_on_trigger(make_session, db_file):
    con = raw(db_file, timeout=5)
    con.execute("INSERT INTO coffee (workspace_id, public_id, name,is_blend,is_favorite,created_at,updated_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), 'c',0,0,'a','a')")
    con.execute("INSERT INTO coffee_bag (workspace_id, public_id, coffee_id,purchased_weight_mg,created_at,updated_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), 1,10000,'a','a')")
    con.execute(
        "INSERT INTO inventory_event (workspace_id, public_id, bag_id,event_type,delta_mg,occurred_at,created_at) "
        "VALUES (1, substr(lower(hex(randomblob(18))),1,36), 1,'purchase',10000,'a','a')"
    )
    con.close()
    barrier = threading.Barrier(2)
    outcomes: list[str] = []
    lock = threading.Lock()

    def worker():
        s = make_session(busy_timeout_s=5)
        try:
            barrier.wait(5)
            try:
                with write_transaction(s):
                    s.execute(
                        text(
                            "INSERT INTO inventory_event (workspace_id, public_id, bag_id,event_type,delta_mg,occurred_at,created_at) "
                            "VALUES (:ws, substr(lower(hex(randomblob(18))),1,36), 1,'consumption',-10000,'a','a')"
                        ),
                        {"ws": 1},
                    )
                res = "ok"
            except Exception as exc:  # noqa: BLE001
                res = "negative" if "inventory_negative_balance" in str(exc) else f"other:{exc}"
            with lock:
                outcomes.append(res)
        finally:
            s.close()

    ts = [threading.Thread(target=worker) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(10) for t in ts]
    assert sorted(outcomes) == ["negative", "ok"]
    con = raw(db_file)
    assert con.execute("SELECT sum(delta_mg) FROM inventory_event").fetchone()[0] == 0
    con.close()
