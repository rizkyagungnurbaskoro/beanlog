"""Lock contention (503), unrelated DB errors and the trigger backstop via the API."""

import logging
import sqlite3

import pytest
from fastapi.testclient import TestClient

from tests.auth_helpers import authed_client, same_session_client
from sqlalchemy.exc import OperationalError

from app.db import session as session_mod
from app.main import app
from tests.helpers import make_coffee
from tests.inv_helpers import (
    B, C, G250, assert_clean, consume, counts, db_sum, events, get_bag, mk_bag, post, remaining,
)

KEY = "busy-key-0001"


@pytest.fixture
def busy_api(migrated_db, monkeypatch):
    """Client whose engine waits only 50 ms for the write lock."""
    real = session_mod.create_db_engine

    def short(url, poolclass=None, busy_timeout_s=0.05):
        return real(url, poolclass, busy_timeout_s)

    monkeypatch.setattr(session_mod, "create_db_engine", short)
    session_mod.reset_db_state()
    with authed_client(claim=True, raise_server_exceptions=False) as c:
        yield c
    session_mod.reset_db_state()


def assert_busy(r):
    assert r.status_code == 503, r.text
    assert r.json() == {"detail": "The database is busy; retry shortly.", "code": "database_busy"}
    assert r.headers["Retry-After"] == "1"
    assert_clean(r)


@pytest.mark.sqlite_only("holds SQLite's write lock with BEGIN IMMEDIATE; PostgreSQL: tests/test_pg_concurrency.py (advisory lock + lock_timeout)")
def test_ledger_post_returns_503_then_succeeds_with_same_key(busy_api, migrated_db):
    bag = mk_bag(busy_api)["bag"]["id"]
    before = counts(migrated_db)
    con = sqlite3.connect(migrated_db.url.database, timeout=0.1, isolation_level=None)
    con.execute("BEGIN IMMEDIATE")
    try:
        r = post(busy_api, f"{B}/{bag}/consumption", {"weight_mg": 1_000}, key=KEY)
        assert_busy(r)
        assert counts(migrated_db) == before  # no event, no key row
    finally:
        con.execute("ROLLBACK")
        con.close()
    ok = post(busy_api, f"{B}/{bag}/consumption", {"weight_mg": 1_000}, key=KEY)
    assert ok.status_code == 200 and "Idempotency-Replayed" not in ok.headers
    assert remaining(busy_api, bag) == G250 - 1_000


@pytest.mark.sqlite_only("holds SQLite's write lock with BEGIN IMMEDIATE; PostgreSQL: tests/test_pg_concurrency.py (advisory lock + lock_timeout)")
def test_every_ledger_write_maps_to_503(busy_api, migrated_db):
    cid = make_coffee(busy_api)["id"]
    bag = mk_bag(busy_api, cid)["bag"]["id"]
    ev = consume(busy_api, bag, 100).json()["events"][0]["id"]
    con = sqlite3.connect(migrated_db.url.database, timeout=0.1, isolation_level=None)
    con.execute("BEGIN IMMEDIATE")
    try:
        before = counts(migrated_db)
        for path, body in [
            (f"{C}/{cid}/bags", {"purchased_weight_mg": 5}),
            (f"{B}/{bag}/consumption", {"weight_mg": 1}),
            (f"{B}/{bag}/discard", {"weight_mg": 1}),
            (f"{B}/{bag}/adjustment", {"delta_mg": 1, "reason": "r"}),
            (f"{B}/{bag}/events/{ev}/correction", {"delta_mg": -1, "reason": "r"}),
            (f"{B}/{bag}/finish", {"disposition": "consumed"}),
            (f"{B}/{bag}/cancel", {}),
        ]:
            assert_busy(post(busy_api, path, body))
        assert counts(migrated_db) == before
    finally:
        con.execute("ROLLBACK")
        con.close()


@pytest.mark.sqlite_only("holds SQLite's write lock with BEGIN IMMEDIATE; PostgreSQL: tests/test_pg_concurrency.py (advisory lock + lock_timeout)")
def test_patch_and_open_busy_503(busy_api, migrated_db):
    bag = mk_bag(busy_api)["bag"]["id"]
    con = sqlite3.connect(migrated_db.url.database, timeout=0.1, isolation_level=None)
    con.execute("BEGIN IMMEDIATE")
    try:
        assert_busy(busy_api.patch(f"{B}/{bag}", json={"notes": "x"}))
        assert_busy(busy_api.post(f"{B}/{bag}/open"))
        # reads are not blocked by a pending writer
        assert busy_api.get(f"{B}/{bag}").status_code == 200
    finally:
        con.execute("ROLLBACK")
        con.close()
    assert busy_api.patch(f"{B}/{bag}", json={"notes": "x"}).status_code == 200
    assert busy_api.post(f"{B}/{bag}/open").status_code == 200


