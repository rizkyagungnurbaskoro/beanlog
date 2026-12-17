"""Exactly-once deduction under concurrent sync and conflicting inventory operations (Phase 8A, beta gate).

A 250 g bag and a 20 g brew: however many devices retry, race or reorder, the ledger ends at 230 g with
ONE brew and ONE consumption event. Real overlapping PostgreSQL transactions, forced with ``Gate`` (see
tests/test_pg_concurrency.py); every wait is bounded; assertions are on database state.
"""

from __future__ import annotations

import pytest

from app.inventory import ledger
from tests import dbraw
from tests.auth_helpers import authed_client, same_session_client
from tests.inv_helpers import post
from tests.sync_helpers import S, brew_payload, op, register_coffee, submit, uid
from tests.test_pg_concurrency import Gate, ledger_sum, first_then_rest, run_parallel

pytestmark = [pytest.mark.postgresql_only, pytest.mark.serial]

G250, G20 = 250_000, 20_000


def _bag_int() -> int:
    return dbraw.read("SELECT id FROM coffee_bag ORDER BY id DESC LIMIT 1")[0][0]


def _assert_exactly_once(bag_int: int, remaining: int = G250 - G20) -> None:
    assert ledger_sum(bag_int) == remaining
    assert dbraw.read("SELECT count(*) FROM brew_session")[0][0] == 1
    assert dbraw.read("SELECT count(*) FROM inventory_event WHERE bag_id=? AND event_type='consumption'", (bag_int,))[0][0] == 1
    assert dbraw.read("SELECT count(*) FROM brew_session WHERE consumption_event_id IS NOT NULL")[0][0] == 1


def test_one_operation_retried_by_many_devices_at_once_deducts_once(api, monkeypatch):
    coffee, bag = register_coffee(api, weight=G250)
    same = op("complete_brew", brew_payload(coffee, bag, dose=G20))
    gate = Gate(monkeypatch, ledger, "_insert_event")
    call = lambda: submit(same_session_client(), same)["results"][0]  # noqa: E731
    results = first_then_rest(gate, call, [call, call, call, call])
    assert [r["outcome"] for r in results] == ["applied"] * 5
    assert sum(1 for r in results if not r["replayed"]) == 1
    _assert_exactly_once(_bag_int())


def test_the_same_brew_uploaded_under_different_operation_ids_deducts_once(api, monkeypatch):
    """Two devices (or a client that lost its op id) send the same brew with different operation ids."""
    coffee, bag = register_coffee(api, weight=G250)
    payload = brew_payload(coffee, bag, dose=G20)
    gate = Gate(monkeypatch, ledger, "_insert_event")
    call = lambda: submit(same_session_client(), op("complete_brew", payload), expect=200)["results"][0]  # noqa: E731
    results = first_then_rest(gate, call, [call, call])
    assert sum(1 for r in results if r["outcome"] == "applied" and not r["replayed"]) == 1
    assert all(r["outcome"] in ("applied", "rejected", "retry", "conflict") for r in results), results
    _assert_exactly_once(_bag_int())


def test_a_conflicting_desktop_consumption_never_makes_the_ledger_negative_or_double(api, monkeypatch):
    coffee, bag = register_coffee(api, weight=G250)
    bag_int = _bag_int()
    gate = Gate(monkeypatch, ledger, "_insert_event")
    mobile = lambda: submit(same_session_client(), op("complete_brew", brew_payload(coffee, bag, dose=G20)))["results"][0]  # noqa: E731
    desktop = lambda: post(same_session_client(), f"/api/v1/bags/{bag_int}/consumption", {"weight_mg": 240_000})  # noqa: E731
    m, d = first_then_rest(gate, mobile, [desktop])
    assert m["outcome"] == "applied"
    assert d.status_code in (409, 422) and "insufficient" in d.text.lower()   # 240 g would not fit after the brew
    assert ledger_sum(bag_int) == G250 - G20 >= 0
    assert dbraw.read("SELECT count(*) FROM brew_session")[0][0] == 1


def test_many_parallel_sync_batches_of_the_same_brew_stay_exactly_once(api):
    coffee, bag = register_coffee(api, weight=G250)
    same = op("complete_brew", brew_payload(coffee, bag, dose=G20))
    calls = [lambda: submit(same_session_client(), same)["results"][0] for _ in range(8)]
    results = run_parallel(*calls)
    assert all(r["outcome"] == "applied" for r in results)
    _assert_exactly_once(_bag_int())


def test_two_accounts_syncing_the_same_ids_in_parallel_do_not_interfere(migrated_db):
    """Same operation ids, same coffee-level shapes, different accounts, at the same moment."""
    with authed_client() as a, authed_client() as b:
        ca, ba = register_coffee(a, weight=G250)
        cb, bb = register_coffee(b, weight=G250)
        shared_op = uid()
        pa = op("complete_brew", brew_payload(ca, ba, dose=G20), op_id=shared_op)
        pb = op("complete_brew", brew_payload(cb, bb, dose=18_000), op_id=shared_op)
        ra, rb = run_parallel(lambda: submit(a, pa)["results"][0], lambda: submit(b, pb)["results"][0])
        assert ra["outcome"] == rb["outcome"] == "applied" and not ra["replayed"] and not rb["replayed"]
        totals = sorted(r[0] for r in dbraw.read("SELECT coalesce(sum(delta_mg),0) FROM inventory_event GROUP BY bag_id"))
        assert totals == [G250 - G20, G250 - 18_000]
        assert S  # imported for the shared sync path
