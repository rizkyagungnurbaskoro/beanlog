"""Consumption, discard, adjustment, correction and the events listing."""

import random
from datetime import datetime, timedelta, timezone

import pytest

from tests.inv_helpers import (
    B, G250, KG50, adjust, cancel, consume, correct, counts, db_sum, discard, events, field_codes,
    finish, get_bag, mk_bag, post, remaining,
)

NOW = datetime(2025, 6, 15, 12, 0, 0, tzinfo=timezone.utc)


def ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


@pytest.fixture
def bag(api, clock):
    return mk_bag(api)["bag"]["id"]


# --- happy paths -----------------------------------------------------------------


def test_consumption_happy_path(api, clock, bag, migrated_db):
    r = consume(api, bag, 18_000, reason="morning V60")
    assert r.status_code == 200 and "Idempotency-Replayed" not in r.headers
    body = r.json()
    assert body["bag"]["remaining_weight_mg"] == G250 - 18_000
    (ev,) = body["events"]
    assert (ev["event_type"], ev["delta_mg"], ev["reason"]) == ("consumption", -18_000, "morning V60")
    assert ev["effective_delta_mg"] == -18_000
    assert ts(ev["occurred_at"]) == NOW
    assert db_sum(migrated_db, bag) == G250 - 18_000


def test_discard_and_adjustment(api, clock, bag):
    d = discard(api, bag, 5_000, reason="stale").json()
    assert d["events"][0]["event_type"] == "discard" and d["events"][0]["delta_mg"] == -5_000
    a = adjust(api, bag, -1_000, reason="scale drift").json()
    assert a["events"][0]["delta_mg"] == -1_000 and a["events"][0]["reason"] == "scale drift"
    up = adjust(api, bag, 2_000, reason="found extra").json()
    assert up["bag"]["remaining_weight_mg"] == G250 - 5_000 - 1_000 + 2_000
    assert [e["event_type"] for e in events(api, bag)] == ["purchase", "discard", "adjustment", "adjustment"]


def test_reason_optional_for_removals_and_trimmed(api, bag):
    ev = consume(api, bag, 100).json()["events"][0]
    assert ev["reason"] is None
    ev = discard(api, bag, 100, reason="  \t ").json()["events"][0]
    assert ev["reason"] is None
    ev = consume(api, bag, 100, reason="  hello ").json()["events"][0]
    assert ev["reason"] == "hello"
    assert consume(api, bag, 100, reason="x" * 1001).status_code == 422
    assert consume(api, bag, 100, reason="x" * 1000).status_code == 200


def test_occurred_at_explicit_backdated_and_offset(api, clock, bag):
    ev = consume(api, bag, 100, occurred_at="2024-01-01T08:00:00+07:00").json()["events"][0]
    assert ts(ev["occurred_at"]) == datetime(2024, 1, 1, 1, 0, tzinfo=timezone.utc)
    ev = consume(api, bag, 100, occurred_at="2025-06-16T12:00:00Z").json()["events"][0]  # exactly +1 day
    assert ts(ev["occurred_at"]) == NOW + timedelta(days=1)


@pytest.mark.parametrize("value", ["2025-06-14T10:00:00", "2025-06-14", "yesterday", 1750000000, ""])
def test_occurred_at_must_be_aware_iso_string(api, bag, value):
    r = consume(api, bag, 100, occurred_at=value)
    assert r.status_code == 422 and r.json()["code"] == "validation_error"
    assert remaining(api, bag) == G250


def test_occurred_at_too_far_future_rejected(api, clock, bag, migrated_db):
    for fn in (lambda **k: consume(api, bag, 100, **k), lambda **k: discard(api, bag, 100, **k),
               lambda **k: adjust(api, bag, 100, **k)):
        r = fn(occurred_at="2025-06-16T12:00:01Z")
        assert r.status_code == 422 and field_codes(r) == [("occurred_at", "date_in_future")]
    assert len(events(api, bag)) == 1
    assert counts(migrated_db)["idempotency_key"] == 1  # only the bag creation


# --- stock bounds ------------------------------------------------------------------


def test_insufficient_stock_boundary(api, bag, migrated_db):
    assert consume(api, bag, G250 - 1).status_code == 200
    before = counts(migrated_db)
    for fn in (consume, discard):
        r = fn(api, bag, 2)
        assert r.status_code == 409 and r.json()["code"] == "insufficient_stock"
    assert adjust(api, bag, -2).json()["code"] == "insufficient_stock"
    assert counts(migrated_db) == before and remaining(api, bag) == 1
    assert consume(api, bag, 1).status_code == 200
    assert remaining(api, bag) == 0 and db_sum(migrated_db, bag) == 0
    assert consume(api, bag, 1).json()["code"] == "insufficient_stock"