@pytest.mark.sqlite_only("holds SQLite's write lock with BEGIN IMMEDIATE; PostgreSQL: tests/test_pg_concurrency.py (advisory lock + lock_timeout)")
def test_busy_db_does_not_poison_the_app(busy_api, migrated_db):
    bag = mk_bag(busy_api)["bag"]["id"]
    for _ in range(3):
        con = sqlite3.connect(migrated_db.url.database, timeout=0.1, isolation_level=None)
        con.execute("BEGIN IMMEDIATE")
        try:
            assert_busy(consume(busy_api, bag, 1))
        finally:
            con.execute("ROLLBACK")
            con.close()
        assert consume(busy_api, bag, 1).status_code == 200
    assert remaining(busy_api, bag) == G250 - 3


def test_unrelated_operational_error_is_sanitized_500(api_no_raise, monkeypatch, migrated_db, caplog):
    from app.inventory import ledger

    bag = mk_bag(api_no_raise)["bag"]["id"]

    def boom(*a, **k):
        raise OperationalError("SELECT secret FROM /private/db", {}, Exception("disk I/O error"))

    monkeypatch.setattr(ledger, "record_consumption", boom)
    r = post(api_no_raise, f"{B}/{bag}/consumption", {"weight_mg": 5}, key=KEY)
    assert r.status_code == 500 and "Retry-After" not in r.headers
    assert "database_busy" not in r.text
    assert_clean(r, "secret", "disk")
    monkeypatch.undo()
    assert post(api_no_raise, f"{B}/{bag}/consumption", {"weight_mg": 5}, key=KEY).status_code == 200


# --- trigger backstop ------------------------------------------------------------------------------------


def test_trigger_backstop_is_sanitized_logged_and_rolled_back(api_no_raise, monkeypatch, migrated_db, caplog):
    from app.inventory import ledger

    bag = mk_bag(api_no_raise, weight=1_000)["bag"]["id"]
    before = counts(migrated_db)
    monkeypatch.setattr(ledger, "check_balance", lambda *a, **k: None)  # service check bypassed
    with caplog.at_level(logging.ERROR):
        r = post(api_no_raise, f"{B}/{bag}/consumption", {"weight_mg": 2_000}, key=KEY)
    assert r.status_code == 500
    assert_clean(r, KEY)
    assert "Idempotency-Replayed" not in r.headers
    assert any("Inventory invariant violated" in m for m in caplog.messages)
    assert any("IntegrityError" in m for m in caplog.messages)  # class only: no driver text in logs
    assert counts(migrated_db) == before and db_sum(migrated_db, bag) == 1_000
    monkeypatch.undo()
    # the application and its engine remain usable
    assert post(api_no_raise, f"{B}/{bag}/consumption", {"weight_mg": 1_000}, key=KEY).status_code == 200
    assert api_no_raise.get("/health").status_code == 200


def test_trigger_backstop_for_stock_limit_and_closed_bag(api_no_raise, monkeypatch, migrated_db, caplog):
    from app.inventory import ledger

    big = mk_bag(api_no_raise, weight=50_000_000)["bag"]["id"]
    monkeypatch.setattr(ledger, "check_balance", lambda *a, **k: None)
    with caplog.at_level(logging.ERROR):
        r = post(api_no_raise, f"{B}/{big}/adjustment", {"delta_mg": 1, "reason": "x"})
    assert r.status_code == 500
    assert_clean(r)
    assert db_sum(migrated_db, big) == 50_000_000
    monkeypatch.undo()
    monkeypatch.setattr(ledger, "assert_accepts_events", lambda *a, **k: None)
    cancelled = mk_bag(api_no_raise)["bag"]["id"]
    api_no_raise.post(f"{B}/{cancelled}/open")
    post(api_no_raise, f"{B}/{cancelled}/finish", {"disposition": "consumed"})
    n = counts(migrated_db)["inventory_event"]
    r = post(api_no_raise, f"{B}/{cancelled}/adjustment", {"delta_mg": 5, "reason": "x"})
    assert r.status_code == 500
    assert_clean(r)
    assert counts(migrated_db)["inventory_event"] == n
    assert any("Inventory invariant violated" in m for m in caplog.messages)


def test_transaction_guard_is_cleaned_after_errors(migrated_db, monkeypatch):
    from app.inventory import ledger, service
    from app.inventory.schemas import ConsumptionCreate
    from sqlalchemy.exc import IntegrityError

    factory = session_mod.get_session_factory()
    bag_resp = None
    with authed_client(claim=True) as c:
        bag_resp = mk_bag(c, weight=1_000)["bag"]["id"]
    db = factory()
    from tests.auth_helpers import bind_authenticated

    bind_authenticated(db, 1)
    try:
        monkeypatch.setattr(ledger, "check_balance", lambda *a, **k: None)
        with pytest.raises(IntegrityError):
            service.consume(db, KEY, bag_resp, ConsumptionCreate(weight_mg=5_000))
        assert "write_tx" not in db.info and not db.in_transaction()
        monkeypatch.undo()
        # same session is reusable for a fresh ledger write and the guard is again enforced after
        service.consume(db, "second-key-0001", bag_resp, ConsumptionCreate(weight_mg=1_000))
        assert "write_tx" not in db.info
        with pytest.raises(Exception, match="write_transaction|Ledger writes"):
            ledger.record_consumption(db, bag_resp, 1)
    finally:
        db.close()
    assert db_sum(migrated_db, bag_resp) == 0
