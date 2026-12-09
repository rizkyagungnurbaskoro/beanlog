"""Sync under real overlapping PostgreSQL transactions (Phase 7C, scenarios 7 and 10).

Scenario 10 (no skipped change): a change log is only safe if a reader can never move its
cursor past a revision that commits later. The tests hold one writer's transaction open
after it allocated a revision, start a second writer (it must queue on the workspace
counter row, observed in ``pg_locks``/``pg_stat_activity``, not assumed), read the feed in
the middle, and check that nothing the reader skipped can appear below its cursor. A
randomised soak then runs many committing writers against a polling reader.

Scenario 7: desktop consumption and an offline mobile brew race for the same bag. The
workspace lock orders them; the loser gets an explicit outcome, stock never goes negative
and the mobile brew is never lost.
"""

from __future__ import annotations

import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.inventory import ledger
from tests import dbraw
from tests.auth_helpers import same_session_client
from tests.inv_helpers import post
from tests.sync_helpers import brew_payload, drain, latest, op, register_coffee, submit
from tests.test_pg_concurrency import DEADLINE_S, Gate, first_then_rest, ledger_sum

pytestmark = [pytest.mark.postgresql_only, pytest.mark.serial]


def lock_waiting_backends() -> int:
    """Backends of this database waiting for a row or transaction lock (pg_locks is visible to
    every role; pg_stat_activity hides other roles' wait events from a non-superuser)."""
    return dbraw.read("SELECT count(*) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid"
                      " WHERE NOT l.granted AND l.locktype IN ('transactionid', 'tuple')"
                      " AND a.datname = current_database()")[0][0]


def wait_until(predicate, what: str) -> None:
    deadline = time.monotonic() + DEADLINE_S
    while not predicate():
        assert time.monotonic() < deadline, what
        threading.Event().wait(0.005)


def coffee_ids(n: int) -> list[int]:
    return [r[0] for r in dbraw.read("SELECT id FROM coffee ORDER BY id LIMIT ?", (n,))]


def test_s10_reader_never_skips_a_revision_committed_late(api):
    for i in range(3):
        post(api, "/api/v1/coffees", {"name": f"C{i}"}).raise_for_status()
    _, cursor, _ = drain(api)
    first, second, _ = coffee_ids(3)
    t1, t2 = dbraw.raw(role="owner"), dbraw.raw(role="owner")
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        t1.execute("UPDATE coffee SET personal_notes='t1' WHERE id=?", (first,))  # rev n allocated, uncommitted
        f2 = pool.submit(t2.execute, "UPDATE coffee SET personal_notes='t2' WHERE id=?", (second,))
        wait_until(lambda: lock_waiting_backends() >= 1, "second writer never queued on the counter row")
        middle, mid_cursor, _ = drain(api, cursor)
        t1.commit()
        f2.result(timeout=DEADLINE_S)
        late, after_t1, _ = drain(api, mid_cursor)
        t2.commit()
        last, _, _ = drain(api, after_t1)
    finally:
        t1.close()  # rolls back whatever is still open, so the queued writer can never hang the test
        t2.close()
        pool.shutdown(wait=True)
    assert middle == [], middle  # neither change is visible, so the cursor may not move past them
    assert [c["data"]["personal_notes"] for c in late] == ["t1"]
    assert [c["data"]["personal_notes"] for c in last] == ["t2"]
    assert late[0]["rev"] < last[0]["rev"]


def test_s10_rolled_back_revision_leaves_no_gap_hole(api):
    post(api, "/api/v1/coffees", {"name": "R"}).raise_for_status()
    _, cursor, _ = drain(api)
    coffee = coffee_ids(1)[0]
    t1 = dbraw.raw(role="owner")
    t1.execute("UPDATE coffee SET personal_notes='never' WHERE id=?", (coffee,))
    t1.rollback()
    t1.close()
    assert post(api, "/api/v1/coffees", {"name": "After rollback"}).status_code == 201
    changes, _, _ = drain(api, cursor)
    assert [c["data"]["name"] for c in changes] == ["After rollback"]
    revs = [r[0] for r in dbraw.read("SELECT rev FROM sync_change ORDER BY rev")]
    assert revs == list(range(revs[0], revs[0] + len(revs)))  # the rolled-back revision was reused, not lost