def test_stock_limit_boundary(api, migrated_db):
    b = mk_bag(api, weight=KG50 - 10)["bag"]["id"]
    assert adjust(api, b, 10).status_code == 200 and remaining(api, b) == KG50
    before = counts(migrated_db)
    r = adjust(api, b, 1)
    assert r.status_code == 409 and r.json()["code"] == "stock_limit_exceeded"
    assert counts(migrated_db) == before
    consume(api, b, 5)
    assert adjust(api, b, 5).status_code == 200
    assert adjust(api, b, 6).json()["code"] == "stock_limit_exceeded"


@pytest.mark.parametrize("mg", [0, -1, KG50 + 1, 1.5, "10", None, True])
def test_removal_quantity_validation(api, bag, mg):
    for fn in (consume, discard):
        r = post(api, f"{B}/{bag}/{'consumption' if fn is consume else 'discard'}", {"weight_mg": mg})
        assert r.status_code == 422
        assert [f for f, _ in field_codes(r)] == ["weight_mg"]
    assert remaining(api, bag) == G250


@pytest.mark.parametrize("delta", [0, KG50 + 1, -KG50 - 1, 1.5, "5", None])
def test_adjustment_quantity_validation(api, bag, delta):
    r = post(api, f"{B}/{bag}/adjustment", {"delta_mg": delta, "reason": "x"})
    assert r.status_code == 422 and [f for f, _ in field_codes(r)] == ["delta_mg"]


def test_oversized_but_valid_quantity_is_stock_error_not_validation(api, bag):
    assert consume(api, bag, KG50).json()["code"] == "insufficient_stock"
    assert adjust(api, bag, KG50).json()["code"] == "stock_limit_exceeded"


@pytest.mark.parametrize("reason", [None, "", "   ", "\t\n", "​​", "​ ‍"])
def test_adjustment_requires_reason(api, bag, reason, migrated_db):
    before = counts(migrated_db)
    r = adjust(api, bag, 10, reason=reason)
    assert r.status_code == 422 and field_codes(r) == [("reason", "reason_required")]
    assert counts(migrated_db) == before


def test_unknown_fields_and_missing_bag(api, bag):
    assert post(api, f"{B}/{bag}/consumption", {"weight_mg": 5, "delta_mg": 5}).status_code == 422
    assert consume(api, 999, 5).status_code == 404
    assert adjust(api, 999, 5).status_code == 404
    assert post(api, f"{B}/{bag}/consumption", {}).status_code == 422


# --- corrections ---------------------------------------------------------------------


def _consumed(api, bag, mg=10_000):
    return consume(api, bag, mg).json()["events"][0]["id"]


def test_correction_under_recorded_to_larger_and_smaller(api, clock, bag, migrated_db):
    ev = _consumed(api, bag, 10_000)
    r = correct(api, bag, ev, -5_000, reason="really 15 g")
    assert r.status_code == 200
    new = r.json()["events"][0]
    assert (new["event_type"], new["delta_mg"], new["corrects_event_id"]) == ("correction", -5_000, ev)
    assert new["effective_delta_mg"] is None
    assert remaining(api, bag) == G250 - 15_000
    by_id = {e["id"]: e for e in events(api, bag)}
    assert by_id[ev]["delta_mg"] == -10_000 and by_id[ev]["effective_delta_mg"] == -15_000
    # smaller than original effective: give back 12 g -> effective -3 g
    assert correct(api, bag, ev, 12_000).status_code == 200
    assert {e["id"]: e for e in events(api, bag)}[ev]["effective_delta_mg"] == -3_000
    assert remaining(api, bag) == G250 - 3_000 == db_sum(migrated_db, bag)


def test_correction_over_recorded_and_full_reversal(api, bag):
    ev = _consumed(api, bag, 10_000)
    assert correct(api, bag, ev, 4_000).status_code == 200
    assert remaining(api, bag) == G250 - 6_000
    assert correct(api, bag, ev, 6_000).status_code == 200
    e = {x["id"]: x for x in events(api, bag)}[ev]
    assert e["effective_delta_mg"] == 0 and remaining(api, bag) == G250
    # a reversed event can still be corrected back towards its original direction
    assert correct(api, bag, ev, -1_000).status_code == 200
    assert remaining(api, bag) == G250 - 1_000


