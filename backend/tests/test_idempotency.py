"""Idempotency-Key semantics for ledger writes."""

import json
import sqlite3
import threading

import pytest
from fastapi.testclient import TestClient

from tests.auth_helpers import same_session_client

from app.main import app
from tests.helpers import make_coffee
from tests.inv_helpers import (
    B, C, G250, consume, counts, db_rows, db_sum, events, field_codes, get_bag, mk_bag, post,
    remaining,
)

KEY = "retry-key-0001"


@pytest.fixture
def bag(api, clock):
    return mk_bag(api)["bag"]["id"]


# --- key header ---------------------------------------------------------------------


def _write_requests(bag_id, event_id=1):
    return [
        (f"{C}/{make_id()}/bags", {"purchased_weight_mg": 5}),
        (f"{B}/{bag_id}/consumption", {"weight_mg": 5}),
        (f"{B}/{bag_id}/discard", {"weight_mg": 5}),
        (f"{B}/{bag_id}/adjustment", {"delta_mg": 5, "reason": "r"}),
        (f"{B}/{bag_id}/events/{event_id}/correction", {"delta_mg": 5, "reason": "r"}),
        (f"{B}/{bag_id}/finish", {}),
        (f"{B}/{bag_id}/reopen", {}),
        (f"{B}/{bag_id}/cancel", {}),
    ]


def make_id():
    return 1  # the first coffee created in the test


def test_key_required_on_every_write_endpoint(api, migrated_db):
    make_coffee(api)
    b = mk_bag(api, 1)["bag"]["id"]
    before = counts(migrated_db)
    for path, body in _write_requests(b):
        r = api.post(path, json=body)
        assert r.status_code == 422, path
        assert r.json()["code"] == "idempotency_key_required", path
        assert r.json()["errors"][0]["field"] == "Idempotency-Key"
    assert counts(migrated_db) == before


def test_no_key_needed_for_patch_open_and_reads(api, bag):
    assert api.patch(f"{B}/{bag}", json={"notes": "n"}).status_code == 200
    assert api.post(f"{B}/{bag}/open").status_code == 200
    assert api.get(f"{B}/{bag}").status_code == 200 and api.get(f"{B}/{bag}/events").status_code == 200


@pytest.mark.parametrize("bad", ["short", "a" * 7, "a" * 65, "has space inside", "dots.not.allowed",
                                 "semi;colon-key", "a" * 300])
def test_invalid_key_normalized_and_not_echoed(api, bag, bad, migrated_db):
    before = counts(migrated_db)
    r = api.post(f"{B}/{bag}/consumption", json={"weight_mg": 5}, headers={"Idempotency-Key": bad})
    assert r.status_code == 422
    assert bad not in r.text
    assert r.json()["detail"] == "Validation failed"
    if len(bad) <= 200:
        assert r.json()["code"] == "idempotency_key_invalid"
    assert counts(migrated_db) == before


@pytest.mark.parametrize("good", ["a" * 8, "a" * 64, "Ab_-9" * 4, "550e8400-e29b-41d4-a716-446655440000"])
def test_valid_key_formats(api, bag, good):
    r = post(api, f"{B}/{bag}/consumption", {"weight_mg": 1}, key=good)
    assert r.status_code == 200


# --- replay ------------------------------------------------------------------------------


def test_retry_replays_byte_identical_and_executes_once(api, bag, migrated_db):
    first = post(api, f"{B}/{bag}/consumption", {"weight_mg": 1_000}, key=KEY)
    again = post(api, f"{B}/{bag}/consumption", {"weight_mg": 1_000}, key=KEY)
    third = post(api, f"{B}/{bag}/consumption", {"weight_mg": 1_000}, key=KEY)
    assert first.status_code == again.status_code == third.status_code == 200
    assert "Idempotency-Replayed" not in first.headers
    assert again.headers["Idempotency-Replayed"] == "true" and third.headers["Idempotency-Replayed"] == "true"
    assert first.content == again.content == third.content
    assert first.headers["content-type"].startswith("application/json")
    assert len(events(api, bag)) == 2 and remaining(api, bag) == G250 - 1_000
    assert db_sum(migrated_db, bag) == G250 - 1_000


