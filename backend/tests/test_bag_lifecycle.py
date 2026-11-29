"""Finish, reopen and cancel behavior."""

from datetime import datetime

import pytest

from tests.helpers import make_coffee
from tests.inv_helpers import (
    B, C, G250, KG50, adjust, cancel, consume, correct, counts, db_sum, discard, events,
    field_codes, finish, get_bag, mk_bag, post, remaining, reopen,
)


def kinds(api, bag):
    return [(e["event_type"], e["delta_mg"]) for e in events(api, bag)]


# --- finish --------------------------------------------------------------------------


def test_finish_empty_bag_writes_no_event(api, clock):
    b = mk_bag(api)["bag"]["id"]
    consume(api, b, G250)
    n = len(events(api, b))
    clock.tick(hours=1)
    r = finish(api, b)
    assert r.status_code == 200
    body = r.json()
    assert body["events"] == [] and body["bag"]["status"] == "finished"
    assert body["bag"]["finished_at"] == "2025-06-15T13:00:00Z"
    assert len(events(api, b)) == n


def test_finish_with_stock_requires_disposition(api, migrated_db):
    b = mk_bag(api)["bag"]["id"]
    before = counts(migrated_db)
    r = finish(api, b)
    assert r.status_code == 409 and r.json()["code"] == "finish_requires_disposition"
    assert counts(migrated_db)["inventory_event"] == before["inventory_event"]
    bag = get_bag(api, b)
    assert bag["status"] == "active" and bag["finished_at"] is None and bag["remaining_weight_mg"] == G250


@pytest.mark.parametrize("disp,etype", [("consumed", "consumption"), ("discarded", "discard"),
                                        ("adjusted", "adjustment")])
def test_finish_dispositions_write_exactly_one_event(api, disp, etype, migrated_db):
    b = mk_bag(api)["bag"]["id"]
    consume(api, b, 50_000)
    n = len(events(api, b))
    r = finish(api, b, disposition=disp, reason="end of bag")
    assert r.status_code == 200
    (ev,) = r.json()["events"]
    assert (ev["event_type"], ev["delta_mg"]) == (etype, -(G250 - 50_000))
    assert r.json()["bag"]["remaining_weight_mg"] == 0 and r.json()["bag"]["status"] == "finished"
    assert len(events(api, b)) == n + 1 and db_sum(migrated_db, b) == 0


def test_finish_adjusted_requires_reason(api):
    b = mk_bag(api)["bag"]["id"]
    for reason in (None, " ", "​"):
        body = {"disposition": "adjusted"}
        if reason is not None:
            body["reason"] = reason
        r = post(api, f"{B}/{b}/finish", body)
        assert r.status_code == 422 and field_codes(r) == [("reason", "reason_required")]
    bag = get_bag(api, b)
    assert bag["status"] == "active" and bag["remaining_weight_mg"] == G250
    assert len(events(api, b)) == 1


def test_finish_consumed_without_reason_ok(api):
    b = mk_bag(api)["bag"]["id"]
    assert finish(api, b, disposition="consumed").json()["events"][0]["reason"] is None


def test_disposition_on_empty_bag_422(api):
    b = mk_bag(api)["bag"]["id"]
    consume(api, b, G250)
    r = finish(api, b, disposition="consumed")
    assert r.status_code == 422 and field_codes(r) == [("disposition", "disposition_not_applicable")]
    assert get_bag(api, b)["status"] == "active"


def test_invalid_disposition_value_422(api):
    b = mk_bag(api)["bag"]["id"]
    assert finish(api, b, disposition="eaten").status_code == 422
    assert finish(api, b, extra=1).status_code == 422


def test_finish_twice_and_cancelled(api):
    b = mk_bag(api)["bag"]["id"]
    finish(api, b, disposition="consumed")
    r = finish(api, b)
    assert r.status_code == 409 and r.json()["code"] == "bag_finished"
    c = mk_bag(api)["bag"]["id"]
    cancel(api, c)
    assert finish(api, c).json()["code"] == "bag_cancelled"
    assert finish(api, 999).status_code == 404