def test_correction_of_positive_adjustment(api, bag):
    ev = adjust(api, bag, 5_000).json()["events"][0]["id"]
    assert correct(api, bag, ev, -2_000).status_code == 200
    assert {x["id"]: x for x in events(api, bag)}[ev]["effective_delta_mg"] == 3_000
    assert correct(api, bag, ev, -3_001).json()["code"] == "invalid_correction"
    assert correct(api, bag, ev, -3_000).status_code == 200


def test_sign_flip_rejected(api, bag, migrated_db):
    ev = _consumed(api, bag, 10_000)
    before = counts(migrated_db)
    r = correct(api, bag, ev, 10_001)
    assert r.status_code == 409 and r.json()["code"] == "invalid_correction"
    assert counts(migrated_db) == before
    correct(api, bag, ev, 4_000)
    assert correct(api, bag, ev, 6_001).json()["code"] == "invalid_correction"  # accumulated
    # negative adjustment flipping positive
    adj = adjust(api, bag, -500).json()["events"][0]["id"]
    assert correct(api, bag, adj, 501).json()["code"] == "invalid_correction"


def test_effective_beyond_limit_rejected(api, migrated_db):
    b = mk_bag(api, weight=40_000_000)["bag"]["id"]
    adj = adjust(api, b, 10_000_000).json()["events"][0]["id"]
    consume(api, b, 30_000_000)
    # effective would be 60M > 50M even though the bag balance is fine
    r = correct(api, b, adj, 50_000_000)
    assert r.status_code == 409 and r.json()["code"] == "invalid_correction"
    con = consume(api, b, 1_000).json()["events"][0]["id"]
    assert correct(api, b, con, -KG50).json()["code"] == "invalid_correction"


def test_correction_resulting_balance_bounds(api, migrated_db):
    b = mk_bag(api, weight=G250)["bag"]["id"]
    ev = _consumed(api, b, 100_000)  # balance 150k
    before = counts(migrated_db)
    r = correct(api, b, ev, -200_000)  # effective -300k, balance -50k
    assert r.status_code == 409 and r.json()["code"] == "insufficient_stock"
    assert correct(api, b, ev, -150_000).status_code == 200 and remaining(api, b) == 0
    assert counts(migrated_db)["inventory_event"] == before["inventory_event"] + 1
    big = mk_bag(api, weight=40_000_000)["bag"]["id"]
    adj = adjust(api, big, 10_000_000).json()["events"][0]["id"]  # balance exactly 50M
    r = correct(api, big, adj, 30_000_000)  # effective 40M ok, balance 80M
    assert r.status_code == 409 and r.json()["code"] == "stock_limit_exceeded"
    assert remaining(api, big) == KG50


def test_invalid_correction_targets(api, bag):
    purchase = events(api, bag)[0]["id"]
    for target in (purchase,):
        r = correct(api, bag, target, 10)
        assert r.status_code == 409 and r.json()["code"] == "invalid_correction"
    ev = _consumed(api, bag)
    corr = correct(api, bag, ev, -100).json()["events"][0]["id"]
    r = correct(api, bag, corr, 100)
    assert r.status_code == 409 and r.json()["code"] == "invalid_correction"
    assert correct(api, bag, 99999, 100).status_code == 404


def test_cancellation_event_cannot_be_corrected(api, bag):
    cancel_ev = cancel(api, bag).json()["events"][0]["id"]
    r = correct(api, bag, cancel_ev, 5)
    assert r.status_code == 409  # bag_cancelled wins over the target-type check
    assert r.json()["code"] in ("bag_cancelled", "invalid_correction")


def test_other_bags_event_is_404(api, bag, migrated_db):
    other = mk_bag(api)["bag"]["id"]
    ev = _consumed(api, other)
    before = counts(migrated_db)
    r = correct(api, bag, ev, -100)
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert counts(migrated_db) == before


def test_correction_reason_required(api, bag):
    ev = _consumed(api, bag)
    for reason in (None, "  ", "​"):
        r = correct(api, bag, ev, -1, reason=reason)
        assert r.status_code == 422 and field_codes(r) == [("reason", "reason_required")]
    assert post(api, f"{B}/{bag}/events/{ev}/correction", {"delta_mg": 0, "reason": "x"}).status_code == 422
    assert remaining(api, bag) == G250 - 10_000


def test_correction_blocked_on_finished_and_cancelled(api, migrated_db):
    b = mk_bag(api)["bag"]["id"]
    ev = _consumed(api, b)
    finish(api, b, disposition="consumed")
    r = correct(api, b, ev, -1)
    assert r.status_code == 409 and r.json()["code"] == "bag_finished"
    c = mk_bag(api)["bag"]["id"]
    cancel(api, c)
    p = events(api, c)[0]["id"]
    assert correct(api, c, p, 1).json()["code"] == "bag_cancelled"


