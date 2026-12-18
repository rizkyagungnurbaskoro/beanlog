"""Real concurrency against PostgreSQL (Phase 7B).

Requests run in parallel threads through the real application, each on its own pooled
connection. Overlap is forced, not hoped for: the first request is paused inside its
write transaction (``Gate``), and the test waits, with a deadline, until PostgreSQL
reports the second request as blocked on the workspace lock (``pg_locks``). Only then
is the first released. No fixed sleeps; every wait is bounded. Assertions are made on the
database state and ledger totals, not only on the HTTP responses.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.db.session import IDENTITY_LOCK_NS, WORKSPACE_LOCK_NS, reset_db_state
from app.identity import service as identity
from app.inventory import ledger
from app.main import app
from tests import dbraw
from tests.auth_helpers import CSRF, PASSWORD, authed_client, new_account, same_session_client, workspace_id_of
from tests.helpers import make_coffee
from tests.inv_helpers import B, mk_bag, post

pytestmark = [pytest.mark.postgresql_only, pytest.mark.serial]  # real overlapping transactions with deadlines

S = "/api/v1/brews"
DEADLINE_S = 15.0


class Gate:
    """Pause the first call of ``module.attr`` until released; later calls pass through."""

    def __init__(self, monkeypatch, module, attr: str, fail: Exception | None = None) -> None:
        self.entered, self.release = threading.Event(), threading.Event()
        self._lock, self._used = threading.Lock(), False
        real = getattr(module, attr)

        def wrapper(*args, **kwargs):
            with self._lock:
                first, self._used = not self._used, True
            if first:
                self.entered.set()
                assert self.release.wait(DEADLINE_S), "gate never released"
                if fail is not None:
                    raise fail
            return real(*args, **kwargs)

        monkeypatch.setattr(module, attr, wrapper)

    def wait_entered(self) -> None:
        assert self.entered.wait(DEADLINE_S), "first request never reached the gate"


def lock_waiters(namespace: int) -> int:
    rows = dbraw.read("SELECT count(*) FROM pg_locks l JOIN pg_database d ON d.oid = l.database"
                      " WHERE d.datname = current_database() AND l.locktype = 'advisory' AND NOT l.granted"
                      " AND l.classid = ?", (namespace,))
    return rows[0][0]


def wait_for_waiters(n: int, namespace: int = WORKSPACE_LOCK_NS) -> None:
    deadline = time.monotonic() + DEADLINE_S
    while lock_waiters(namespace) < n:
        assert time.monotonic() < deadline, f"expected {n} request(s) blocked on the lock"
        threading.Event().wait(0.005)  # bounded polling, not a synchronisation sleep


def run_parallel(*calls: Callable[[], Any]) -> list:
    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        futures = [pool.submit(c) for c in calls]
        return [f.result(timeout=DEADLINE_S * 2) for f in futures]


def first_then_rest(gate: Gate, first: Callable, rest: list[Callable], namespace: int = WORKSPACE_LOCK_NS) -> list:
    """Start ``first``; once it is paused inside its transaction, start ``rest`` and wait
    until all of them are blocked on the lock; then release ``first``."""
    with ThreadPoolExecutor(max_workers=1 + len(rest)) as pool:
        f0 = pool.submit(first)
        gate.wait_entered()
        fs = [pool.submit(c) for c in rest]
        wait_for_waiters(len(rest), namespace)
        gate.release.set()
        return [f.result(timeout=DEADLINE_S * 2) for f in [f0, *fs]]


def client() -> TestClient:
    return same_session_client(raise_server_exceptions=False)


def ledger_sum(bag: int) -> int:
    return dbraw.read("SELECT coalesce(sum(delta_mg), 0) FROM inventory_event WHERE bag_id=?", (bag,))[0][0]


def event_count(bag: int, kind: str | None = None) -> int:
    sql = "SELECT count(*) FROM inventory_event WHERE bag_id=?" + (" AND event_type=?" if kind else "")
    return dbraw.read(sql, (bag, kind) if kind else (bag,))[0][0]


def remaining(api, bag: int) -> int:
    return api.get(f"{B}/{bag}").json()["remaining_weight_mg"]


def draft(api, bag: int) -> int:
    r = post(api, S, {"bag_id": bag})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def complete(session_id: int, dose: int = 15_000, key: str | None = None):
    return lambda: post(client(), f"{S}/{session_id}/complete", {"dose_mg": dose}, key=key)


# --- brewing ------------------------------------------------------------------------------


def test_two_brews_on_one_bag_both_deduct(api, monkeypatch):
    bag = mk_bag(api, make_coffee(api)["id"], 100_000)["bag"]["id"]
    a, b = draft(api, bag), draft(api, bag)
    gate = Gate(monkeypatch, ledger, "_insert_event")
    r1, r2 = first_then_rest(gate, complete(a), [complete(b)])
    assert (r1.status_code, r2.status_code) == (200, 200), (r1.text, r2.text)
    assert ledger_sum(bag) == remaining(api, bag) == 70_000
    assert event_count(bag, "consumption") == 2


def test_insufficient_stock_is_decided_after_the_lock(api, monkeypatch):
    """Both drafts see 20 g before either commits; the second must re-read under the lock."""
    bag = mk_bag(api, make_coffee(api)["id"], 20_000)["bag"]["id"]
    a, b = draft(api, bag), draft(api, bag)
    gate = Gate(monkeypatch, ledger, "_insert_event")
    r1, r2 = first_then_rest(gate, complete(a), [complete(b)])
    assert r1.status_code == 200, r1.text
    assert r2.status_code in (409, 422) and "insufficient" in r2.text.lower(), r2.text
    assert ledger_sum(bag) == remaining(api, bag) == 5_000
    assert event_count(bag, "consumption") == 1
    assert api.get(f"{S}/{b}").json()["status"] == "draft"  # the loser is untouched


def test_duplicate_completion_deducts_once(api, monkeypatch):
    bag = mk_bag(api, make_coffee(api)["id"], 100_000)["bag"]["id"]
    a = draft(api, bag)
    gate = Gate(monkeypatch, ledger, "_insert_event")
    results = first_then_rest(gate, complete(a), [complete(a), complete(a)])
    codes = sorted(r.status_code for r in results)
    assert codes[0] == 200 and codes[1:] == [409, 409], [r.text for r in results]
    assert ledger_sum(bag) == 85_000 and event_count(bag, "consumption") == 1


def test_concurrent_correction_and_void_stay_consistent(api, monkeypatch):
    bag = mk_bag(api, make_coffee(api)["id"], 100_000)["bag"]["id"]
    a = draft(api, bag)
    assert complete(a)().status_code == 200
    gate = Gate(monkeypatch, ledger, "_insert_event")
    correct = lambda: post(client(), f"{S}/{a}/correct-dose", {"dose_mg": 10_000, "reason": "misread"})  # noqa: E731
    void = lambda: post(client(), f"{S}/{a}/void", {"reason": None})  # noqa: E731
    r1, r2 = first_then_rest(gate, correct, [void])
    assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)
    session = api.get(f"{S}/{a}").json()
    assert session["status"] == "voided" and session["deducted_mg"] == 0
    assert ledger_sum(bag) == remaining(api, bag) == 100_000
    assert dbraw.read("SELECT count(*) FROM brew_correction_grant")[0][0] == 0


def test_void_first_then_correction_is_refused(api, monkeypatch):
    bag = mk_bag(api, make_coffee(api)["id"], 100_000)["bag"]["id"]
    a = draft(api, bag)
    assert complete(a)().status_code == 200
    gate = Gate(monkeypatch, ledger, "_insert_event")
    void = lambda: post(client(), f"{S}/{a}/void", {"reason": None})  # noqa: E731
    correct = lambda: post(client(), f"{S}/{a}/correct-dose", {"dose_mg": 10_000, "reason": "misread"})  # noqa: E731
    r1, r2 = first_then_rest(gate, void, [correct])
    assert r1.status_code == 200 and r2.status_code == 409, (r1.text, r2.text)
    assert ledger_sum(bag) == remaining(api, bag) == 100_000


def test_rollback_after_partial_failure_releases_the_lock_for_the_next(api, monkeypatch):
    """The first completion fails inside its transaction while the second waits; nothing of
    the first survives and the second then completes against the true balance."""
    bag = mk_bag(api, make_coffee(api)["id"], 20_000)["bag"]["id"]
    a, b = draft(api, bag), draft(api, bag)
    gate = Gate(monkeypatch, ledger, "_insert_event", fail=RuntimeError("injected"))
    r1, r2 = first_then_rest(gate, complete(a), [complete(b)])
    assert r1.status_code == 500 and r2.status_code == 200, (r1.text, r2.text)
    assert api.get(f"{S}/{a}").json()["status"] == "draft"
    assert ledger_sum(bag) == remaining(api, bag) == 5_000 and event_count(bag, "consumption") == 1
    assert complete(a)().status_code in (409, 422)  # 5 g left: still refused, cleanly


# --- idempotency ------------------------------------------------------------------------


def consume_with(key: str, mg: int = 1_000, bag: int = 0, path: str = "consumption", body: dict | None = None):
    return lambda: post(client(), f"{B}/{bag}/{path}", body or {"weight_mg": mg}, key=key)


def test_concurrent_identical_idempotency_keys_execute_once(api, monkeypatch):
    bag = mk_bag(api, make_coffee(api)["id"], 100_000)["bag"]["id"]
    gate = Gate(monkeypatch, ledger, "_insert_event")
    results = first_then_rest(gate, consume_with("same-key-1", bag=bag), [consume_with("same-key-1", bag=bag)] * 3)
    assert all(r.status_code == 200 for r in results), [r.text for r in results]
    assert sum("Idempotency-Replayed" in r.headers for r in results) == 3
    assert len({r.text for r in results}) == 1  # replays return the stored response
    assert ledger_sum(bag) == 99_000 and event_count(bag, "consumption") == 1
    assert dbraw.read("SELECT count(*) FROM idempotency_key WHERE key='same-key-1'")[0][0] == 1


def test_same_key_for_a_different_operation_is_refused(api, monkeypatch):
    bag = mk_bag(api, make_coffee(api)["id"], 100_000)["bag"]["id"]
    gate = Gate(monkeypatch, ledger, "_insert_event")
    r1, r2 = first_then_rest(gate, consume_with("op-key-1", bag=bag), [consume_with("op-key-1", bag=bag, path="discard")])
    assert r1.status_code == 200 and r2.status_code in (409, 422), r2.text
    assert event_count(bag, "consumption") == 1 and event_count(bag, "discard") == 0
    assert ledger_sum(bag) == 99_000


def test_distinct_keys_both_execute(api, monkeypatch):
    bag = mk_bag(api, make_coffee(api)["id"], 100_000)["bag"]["id"]
    gate = Gate(monkeypatch, ledger, "_insert_event")
    results = first_then_rest(gate, consume_with("key-aaaa", bag=bag), [consume_with("key-bbbb", bag=bag)])
    assert [r.status_code for r in results] == [200, 200]
    assert ledger_sum(bag) == 98_000


def test_purchases_under_retries_create_one_bag(api, monkeypatch):
    coffee = make_coffee(api)["id"]
    gate = Gate(monkeypatch, ledger, "_insert_event")
    buy = lambda: post(client(), f"/api/v1/coffees/{coffee}/bags", {"purchased_weight_mg": 250_000}, key="buy-once-1")  # noqa: E731
    results = first_then_rest(gate, buy, [buy, buy])
    assert all(r.status_code == 201 for r in results), [r.text for r in results]
    assert len({r.json()["bag"]["id"] for r in results}) == 1
    assert dbraw.read("SELECT count(*) FROM coffee_bag WHERE coffee_id=?", (coffee,))[0][0] == 1
    assert dbraw.read("SELECT count(*) FROM inventory_event WHERE event_type='purchase'")[0][0] == 1


def test_workspaces_do_not_block_each_other_and_keys_do_not_collide(api, monkeypatch):
    """Workspace 1 is paused inside its write transaction; workspace 2 completes a request
    with the very same idempotency key meanwhile (different lock, different key space)."""
    mine = mk_bag(api, make_coffee(api)["id"], 100_000)["bag"]["id"]
    with authed_client() as other:
        theirs = mk_bag(other, make_coffee(other)["id"], 100_000)["bag"]["id"]
        other_cookies = other.cookies
    mine_cookies = api.cookies
    gate = Gate(monkeypatch, ledger, "_insert_event")

    def first():
        with TestClient(app, headers=CSRF, cookies=mine_cookies, raise_server_exceptions=False) as c1:
            return post(c1, f"{B}/{mine}/consumption", {"weight_mg": 1_000}, key="shared-key")

    with ThreadPoolExecutor(max_workers=1) as pool:
        f = pool.submit(first)
        gate.wait_entered()
        with TestClient(app, headers=CSRF, cookies=other_cookies) as c2:
            r2 = post(c2, f"{B}/{theirs}/consumption", {"weight_mg": 2_000}, key="shared-key")
        assert r2.status_code == 200 and "Idempotency-Replayed" not in r2.headers, r2.text
        assert lock_waiters(WORKSPACE_LOCK_NS) == 0
        gate.release.set()
        r1 = f.result(timeout=DEADLINE_S)
    assert r1.status_code == 200 and "Idempotency-Replayed" not in r1.headers
    assert dbraw.read("SELECT count(DISTINCT workspace_id) FROM idempotency_key WHERE key='shared-key'") == [(2,)]
    assert ledger_sum(mine) == 99_000 and ledger_sum(theirs) == 98_000


# --- busy, timeouts and connection reuse ---------------------------------------------------


def test_lock_timeout_is_a_clean_503_and_the_connection_recovers(api, monkeypatch):
    """Another transaction holds the workspace lock past ``lock_timeout``: 503 database_busy,
    nothing written; once it is gone the same pooled connection serves the retry."""
    import psycopg

    monkeypatch.setenv("BEANLOG_DB_LOCK_TIMEOUT_MS", "200")
    monkeypatch.setenv("BEANLOG_DB_POOL_SIZE", "1")
    monkeypatch.setenv("BEANLOG_DB_MAX_OVERFLOW", "0")
    get_settings.cache_clear()
    reset_db_state()
    bag = mk_bag(api, make_coffee(api)["id"], 100_000)["bag"]["id"]
    holder = psycopg.connect(dbraw._pg_dsn(get_settings().resolved_migration_database_url))
    try:
        holder.execute("SELECT pg_advisory_xact_lock(%s, %s)", (WORKSPACE_LOCK_NS, 1))
        r = post(client(), f"{B}/{bag}/consumption", {"weight_mg": 1_000}, key="busy-key-1")
        assert r.status_code == 503 and r.json()["code"] == "database_busy" and r.headers["Retry-After"]
        assert "lock" not in r.text.lower() and "pg_" not in r.text
        assert event_count(bag, "consumption") == 0
        assert dbraw.read("SELECT count(*) FROM idempotency_key WHERE key='busy-key-1'")[0][0] == 0
    finally:
        holder.rollback()
        holder.close()
    r = post(client(), f"{B}/{bag}/consumption", {"weight_mg": 1_000}, key="busy-key-1")
    assert r.status_code == 200 and "Idempotency-Replayed" not in r.headers, r.text
    assert ledger_sum(bag) == 99_000
    reset_db_state()


def test_parallel_traffic_in_two_workspaces_never_mixes(api, monkeypatch):
    """A small shared pool serving two tenants in parallel: every response holds only the
    caller's rows (the context is per transaction, the pool is shared)."""
    monkeypatch.setenv("BEANLOG_DB_POOL_SIZE", "2")
    monkeypatch.setenv("BEANLOG_DB_MAX_OVERFLOW", "0")
    get_settings.cache_clear()
    reset_db_state()
    make_coffee(api, "Mine only")
    with authed_client() as other:
        make_coffee(other, "Theirs only")
        theirs_cookies = other.cookies
    mine_cookies = api.cookies

    def listing(cookies, expected):
        def go():
            with TestClient(app, headers=CSRF, cookies=cookies) as c:
                for _ in range(15):
                    names = [x["name"] for x in c.get("/api/v1/coffees").json()["items"]]
                    assert names == [expected], names
            return True
        return go

    assert all(run_parallel(*[listing(mine_cookies, "Mine only"), listing(theirs_cookies, "Theirs only")] * 3))
    reset_db_state()