def test_finished_bag_rejects_every_event_type_but_accepts_patch(api, migrated_db):
    b = mk_bag(api)["bag"]["id"]
    ev = consume(api, b, 100).json()["events"][0]["id"]
    finish(api, b, disposition="consumed")
    before = counts(migrated_db)["inventory_event"]
    responses = [
        consume(api, b, 1), discard(api, b, 1), adjust(api, b, 1), correct(api, b, ev, 1),
        finish(api, b, disposition="consumed"),
    ]
    for r in responses:
        assert r.status_code == 409 and r.json()["code"] == "bag_finished", r.text
    assert counts(migrated_db)["inventory_event"] == before
    r = api.patch(f"{B}/{b}", json={"notes": "still editable"})
    assert r.status_code == 200 and r.json()["bag"]["notes"] == "still editable"
    assert api.post(f"{B}/{b}/open").status_code == 200


# --- reopen -----------------------------------------------------------------------------


def test_reopen_without_restore(api, clock):
    b = mk_bag(api)["bag"]["id"]
    finish(api, b, disposition="discarded")
    n = len(events(api, b))
    r = reopen(api, b)
    assert r.status_code == 200 and r.json()["events"] == []
    bag = r.json()["bag"]
    assert bag["status"] == "active" and bag["remaining_weight_mg"] == 0 and bag["finished_at"] is None
    assert len(events(api, b)) == n


def test_reopen_with_restore_writes_positive_adjustment(api):
    b = mk_bag(api)["bag"]["id"]
    finish(api, b, disposition="consumed")
    r = reopen(api, b, restore_weight_mg=60_000, reason="finished by mistake")
    assert r.status_code == 200
    (ev,) = r.json()["events"]
    assert (ev["event_type"], ev["delta_mg"], ev["reason"]) == ("adjustment", 60_000, "finished by mistake")
    assert r.json()["bag"]["remaining_weight_mg"] == 60_000 and r.json()["bag"]["status"] == "active"


def test_reopen_restore_requires_reason_and_rolls_back(api, migrated_db):
    b = mk_bag(api)["bag"]["id"]
    finish(api, b, disposition="consumed")
    before = counts(migrated_db)
    for reason in (None, "  ", "​"):
        body = {"restore_weight_mg": 10}
        if reason is not None:
            body["reason"] = reason
        r = post(api, f"{B}/{b}/reopen", body)
        assert r.status_code == 422 and field_codes(r) == [("reason", "reason_required")]
    assert get_bag(api, b)["status"] == "finished"  # not reopened by the failed attempt
    assert counts(migrated_db)["inventory_event"] == before["inventory_event"]


def test_reopen_restore_bounds(api):
    b = mk_bag(api, weight=KG50)["bag"]["id"]
    finish(api, b, disposition="consumed")
    assert reopen(api, b, restore_weight_mg=KG50 + 1, reason="x").status_code == 422
    assert reopen(api, b, restore_weight_mg=0, reason="x").status_code == 422
    assert get_bag(api, b)["status"] == "finished"
    assert reopen(api, b, restore_weight_mg=KG50, reason="x").json()["bag"]["remaining_weight_mg"] == KG50
    # (a finished bag always has zero stock, so stock_limit_exceeded cannot trigger on restore)


def test_reopen_active_and_cancelled(api):
    b = mk_bag(api)["bag"]["id"]
    r = reopen(api, b)
    assert r.status_code == 409 and r.json()["code"] == "bag_not_finished"
    cancel(api, b)
    r = reopen(api, b)
    assert r.status_code == 409 and r.json()["code"] == "bag_cancelled"
    assert reopen(api, 999).status_code == 404


def test_reopen_does_not_retain_previous_finished_at(api, clock):
    b = mk_bag(api)["bag"]["id"]
    finish(api, b, disposition="consumed")
    clock.tick(days=2)
    assert reopen(api, b).json()["bag"]["finished_at"] is None
    assert get_bag(api, b)["finished_at"] is None
    adjust(api, b, 1_000, reason="found some")
    clock.tick(days=1)
    r = finish(api, b, disposition="consumed")
    assert r.json()["bag"]["finished_at"] == "2025-06-18T12:00:00Z"


def test_events_work_again_after_reopen(api):
    b = mk_bag(api)["bag"]["id"]
    finish(api, b, disposition="consumed")
    assert consume(api, b, 1).json()["code"] == "bag_finished"
    reopen(api, b, restore_weight_mg=5_000, reason="oops")
    assert consume(api, b, 2_000).status_code == 200
    assert discard(api, b, 3_000).status_code == 200
    assert remaining(api, b) == 0


