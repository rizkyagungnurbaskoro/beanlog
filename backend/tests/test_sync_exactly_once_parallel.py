"""Parallel sync of the same brew on either backend: 250 g bag, 20 g brew -> 230 g, one brew, one
consumption event (Phase 8A). The forced-overlap variants for PostgreSQL are in test_pg_beta_concurrency.py."""

from concurrent.futures import ThreadPoolExecutor

from tests import dbraw
from tests.auth_helpers import same_session_client
from tests.sync_helpers import brew_payload, op, register_coffee, submit

G250, G20 = 250_000, 20_000


def _parallel(n, fn):
    with ThreadPoolExecutor(max_workers=n) as pool:
        return [f.result(timeout=60) for f in [pool.submit(fn) for _ in range(n)]]


def _bag() -> int:
    return dbraw.read("SELECT id FROM coffee_bag ORDER BY id DESC LIMIT 1")[0][0]


def test_parallel_identical_operations_deduct_once(api):
    coffee, bag = register_coffee(api, weight=G250)
    same = op("complete_brew", brew_payload(coffee, bag, dose=G20))
    results = _parallel(6, lambda: submit(same_session_client(raise_server_exceptions=False), same)["results"][0])
    assert all(r["outcome"] == "applied" for r in results) and sum(1 for r in results if not r["replayed"]) == 1
    bag_int = _bag()
    assert dbraw.read("SELECT sum(delta_mg) FROM inventory_event WHERE bag_id=?", (bag_int,))[0][0] == G250 - G20
    assert dbraw.read("SELECT count(*) FROM brew_session")[0][0] == 1
    assert dbraw.read("SELECT count(*) FROM inventory_event WHERE bag_id=? AND event_type='consumption'", (bag_int,))[0][0] == 1


def test_parallel_same_brew_under_different_operation_ids_deducts_once(api):
    coffee, bag = register_coffee(api, weight=G250)
    payload = brew_payload(coffee, bag, dose=G20)
    results = _parallel(4, lambda: submit(same_session_client(raise_server_exceptions=False),
                                          op("complete_brew", payload))["results"][0])
    assert sum(1 for r in results if r["outcome"] == "applied" and not r["replayed"]) == 1
    bag_int = _bag()
    assert dbraw.read("SELECT sum(delta_mg) FROM inventory_event WHERE bag_id=?", (bag_int,))[0][0] == G250 - G20
    assert dbraw.read("SELECT count(*) FROM brew_session")[0][0] == 1