# --- identity ------------------------------------------------------------------------------


L = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"


def test_parallel_wrong_passwords_count_exactly_up_to_the_limit(migrated_db, monkeypatch):
    email = new_account()
    gate = Gate(monkeypatch, identity, "_fail")
    n = identity.LOGIN_ACCOUNT_LIMIT + 4

    def attempt(i):
        return lambda: TestClient(app, headers=CSRF).post(L, json={"email": email, "password": f"wrong guess {i}!!"}).status_code

    codes = first_then_rest(gate, attempt(0), [attempt(i) for i in range(1, n)], namespace=IDENTITY_LOCK_NS)
    assert codes.count(401) == identity.LOGIN_ACCOUNT_LIMIT and codes.count(429) == n - identity.LOGIN_ACCOUNT_LIMIT, codes
    from app.identity.tokens import digest

    failures = dbraw.read("SELECT failures FROM auth_throttle WHERE scope='login_account' AND key_hash=?",
                          (digest(email.lower()),))
    assert failures == [(identity.LOGIN_ACCOUNT_LIMIT,)]
    assert TestClient(app, headers=CSRF).post(L, json={"email": email, "password": PASSWORD}).status_code == 429


def test_concurrent_refresh_with_one_token_rotates_once_and_keeps_the_session(migrated_db, monkeypatch):
    email = new_account()
    with TestClient(app, headers=CSRF) as c:
        t1 = c.post(L, json={"email": email, "password": PASSWORD, "client": "mobile", "device_label": "a"}).json()
    gate = Gate(monkeypatch, identity.pg, "issue")
    use = lambda: TestClient(app, headers=CSRF).post(REFRESH, json={"refresh_token": t1["refresh_token"]})  # noqa: E731
    r1, r2 = first_then_rest(gate, use, [use], namespace=IDENTITY_LOCK_NS)
    assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)  # second inside the grace window
    a, b = r1.json(), r2.json()
    assert a["refresh_token"] != b["refresh_token"]
    sessions = dbraw.read("SELECT count(*), count(revoked_at) FROM auth_session")
    assert sessions == [(1, 0)]
    tokens_ = dbraw.read("SELECT count(*), count(used_at) FROM auth_refresh_token")
    assert tokens_ == [(3, 1)]  # the parent (used) and two sibling children
    c = TestClient(app, headers=CSRF)
    assert c.post(REFRESH, json={"refresh_token": a["refresh_token"]}).status_code == 200  # first use retires b
    assert c.post(REFRESH, json={"refresh_token": b["refresh_token"]}).status_code == 401  # reuse
    assert dbraw.read("SELECT count(revoked_at) FROM auth_session") == [(1,)]