def test_every_operation_replays(api, clock, migrated_db):
    b = mk_bag(api)["bag"]["id"]
    ev = consume(api, b, 100).json()["events"][0]["id"]
    ops = [
        (f"{B}/{b}/discard", {"weight_mg": 10}),
        (f"{B}/{b}/adjustment", {"delta_mg": 10, "reason": "r"}),
        (f"{B}/{b}/events/{ev}/correction", {"delta_mg": -10, "reason": "r"}),
        (f"{B}/{b}/finish", {"disposition": "consumed"}),
        (f"{B}/{b}/reopen", {"restore_weight_mg": 50, "reason": "r"}),
        (f"{B}/{b}/finish", {"disposition": "discarded"}),
    ]
    for i, (path, body) in enumerate(ops):
        key = f"op-key-{i:08d}"
        first = post(api, path, body, key=key)
        assert first.status_code == 200, (path, first.text)
        n = counts(migrated_db)
        replay = post(api, path, body, key=key)
        assert replay.content == first.content and replay.headers["Idempotency-Replayed"] == "true"
        assert counts(migrated_db) == n
    c = mk_bag(api)["bag"]["id"]
    first = post(api, f"{B}/{c}/cancel", {"reason": "dup"}, key="cancel-key-0001")
    again = post(api, f"{B}/{c}/cancel", {"reason": "dup"}, key="cancel-key-0001")
    assert again.content == first.content and again.status_code == 200


def test_bag_creation_replay_returns_same_bag(api, clock, migrated_db):
    cid = make_coffee(api)["id"]
    body = {"purchased_weight_mg": G250, "price": "10", "currency": "USD"}
    first = post(api, f"{C}/{cid}/bags", body, key=KEY)
    clock.tick(hours=5)
    again = post(api, f"{C}/{cid}/bags", body, key=KEY)
    assert first.status_code == again.status_code == 201
    assert again.content == first.content and again.headers["Idempotency-Replayed"] == "true"
    assert again.json()["bag"]["id"] == first.json()["bag"]["id"]
    assert api.get(B, params={"status": "all"}).json()["total"] == 1
    assert counts(migrated_db) == {"coffee_bag": 1, "inventory_event": 1, "idempotency_key": 1}


def test_replay_is_stale_by_design(api, bag):
    first = post(api, f"{B}/{bag}/consumption", {"weight_mg": 1_000}, key=KEY)
    consume(api, bag, 5_000)
    replay = post(api, f"{B}/{bag}/consumption", {"weight_mg": 1_000}, key=KEY)
    assert replay.content == first.content
    assert replay.json()["bag"]["remaining_weight_mg"] == G250 - 1_000
    assert remaining(api, bag) == G250 - 6_000


def test_replay_of_success_survives_state_that_would_now_fail(api, bag):
    first = post(api, f"{B}/{bag}/finish", {"disposition": "consumed"}, key=KEY)
    assert first.status_code == 200
    again = post(api, f"{B}/{bag}/finish", {"disposition": "consumed"}, key=KEY)  # would be bag_finished
    assert again.status_code == 200 and again.content == first.content


# --- mismatch -------------------------------------------------------------------------------


def test_same_key_different_payload_mismatch(api, bag, migrated_db):
    post(api, f"{B}/{bag}/consumption", {"weight_mg": 1_000}, key=KEY)
    before = counts(migrated_db)
    r = post(api, f"{B}/{bag}/consumption", {"weight_mg": 2_000}, key=KEY)
    assert r.status_code == 422 and r.json()["code"] == "idempotency_key_mismatch"
    assert field_codes(r) == [("Idempotency-Key", "idempotency_key_mismatch")]
    assert KEY not in r.text
    r = post(api, f"{B}/{bag}/consumption", {"weight_mg": 1_000, "reason": "different"}, key=KEY)
    assert r.json()["code"] == "idempotency_key_mismatch"
    assert counts(migrated_db) == before


def test_same_key_different_operation_or_target(api, bag, migrated_db):
    post(api, f"{B}/{bag}/consumption", {"weight_mg": 1_000}, key=KEY)
    other = mk_bag(api)["bag"]["id"]
    before = counts(migrated_db)
    for path in (f"{B}/{bag}/discard", f"{B}/{other}/consumption"):
        r = post(api, path, {"weight_mg": 1_000}, key=KEY)
        assert r.status_code == 422 and r.json()["code"] == "idempotency_key_mismatch", path
    r = post(api, f"{B}/{bag}/adjustment", {"delta_mg": -1_000, "reason": "r"}, key=KEY)
    assert r.json()["code"] == "idempotency_key_mismatch"
    assert counts(migrated_db) == before