# --- events listing -----------------------------------------------------------------


def test_effective_delta_only_for_correctable_types(api, bag):
    ev = _consumed(api, bag, 1_000)
    correct(api, bag, ev, -500)
    adjust(api, bag, 5)
    discard(api, bag, 7)
    eff = {e["event_type"] + str(e["delta_mg"]): e["effective_delta_mg"] for e in events(api, bag)}
    assert eff[f"purchase{G250}"] is None
    assert eff["consumption-1000"] == -1_500 and eff["correction-500"] is None
    assert eff["adjustment5"] == 5 and eff["discard-7"] == -7
    cancelled = mk_bag(api)["bag"]["id"]
    cancel(api, cancelled)
    assert all(e["effective_delta_mg"] is None for e in events(api, cancelled))


def test_event_type_filter_and_totals(api, bag):
    for _ in range(3):
        consume(api, bag, 10)
    discard(api, bag, 10)
    r = api.get(f"{B}/{bag}/events", params={"event_type": "consumption", "limit": 2})
    assert r.json()["total"] == 3 and len(r.json()["items"]) == 2
    assert {e["event_type"] for e in r.json()["items"]} == {"consumption"}
    assert api.get(f"{B}/{bag}/events", params={"event_type": "discard"}).json()["total"] == 1
    assert api.get(f"{B}/{bag}/events", params={"event_type": "correction"}).json()["total"] == 0
    assert api.get(f"{B}/{bag}/events", params={"event_type": "nope"}).status_code == 422
    assert api.get(f"{B}/999/events").status_code == 404


def test_event_sorting_with_ties_and_pagination(api, clock, bag):
    same = "2025-06-10T09:00:00Z"
    e1 = consume(api, bag, 1, occurred_at=same).json()["events"][0]["id"]
    e2 = consume(api, bag, 2, occurred_at="2025-06-01T09:00:00Z").json()["events"][0]["id"]
    e3 = consume(api, bag, 3, occurred_at=same).json()["events"][0]["id"]
    p = events(api, bag)[0]["id"]  # purchase at 2025-06-15T12:00
    ids = lambda **q: [e["id"] for e in events(api, bag, **q)]  # noqa: E731
    assert ids(sort="id") == [p, e1, e2, e3]
    assert ids(sort="-id") == [e3, e2, e1, p]
    assert ids(sort="occurred_at") == [e2, e1, e3, p]
    assert ids(sort="-occurred_at") == [p, e3, e1, e2]
    r = api.get(f"{B}/{bag}/events", params={"sort": "id", "limit": 2, "offset": 3}).json()
    assert [e["id"] for e in r["items"]] == [e3] and r["total"] == 4
    assert api.get(f"{B}/{bag}/events", params={"offset": 50}).json()["items"] == []
    assert api.get(f"{B}/{bag}/events", params={"sort": "delta"}).status_code == 422
    default = [e["id"] for e in api.get(f"{B}/{bag}/events").json()["items"]]
    assert default == [p, e3, e1, e2]  # default -occurred_at


# --- property-style ---------------------------------------------------------------------


def test_balance_always_equals_sum_of_events_over_mixed_sequence(api, clock, migrated_db):
    rng = random.Random(20250615)
    b = mk_bag(api, weight=2_000_000)["bag"]["id"]
    correctable: list[int] = []
    ok = rejected = 0
    for step in range(120):
        before = remaining(api, b)
        op = rng.choice(["consume", "discard", "adjust", "correct", "correct"])
        if op == "consume":
            r = consume(api, b, rng.randint(1, 400_000))
        elif op == "discard":
            r = discard(api, b, rng.randint(1, 400_000))
        elif op == "adjust":
            r = adjust(api, b, rng.choice([-1, 1]) * rng.randint(1, 600_000))
        elif correctable:
            r = correct(api, b, rng.choice(correctable), rng.randint(-300_000, 300_000) or 7)
        else:
            continue
        assert r.status_code in (200, 409, 422), r.text
        if r.status_code == 200:
            ok += 1
            ev = r.json()["events"][0]
            if ev["event_type"] != "correction":
                correctable.append(ev["id"])
        else:
            rejected += 1
            assert remaining(api, b) == before  # failed ops change nothing
        now = remaining(api, b)
        assert 0 <= now <= KG50
        assert now == db_sum(migrated_db, b), step
        clock.tick(seconds=1)
    assert ok > 20 and rejected > 5
    assert sum(e["delta_mg"] for e in events(api, b)) == remaining(api, b)