def test_every_write_endpoint_maps_a_held_lock_to_503(api, monkeypatch):
    import psycopg

    from tests.inv_helpers import C, consume

    monkeypatch.setenv("BEANLOG_DB_LOCK_TIMEOUT_MS", "150")
    get_settings.cache_clear()
    reset_db_state()
    cid = make_coffee(api)["id"]
    bag = mk_bag(api, cid)["bag"]["id"]
    ev = consume(api, bag, 100).json()["events"][0]["id"]
    before = dbraw.read("SELECT (SELECT count(*) FROM inventory_event), (SELECT count(*) FROM coffee_bag),"
                        " (SELECT count(*) FROM idempotency_key)")
    holder = psycopg.connect(dbraw._pg_dsn(get_settings().resolved_migration_database_url))
    try:
        holder.execute("SELECT pg_advisory_xact_lock(%s, %s)", (WORKSPACE_LOCK_NS, 1))
        c = client()
        for method, path, body in [
            ("post", f"{C}/{cid}/bags", {"purchased_weight_mg": 5}),
            ("post", f"{B}/{bag}/consumption", {"weight_mg": 1}),
            ("post", f"{B}/{bag}/discard", {"weight_mg": 1}),
            ("post", f"{B}/{bag}/adjustment", {"delta_mg": 1, "reason": "r"}),
            ("post", f"{B}/{bag}/events/{ev}/correction", {"delta_mg": -1, "reason": "r"}),
            ("post", f"{B}/{bag}/finish", {"disposition": "consumed"}),
            ("post", f"{B}/{bag}/cancel", {}),
            ("patch", f"{B}/{bag}", {"notes": "x"}),
            ("post", f"{B}/{bag}/open", None),
            ("post", S, {"bag_id": bag}),
        ]:
            if method == "post":
                r = post(c, path, body, key="held-lock-key")
            else:
                r = c.patch(path, json=body)
            assert r.status_code == 503 and r.json() == {"detail": "The database is busy; retry shortly.",
                                                         "code": "database_busy"}, (path, r.text)
        assert c.get(f"{B}/{bag}").status_code == 200  # reads never wait for the writer lock
        # library edits take no workspace lock (row locks and constraints suffice)
        assert c.patch(f"/api/v1/coffees/{cid}", json={"name": "renamed"}).status_code == 200
    finally:
        holder.rollback()
        holder.close()
    assert dbraw.read("SELECT (SELECT count(*) FROM inventory_event), (SELECT count(*) FROM coffee_bag),"
                      " (SELECT count(*) FROM idempotency_key)") == before
    assert post(client(), f"{B}/{bag}/consumption", {"weight_mg": 1}, key="held-lock-key").status_code == 200
    reset_db_state()