def test_correction_key_bound_to_target_event(api, bag):
    e1 = consume(api, bag, 100).json()["events"][0]["id"]
    e2 = consume(api, bag, 100).json()["events"][0]["id"]
    body = {"delta_mg": 10, "reason": "r"}
    assert post(api, f"{B}/{bag}/events/{e1}/correction", body, key=KEY).status_code == 200
    r = post(api, f"{B}/{bag}/events/{e2}/correction", body, key=KEY)
    assert r.json()["code"] == "idempotency_key_mismatch"


def test_equivalent_payloads_hash_the_same(api, bag, migrated_db):
    raw = lambda s: api.post(  # noqa: E731
        f"{B}/{bag}/consumption", content=s,
        headers={"Idempotency-Key": KEY, "Content-Type": "application/json"},
    )
    a = raw('{"weight_mg": 500, "reason": "x"}')
    b = raw('{"reason": "  x ", "weight_mg": 500, "occurred_at": null}')
    c = raw('{"weight_mg": 500, "reason": "x", "occurred_at": null}')
    assert a.status_code == 200 and b.headers["Idempotency-Replayed"] == "true"
    assert c.content == a.content
    assert len(events(api, bag)) == 2
    # equivalent absent vs null reason
    k2 = "equiv-key-0002"
    r1 = post(api, f"{B}/{bag}/consumption", {"weight_mg": 7}, key=k2)
    r2 = post(api, f"{B}/{bag}/consumption", {"weight_mg": 7, "reason": None}, key=k2)
    assert r2.headers["Idempotency-Replayed"] == "true" and r1.content == r2.content


# --- failures store no key ------------------------------------------------------------------------


def test_failed_operations_store_no_key_and_retry_succeeds(api, bag, migrated_db):
    before = counts(migrated_db)
    r = post(api, f"{B}/{bag}/consumption", {"weight_mg": G250 + 1}, key=KEY)
    assert r.status_code == 409 and "Idempotency-Replayed" not in r.headers
    r = post(api, f"{B}/{bag}/adjustment", {"delta_mg": 5}, key=KEY)  # 422 reason_required
    assert r.status_code == 422
    r = post(api, f"{B}/{bag}/consumption", {"weight_mg": 0}, key=KEY)  # schema 422
    assert r.status_code == 422
    r = post(api, f"{B}/999/consumption", {"weight_mg": 5}, key=KEY)  # 404
    assert r.status_code == 404
    assert counts(migrated_db) == before
    ok = post(api, f"{B}/{bag}/consumption", {"weight_mg": 10}, key=KEY)  # fixed payload, same key
    assert ok.status_code == 200 and "Idempotency-Replayed" not in ok.headers
    assert counts(migrated_db)["idempotency_key"] == before["idempotency_key"] + 1


def test_failed_then_same_failure_is_not_replayed(api, bag):
    for _ in range(2):
        r = post(api, f"{B}/{bag}/consumption", {"weight_mg": G250 + 1}, key=KEY)
        assert r.status_code == 409 and "Idempotency-Replayed" not in r.headers


def test_mid_transaction_failure_rolls_back_bag_event_and_key(api_no_raise, monkeypatch, migrated_db):
    from app.inventory import ledger

    cid = make_coffee(api_no_raise)["id"]

    def boom(db, bag):
        raise RuntimeError("secret internal failure")

    monkeypatch.setattr(ledger, "add_purchase", boom)
    r = post(api_no_raise, f"{C}/{cid}/bags", {"purchased_weight_mg": G250}, key=KEY)
    assert r.status_code == 500 and "secret" not in r.text
    assert counts(migrated_db) == {"coffee_bag": 0, "inventory_event": 0, "idempotency_key": 0}
    monkeypatch.undo()
    ok = post(api_no_raise, f"{C}/{cid}/bags", {"purchased_weight_mg": G250}, key=KEY)
    assert ok.status_code == 201
    assert counts(migrated_db) == {"coffee_bag": 1, "inventory_event": 1, "idempotency_key": 1}


def test_failure_after_event_flush_rolls_back_event(api_no_raise, monkeypatch, migrated_db):
    from app.inventory import service

    b = mk_bag(api_no_raise)["bag"]["id"]
    before = counts(migrated_db)

    def boom(*a, **k):
        raise RuntimeError("late failure")

    monkeypatch.setattr(service, "_operation_result", boom)
    r = post(api_no_raise, f"{B}/{b}/consumption", {"weight_mg": 100}, key=KEY)
    assert r.status_code == 500
    assert counts(migrated_db) == before and db_sum(migrated_db, b) == G250
    monkeypatch.undo()
    assert post(api_no_raise, f"{B}/{b}/consumption", {"weight_mg": 100}, key=KEY).status_code == 200


