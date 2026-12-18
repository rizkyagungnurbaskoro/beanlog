"""Regressions for the Phase 3C independent-review findings."""

import sqlite3

import pytest

from tests import dbraw

from tests.inv_helpers import (
    B, G250, adjust, cancel, consume, discard, field_codes, finish, get_bag, mk_bag, reopen,
)


# --- opening_state only reflects real usage -----------------------------------------------


def test_cancelled_bag_is_not_reported_as_opened(api):
    b = mk_bag(api)["bag"]["id"]
    assert cancel(api, b).status_code == 200
    bag = get_bag(api, b)
    assert bag["status"] == "cancelled"
    assert bag["opening_state"] == "unopened"


def test_positive_adjustment_does_not_imply_opening(api):
    b = mk_bag(api)["bag"]["id"]
    assert adjust(api, b, 1000, reason="found extra").status_code == 200
    assert get_bag(api, b)["opening_state"] == "unopened"


@pytest.mark.parametrize("use", [consume, discard])
def test_consumption_or_discard_without_opening_date_is_date_unknown(api, use):
    b = mk_bag(api)["bag"]["id"]
    assert use(api, b, 1000).status_code == 200
    assert get_bag(api, b)["opening_state"] == "opened_date_unknown"


def test_recorded_opening_date_wins(api):
    b = mk_bag(api, opened_on="2025-06-14")["bag"]["id"]
    assert get_bag(api, b)["opening_state"] == "opened"


# --- opened_on cannot be cleared (would bypass the cancellation rule) ---------------------


def test_patch_cannot_clear_opened_on_and_cancel_stays_blocked(api):
    b = mk_bag(api, opened_on="2025-06-14")["bag"]["id"]
    r = api.patch(f"{B}/{b}", json={"opened_on": None})
    assert r.status_code == 422
    assert field_codes(r) == [("opened_on", "opened_on_cannot_be_cleared")]
    assert get_bag(api, b)["opened_on"] == "2025-06-14"
    assert cancel(api, b).status_code == 409  # cancellation_not_allowed


def test_patch_may_still_correct_opened_on_to_another_date(api):
    b = mk_bag(api, opened_on="2025-06-14")["bag"]["id"]
    r = api.patch(f"{B}/{b}", json={"opened_on": "2025-06-13"})
    assert r.status_code == 200 and r.json()["bag"]["opened_on"] == "2025-06-13"


def test_patch_null_opened_on_on_unopened_bag_is_a_noop(api):
    b = mk_bag(api)["bag"]["id"]
    r = api.patch(f"{B}/{b}", json={"opened_on": None})
    assert r.status_code == 200 and r.json()["bag"]["opened_on"] is None


def test_database_also_refuses_to_clear_opened_on(migrated_db):
    """Backstop: even raw SQL cannot clear a recorded opening date."""
    con = dbraw.raw(role="owner")  # unclaimed fixture, FORCE RLS and triggers still apply
    now = "2026-01-01 00:00:00"
    try:
        con.execute(
            "INSERT INTO coffee (workspace_id, public_id, name,is_blend,is_favorite,created_at,updated_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), 'c',FALSE,FALSE,?,?)",
            (now, now),
        )
        con.execute(
            "INSERT INTO coffee_bag (workspace_id, public_id, coffee_id,purchased_weight_mg,opened_on,created_at,updated_at) "
            "VALUES (1, substr(lower(hex(randomblob(18))),1,36), 1,250000,'2026-01-01',?,?)",
            (now, now),
        )
        con.commit()
        with pytest.raises(dbraw.IntegrityError, match="coffee_bag_opened_irreversible"):
            con.execute("UPDATE coffee_bag SET opened_on=NULL WHERE id=1")
        con.execute("UPDATE coffee_bag SET opened_on='2026-01-02' WHERE id=1")  # re-dating is allowed
        con.commit()
    finally:
        con.close()


# --- reasons are never silently dropped ------------------------------------------------------


def test_finish_empty_bag_with_reason_is_rejected(api):
    b = mk_bag(api)["bag"]["id"]
    consume(api, b, G250)
    r = finish(api, b, reason="all gone")
    assert r.status_code == 422
    assert field_codes(r) == [("reason", "reason_not_applicable")]
    assert get_bag(api, b)["status"] == "active"
    assert finish(api, b).status_code == 200


def test_finish_with_stock_keeps_optional_reason_on_the_event(api):
    b = mk_bag(api)["bag"]["id"]
    r = finish(api, b, disposition="discarded", reason="stale")
    assert r.status_code == 200
    assert r.json()["events"][0]["reason"] == "stale"


def test_reopen_without_restore_rejects_a_reason(api):
    b = mk_bag(api)["bag"]["id"]
    consume(api, b, G250)
    finish(api, b)
    r = reopen(api, b, reason="oops")
    assert r.status_code == 422
    assert field_codes(r) == [("reason", "reason_not_applicable")]
    assert get_bag(api, b)["status"] == "finished"
    ok = reopen(api, b)
    assert ok.status_code == 200 and ok.json()["bag"]["status"] == "active"


# --- header validation errors name their source ---------------------------------------------


def test_overlong_idempotency_key_reports_header_source_without_echo(api):
    key = "k" * 300
    r = api.post(f"{B}/1/consumption", json={"weight_mg": 1}, headers={"Idempotency-Key": key})
    assert r.status_code == 422
    body = r.json()
    assert any(e["in"] == "header" for e in body["errors"])
    assert key not in r.text