def test_s10_soak_parallel_writers_and_polling_reader(api):
    for i in range(6):
        post(api, "/api/v1/coffees", {"name": f"Soak {i}"}).raise_for_status()
    ids = coffee_ids(6)
    _, cursor, _ = drain(api)
    rng = random.Random(7)
    plan = [(rng.choice(ids), n) for n in range(60)]
    stop = threading.Event()
    seen: dict[str, int] = {}
    errors: list[str] = []

    def writer(chunk):
        con = dbraw.raw(role="owner")
        try:
            for coffee, n in chunk:
                con.execute("UPDATE coffee SET personal_notes=? WHERE id=?", (f"w{n}", coffee))
                if n % 3 == 0:
                    threading.Event().wait(0.002)  # keep the transaction open a little: overlap
                con.commit()
        finally:
            con.close()

    def reader():
        nonlocal cursor
        reader_client = same_session_client()
        last_rev = 0
        while not stop.is_set():
            changes, cursor, _ = drain(reader_client, cursor, limit=7)
            for c in changes:
                if c["rev"] <= last_rev:
                    errors.append(f"rev went backwards: {c['rev']} <= {last_rev}")
                last_rev = c["rev"]
                seen[c["id"]] = c["rev"]

    with ThreadPoolExecutor(max_workers=5) as pool:
        r = pool.submit(reader)
        ws = [pool.submit(writer, plan[i::4]) for i in range(4)]
        for f in ws:
            f.result(timeout=DEADLINE_S * 4)
        stop.set()
        r.result(timeout=DEADLINE_S * 2)
    final, _, _ = drain(api, cursor)
    for c in final:
        seen[c["id"]] = c["rev"]
    assert errors == []
    truth = {pid: rev for pid, rev in dbraw.read(
        "SELECT entity_public_id::text, rev FROM sync_change WHERE entity_type='coffee'")}
    assert {k: v for k, v in seen.items() if k in truth} == truth  # the reader converged on every latest revision
    notes = {r[0] for r in dbraw.read("SELECT personal_notes FROM coffee")}
    assert notes <= {f"w{n}" for n in range(60)} | {None}


def _bag_int() -> int:
    return dbraw.read("SELECT id FROM coffee_bag ORDER BY id DESC LIMIT 1")[0][0]


def test_s07_desktop_first_then_mobile_brew_conflicts_explicitly(api, monkeypatch):
    coffee, bag = register_coffee(api, weight=30_000)
    bag_int = _bag_int()
    gate = Gate(monkeypatch, ledger, "_insert_event")
    desktop = lambda: post(same_session_client(), f"/api/v1/bags/{bag_int}/consumption", {"weight_mg": 20_000})  # noqa: E731
    mobile = lambda: submit(same_session_client(), op("complete_brew", brew_payload(coffee, bag, dose=18_000)))  # noqa: E731
    d, m = first_then_rest(gate, desktop, [mobile])
    assert d.status_code in (200, 201), d.text
    result = m["results"][0]
    assert result["outcome"] == "recorded_with_conflict" and result["conflict"]["available_mg"] == 10_000
    assert ledger_sum(bag_int) == 10_000
    assert dbraw.read("SELECT count(*) FROM brew_observation WHERE stock_status='pending'")[0][0] == 1


def test_s07_mobile_first_then_desktop_is_refused(api, monkeypatch):
    coffee, bag = register_coffee(api, weight=30_000)
    bag_int = _bag_int()
    gate = Gate(monkeypatch, ledger, "_insert_event")
    mobile = lambda: submit(same_session_client(), op("complete_brew", brew_payload(coffee, bag, dose=18_000)))  # noqa: E731
    desktop = lambda: post(same_session_client(), f"/api/v1/bags/{bag_int}/consumption", {"weight_mg": 20_000})  # noqa: E731
    m, d = first_then_rest(gate, mobile, [desktop])
    assert m["results"][0]["outcome"] == "applied"
    assert d.status_code in (409, 422) and "insufficient" in d.text.lower()
    assert ledger_sum(bag_int) == 12_000
    changes, _, _ = drain(api)
    assert latest(changes)[("bag", bag)]["data"]["remaining_mg"] == 12_000


def test_concurrent_identical_operations_execute_once(api, monkeypatch):
    coffee, bag = register_coffee(api, weight=100_000)
    same = op("complete_brew", brew_payload(coffee, bag, dose=18_000))
    gate = Gate(monkeypatch, ledger, "_insert_event")
    call = lambda: submit(same_session_client(), same)["results"][0]  # noqa: E731
    first, second = first_then_rest(gate, call, [call])
    assert first["outcome"] == "applied" and second["outcome"] == "applied" and second["replayed"] is True
    assert ledger_sum(_bag_int()) == 82_000
    assert dbraw.read("SELECT count(*) FROM brew_session")[0][0] == 1