def test_serialization_failure_before_commit_rolls_back(api_no_raise, monkeypatch, migrated_db):
    from app.inventory import idempotency

    b = mk_bag(api_no_raise)["bag"]["id"]
    before = counts(migrated_db)

    def boom(_obj):
        raise TypeError("cannot serialize")

    monkeypatch.setattr(idempotency, "jsonable_encoder", boom)
    r = post(api_no_raise, f"{B}/{b}/discard", {"weight_mg": 100}, key=KEY)
    assert r.status_code == 500 and "serialize" not in r.text
    assert counts(migrated_db) == before and db_sum(migrated_db, b) == G250
    monkeypatch.undo()
    assert post(api_no_raise, f"{B}/{b}/discard", {"weight_mg": 100}, key=KEY).status_code == 200


# --- retention ----------------------------------------------------------------------------------------


def test_key_rows_are_never_pruned(api, bag, migrated_db):
    con = sqlite3.connect(migrated_db.url.database)
    con.execute(
        "INSERT INTO idempotency_key (workspace_id, key, operation, request_hash, status_code, response_json, created_at)"
        " VALUES (1, 'ancient-key-1', 'bag.consumption', ?, 200, '{}', '2000-01-01 00:00:00')",
        ("0" * 64,),
    )
    con.commit()
    con.close()
    for i in range(3):
        consume(api, bag, 1)
        mk_bag(api)
    rows = db_rows(migrated_db, "SELECT key FROM idempotency_key WHERE key='ancient-key-1'")
    assert rows == [("ancient-key-1",)]
    assert counts(migrated_db)["idempotency_key"] == 1 + 1 + 3 + 3  # fixture bag, new, consumes, bags


def test_open_and_patch_are_naturally_idempotent(api, clock, bag):
    first = api.post(f"{B}/{bag}/open").json()["bag"]
    assert api.post(f"{B}/{bag}/open").json()["bag"] == first
    p1 = api.patch(f"{B}/{bag}", json={"notes": "same"}).json()["bag"]
    p2 = api.patch(f"{B}/{bag}", json={"notes": "same"}).json()["bag"]
    assert p1 == p2


# --- concurrency ------------------------------------------------------------------------------------------


def _run_threads(n, fn):
    barrier = threading.Barrier(n)
    results = [None] * n
    errors = []

    def worker(i):
        try:
            with same_session_client() as c:
                barrier.wait(timeout=10)
                results[i] = fn(c, i)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors, errors
    return results


def test_concurrent_duplicates_execute_once(api, bag, migrated_db):
    def fn(c, _i):
        return post(c, f"{B}/{bag}/consumption", {"weight_mg": 1_000}, key=KEY)

    results = _run_threads(5, fn)
    assert [r.status_code for r in results] == [200] * 5
    replays = [r.headers.get("Idempotency-Replayed") for r in results]
    assert replays.count("true") == 4 and replays.count(None) == 1
    assert len({r.content for r in results}) == 1
    assert len(events(api, bag)) == 2 and db_sum(migrated_db, bag) == G250 - 1_000


def test_concurrent_duplicate_bag_creation_creates_one_bag(api, migrated_db):
    cid = make_coffee(api)["id"]

    def fn(c, _i):
        return post(c, f"{C}/{cid}/bags", {"purchased_weight_mg": G250}, key=KEY)

    results = _run_threads(5, fn)
    assert [r.status_code for r in results] == [201] * 5
    assert len({r.json()["bag"]["id"] for r in results}) == 1
    assert counts(migrated_db) == {"coffee_bag": 1, "inventory_event": 1, "idempotency_key": 1}


def test_concurrent_distinct_keys_last_grams(api, migrated_db):
    b = mk_bag(api, weight=1_000)["bag"]["id"]

    def fn(c, i):
        return post(c, f"{B}/{b}/consumption", {"weight_mg": 1_000}, key=f"racer-key-{i:04d}")

    results = _run_threads(5, fn)
    statuses = sorted(r.status_code for r in results)
    assert statuses == [200, 409, 409, 409, 409]
    assert {r.json()["code"] for r in results if r.status_code == 409} == {"insufficient_stock"}
    assert remaining(api, b) == 0 == db_sum(migrated_db, b)
    assert len(events(api, b)) == 2
    assert counts(migrated_db)["idempotency_key"] == 2  # creation + the single winner