def test_correcting_removed_stock_requires_reopen_first(api, migrated_db):
    b = mk_bag(api)["bag"]["id"]
    ev = consume(api, b, 10_000).json()["events"][0]["id"]
    finish(api, b, disposition="consumed")
    assert correct(api, b, ev, 5_000).json()["code"] == "bag_finished"
    reopen(api, b)
    # giving back 5 g of the original consumption now succeeds; taking more would go negative
    assert correct(api, b, ev, -1).json()["code"] == "insufficient_stock"
    assert correct(api, b, ev, 5_000).status_code == 200
    assert remaining(api, b) == 5_000 == db_sum(migrated_db, b)


# --- cancel ---------------------------------------------------------------------------------


def test_cancel_unopened_untouched_bag(api, clock):
    coffee = make_coffee(api)["id"]
    keep = mk_bag(api, coffee)["bag"]["id"]
    b = mk_bag(api, coffee)["bag"]["id"]
    assert api.get(f"{C}/{coffee}").json()["active_bag_count"] == 2
    clock.tick(minutes=5)
    r = cancel(api, b, reason="entered twice")
    assert r.status_code == 200
    (ev,) = r.json()["events"]
    assert (ev["event_type"], ev["delta_mg"], ev["reason"]) == ("cancellation", -G250, "entered twice")
    bag = r.json()["bag"]
    assert bag["status"] == "cancelled" and bag["remaining_weight_mg"] == 0
    assert bag["cancelled_at"] == "2025-06-15T12:05:00Z" and bag["finished_at"] is None
    assert [x["id"] for x in api.get(B).json()["items"]] == [keep]
    assert api.get(B, params={"status": "cancelled"}).json()["total"] == 1
    c = api.get(f"{C}/{coffee}").json()
    assert c["active_bag_count"] == 1 and c["remaining_weight_mg"] == G250
    assert [t for t, _ in kinds(api, b)] == ["purchase", "cancellation"]


def test_cancel_without_body_or_reason(api):
    b = mk_bag(api)["bag"]["id"]
    assert cancel(api, b).json()["events"][0]["reason"] is None


@pytest.mark.parametrize("prep", ["opened", "opened_at_creation", "consumed", "finished",
                                  "adjusted", "discarded"])
def test_cancel_ineligible(api, prep, migrated_db):
    fields = {"opened_on": "2025-06-14"} if prep == "opened_at_creation" else {}
    b = mk_bag(api, **fields)["bag"]["id"]
    if prep == "opened":
        api.post(f"{B}/{b}/open")
    elif prep == "consumed":
        consume(api, b, 1)
    elif prep == "discarded":
        discard(api, b, 1)
    elif prep == "adjusted":
        adjust(api, b, 1)
    elif prep == "finished":
        finish(api, b, disposition="consumed")
    before = counts(migrated_db)
    r = cancel(api, b)
    assert r.status_code == 409 and r.json()["code"] == "cancellation_not_allowed"
    assert counts(migrated_db)["inventory_event"] == before["inventory_event"]
    assert get_bag(api, b)["cancelled_at"] is None


def test_cancel_twice_and_missing(api):
    b = mk_bag(api)["bag"]["id"]
    cancel(api, b)
    assert cancel(api, b).json()["code"] == "bag_cancelled"
    assert cancel(api, 999).status_code == 404


def test_cancelled_bag_is_read_only_and_permanent(api, migrated_db):
    b = mk_bag(api)["bag"]["id"]
    cancel(api, b)
    before = counts(migrated_db)["inventory_event"]
    attempts = [
        api.patch(f"{B}/{b}", json={"notes": "x"}),
        api.post(f"{B}/{b}/open"),
        consume(api, b, 1), discard(api, b, 1), adjust(api, b, 1),
        finish(api, b), reopen(api, b), reopen(api, b, restore_weight_mg=5, reason="r"),
        cancel(api, b),
    ]
    for r in attempts:
        assert r.status_code == 409 and r.json()["code"] == "bag_cancelled", r.text
    assert counts(migrated_db)["inventory_event"] == before
    bag = get_bag(api, b)
    assert bag["status"] == "cancelled" and bag["remaining_weight_mg"] == 0 and bag["notes"] is None
    assert bag["opened_on"] is None
    assert [t for t, _ in kinds(api, b)] == ["purchase", "cancellation"]
    assert api.get(f"{B}/{b}/events").json()["total"] == 2
    assert datetime.fromisoformat(bag["cancelled_at"].replace("Z", "+00:00"))
