"""Bag create/read/list/update/open behavior through the API."""

import pytest

from tests.auth_helpers import AUTH_STATEMENTS

from tests.helpers import make_coffee, make_roaster
from tests.inv_helpers import (
    B, C, G250, KG50, consume, db_rows, events, field_codes, finish, cancel, get_bag, mk_bag, post,
)

TODAY = "2025-06-15"  # FakeClock start


# --- create ------------------------------------------------------------------


def test_create_bag_writes_purchase_event(api, clock):
    coffee = make_coffee(api, default_rest_days=14)
    r = post(
        api, f"{C}/{coffee['id']}/bags",
        {"purchased_weight_mg": G250, "roast_date": "2025-06-10", "price": "150000", "currency": "IDR"},
    )
    assert r.status_code == 201
    body = r.json()
    bag = body["bag"]
    assert bag["purchased_weight_mg"] == G250 and bag["remaining_weight_mg"] == G250
    assert bag["status"] == "active" and bag["opening_state"] == "unopened"
    assert (bag["price"], bag["price_minor"], bag["currency"]) == ("150000.00", 15000000, "IDR")
    assert bag["coffee"] == {
        "id": coffee["id"], "name": coffee["name"], "roaster_id": None, "is_archived": False,
        "roaster_name": None, "primary_photo_id": None, "country": None,
    }
    assert bag["freshness"] == {
        "days_since_roast": 5, "effective_rest_days": 14, "rest_source": "coffee",
        "ready_from": "2025-06-24", "rest_period_reached": False,
    }
    assert bag["finished_at"] is None and bag["cancelled_at"] is None
    assert bag["created_at"] == "2025-06-15T12:00:00Z"
    assert body["wishlist_cleared"] is False
    (ev,) = body["events"]
    assert (ev["event_type"], ev["delta_mg"], ev["bag_id"]) == ("purchase", G250, bag["id"])
    assert ev["effective_delta_mg"] is None and ev["corrects_event_id"] is None
    assert [e["id"] for e in events(api, bag["id"])] == [ev["id"]]


def test_create_minimal_bag(api, clock):
    bag = mk_bag(api, weight=1)["bag"]
    assert bag["remaining_weight_mg"] == 1
    for k in ("purchased_on", "roast_date", "opened_on", "rest_days", "price", "price_minor",
              "currency", "notes"):
        assert bag[k] is None, k
    assert bag["freshness"] == {
        "days_since_roast": None, "effective_rest_days": None, "rest_source": None,
        "ready_from": None, "rest_period_reached": None,
    }


def test_create_bag_all_optional_fields(api, clock):
    res = mk_bag(
        api, purchased_on="2025-06-12", roast_date="2025-06-01", opened_on="2025-06-13",
        rest_days=7, price="18.50", currency="MYR", notes="  gift  ",
    )
    bag = res["bag"]
    assert (bag["purchased_on"], bag["roast_date"], bag["opened_on"]) == (
        "2025-06-12", "2025-06-01", "2025-06-13")
    assert bag["rest_days"] == 7 and bag["notes"] == "gift"
    assert bag["opening_state"] == "opened"
    assert bag["price_minor"] == 1850 and bag["freshness"]["rest_source"] == "bag"
    assert res["warnings"] == []


def test_create_for_missing_coffee_404(api):
    r = post(api, f"{C}/999/bags", {"purchased_weight_mg": G250})
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert db_rows(_engine(), "SELECT count(*) FROM coffee_bag")[0][0] == 0


def _engine():
    from app.db.session import get_engine
    return get_engine()


def test_archived_coffee_blocks_bag_until_restored(api):
    cid = make_coffee(api)["id"]
    api.post(f"{C}/{cid}/archive")
    r = post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": G250})
    assert r.status_code == 409 and r.json()["code"] == "coffee_archived"
    assert api.get(f"{B}", params={"status": "all"}).json()["total"] == 0
    api.post(f"{C}/{cid}/restore")
    assert post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": G250}).status_code == 201


@pytest.mark.parametrize("weight", [0, -1, 250.5, 250000.0, "250", None, True, KG50 + 1])
def test_weight_validation_422(api, weight):
    cid = make_coffee(api)["id"]
    r = post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": weight})
    assert r.status_code == 422 and r.json()["code"] == "validation_error"
    assert [f for f, _ in field_codes(r)] == ["purchased_weight_mg"]
    assert api.get(B, params={"status": "all"}).json()["total"] == 0


def test_weight_boundary_max_ok(api):
    assert mk_bag(api, weight=KG50)["bag"]["remaining_weight_mg"] == KG50


def test_missing_weight_and_unknown_fields_422(api):
    cid = make_coffee(api)["id"]
    assert post(api, f"{C}/{cid}/bags", {}).status_code == 422
    r = post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": G250, "remaining_weight_mg": 5})
    assert r.status_code == 422
    r = post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": G250, "status": "finished"})
    assert r.status_code == 422


def test_future_dates_one_day_slack(api, clock):
    cid = make_coffee(api)["id"]
    ok = post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": G250, "purchased_on": "2025-06-16"})
    assert ok.status_code == 201
    for f in ("purchased_on", "roast_date", "opened_on"):
        r = post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": G250, f: "2025-06-17"})
        assert r.status_code == 422, f
        assert field_codes(r) == [(f, "date_in_future")]


def test_opened_before_roast_422(api, clock):
    cid = make_coffee(api)["id"]
    r = post(api, f"{C}/{cid}/bags", {
        "purchased_weight_mg": G250, "roast_date": "2025-06-10", "opened_on": "2025-06-09"})
    assert r.status_code == 422 and field_codes(r) == [("opened_on", "opened_before_roast")]


@pytest.mark.parametrize("bad", ["2025-6-1", "20250601", "not-a-date", 20250601, "2025-02-30", ""])
def test_malformed_dates_422(api, bad):
    cid = make_coffee(api)["id"]
    r = post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": G250, "roast_date": bad})
    assert r.status_code == 422


def test_price_currency_pair_required(api):
    cid = make_coffee(api)["id"]
    r = post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": G250, "price": "10"})
    assert r.status_code == 422 and field_codes(r) == [("price", "price_currency_pair")]
    r = post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": G250, "currency": "USD"})
    assert r.status_code == 422 and field_codes(r) == [("price", "price_currency_pair")]


def test_warnings_roast_after_purchase_and_long_before(api, clock):
    res = mk_bag(api, purchased_on="2025-06-01", roast_date="2025-06-05")
    assert [w["code"] for w in res["warnings"]] == ["roast_after_purchase"]
    assert res["bag"]["id"]
    res = mk_bag(api, purchased_on="2025-06-01", roast_date="2024-01-01")
    assert [w["code"] for w in res["warnings"]] == ["roast_long_before_purchase"]
    res = mk_bag(api, purchased_on="2025-06-10", opened_on="2025-06-05")
    assert [w["code"] for w in res["warnings"]] == ["opened_before_purchase"]


# --- reads and lists -----------------------------------------------------------


def test_get_bag_and_404(api):
    bag = mk_bag(api)["bag"]
    assert get_bag(api, bag["id"]) == bag
    assert api.get(f"{B}/999").status_code == 404
    assert api.get(f"{B}/0").status_code == 422


def test_nested_list_unknown_coffee_404(api):
    r = api.get(f"{C}/999/bags")
    assert r.status_code == 404 and r.json()["code"] == "not_found"


def _ids(r):
    assert r.status_code == 200, r.text
    return [b["id"] for b in r.json()["items"]]


def test_status_filters_and_default_active(api):
    cid = make_coffee(api)["id"]
    active = mk_bag(api, cid)["bag"]["id"]
    fin = mk_bag(api, cid)["bag"]["id"]
    can = mk_bag(api, cid)["bag"]["id"]
    assert finish(api, fin, disposition="consumed").status_code == 200
    assert cancel(api, can).status_code == 200
    assert _ids(api.get(B)) == [active]
    assert _ids(api.get(B, params={"status": "active"})) == [active]
    assert _ids(api.get(B, params={"status": "finished"})) == [fin]
    assert _ids(api.get(B, params={"status": "cancelled"})) == [can]
    assert set(_ids(api.get(B, params={"status": "all"}))) == {active, fin, can}
    assert _ids(api.get(f"{C}/{cid}/bags", params={"status": "all"})) == [can, fin, active]
    assert api.get(B, params={"status": "bogus"}).status_code == 422


def test_coffee_and_roaster_filters(api):
    r1, r2 = make_roaster(api, "A")["id"], make_roaster(api, "B")["id"]
    c1 = make_coffee(api, roaster_id=r1)["id"]
    c2 = make_coffee(api, roaster_id=r2)["id"]
    b1, b2 = mk_bag(api, c1)["bag"]["id"], mk_bag(api, c2)["bag"]["id"]
    assert _ids(api.get(B, params={"coffee_id": c1})) == [b1]
    assert _ids(api.get(B, params={"roaster_id": r2})) == [b2]
    assert _ids(api.get(B, params={"coffee_id": c1, "roaster_id": r2})) == []
    assert _ids(api.get(f"{C}/{c2}/bags", params={"roaster_id": r2})) == [b2]
    assert _ids(api.get(f"{C}/{c2}/bags", params={"roaster_id": r1})) == []


def test_opened_filter(api, clock):
    cid = make_coffee(api)["id"]
    unopened = mk_bag(api, cid)["bag"]["id"]
    opened = mk_bag(api, cid, opened_on=TODAY)["bag"]["id"]
    assert _ids(api.get(B, params={"opened": "true"})) == [opened]
    assert _ids(api.get(B, params={"opened": "false"})) == [unopened]
    assert set(_ids(api.get(B))) == {opened, unopened}


def test_sort_keys_nulls_last_and_id_tiebreak(api, clock):
    cid = make_coffee(api)["id"]
    a = mk_bag(api, cid, purchased_on="2025-06-01", roast_date="2025-05-01")["bag"]["id"]
    b = mk_bag(api, cid, purchased_on="2025-06-03", roast_date="2025-05-03")["bag"]["id"]
    c = mk_bag(api, cid)["bag"]["id"]  # NULL dates
    d = mk_bag(api, cid, purchased_on="2025-06-03", roast_date="2025-05-03")["bag"]["id"]  # tie with b
    e = mk_bag(api, cid)["bag"]["id"]  # NULL, tie with c
    for key in ("purchased_on", "roast_date"):
        assert _ids(api.get(B, params={"sort": key})) == [a, b, d, c, e], key
        assert _ids(api.get(B, params={"sort": "-" + key})) == [b, d, a, c, e], key


def test_sort_created_at_and_remaining(api, clock):
    cid = make_coffee(api)["id"]
    ids = []
    for w in (300_000, 100_000, 200_000, 100_000):
        ids.append(mk_bag(api, cid, weight=w)["bag"]["id"])
        clock.tick(minutes=1)
    assert _ids(api.get(B, params={"sort": "created_at"})) == ids
    assert _ids(api.get(B, params={"sort": "-created_at"})) == ids[::-1]
    # remaining 100k twice -> id asc tiebreak in both directions
    assert _ids(api.get(B, params={"sort": "remaining_weight_mg"})) == [ids[1], ids[3], ids[2], ids[0]]
    assert _ids(api.get(B, params={"sort": "-remaining_weight_mg"})) == [ids[0], ids[2], ids[1], ids[3]]
    consume(api, ids[0], 250_000)  # now 50k -> smallest
    assert _ids(api.get(B, params={"sort": "remaining_weight_mg"}))[0] == ids[0]
    assert api.get(B, params={"sort": "price"}).status_code == 422


def test_pagination(api):
    cid = make_coffee(api)["id"]
    ids = [mk_bag(api, cid)["bag"]["id"] for _ in range(5)]
    r = api.get(B, params={"sort": "created_at", "limit": 2, "offset": 2})
    assert r.json()["total"] == 5 and r.json()["limit"] == 2 and r.json()["offset"] == 2
    assert _ids(r) == ids[2:4]
    r = api.get(B, params={"offset": 99})
    assert r.status_code == 200 and r.json()["items"] == [] and r.json()["total"] == 5
    assert api.get(B, params={"limit": 200}).status_code == 200
    assert api.get(B, params={"limit": 201}).status_code == 422
    assert api.get(B, params={"limit": 0}).status_code == 422
    assert api.get(B, params={"offset": -1}).status_code == 422


# --- update --------------------------------------------------------------------


def patch(api, bag_id, **body):
    return api.patch(f"{B}/{bag_id}", json=body)


def test_patch_omit_vs_null(api, clock):
    bag = mk_bag(api, purchased_on="2025-06-01", roast_date="2025-05-20", rest_days=5, notes="n")["bag"]
    r = patch(api, bag["id"], notes="changed")
    assert r.status_code == 200
    b = r.json()["bag"]
    assert b["notes"] == "changed" and b["roast_date"] == "2025-05-20" and b["rest_days"] == 5
    b = patch(api, bag["id"], roast_date=None, rest_days=None, notes=None).json()["bag"]
    assert b["roast_date"] is None and b["rest_days"] is None and b["notes"] is None
    assert b["purchased_on"] == "2025-06-01"


def test_patch_empty_body_is_noop(api, clock):
    bag = mk_bag(api)["bag"]
    r = patch(api, bag["id"])
    assert r.status_code == 200 and r.json()["bag"]["updated_at"] == bag["updated_at"]


def test_patch_blank_notes_clear(api):
    bag = mk_bag(api, notes="x")["bag"]
    assert patch(api, bag["id"], notes=" \t ").json()["bag"]["notes"] is None


def test_patch_merged_state_date_validation(api, clock):
    bag = mk_bag(api, roast_date="2025-06-10")["bag"]
    r = patch(api, bag["id"], opened_on="2025-06-09")
    assert r.status_code == 422 and field_codes(r) == [("opened_on", "opened_before_roast")]
    assert get_bag(api, bag["id"])["opened_on"] is None
    b2 = mk_bag(api, opened_on="2025-06-12")["bag"]
    r = patch(api, b2["id"], roast_date="2025-06-13")
    assert r.status_code == 422 and ("opened_on", "opened_before_roast") in field_codes(r)
    assert patch(api, b2["id"], roast_date="2025-06-13", opened_on="2025-06-14").status_code == 200
    assert patch(api, b2["id"], purchased_on="2025-06-30").status_code == 422  # future


def test_patch_warnings_only_for_touched_fields(api, clock):
    bag = mk_bag(api, purchased_on="2025-06-01", roast_date="2025-06-05")["bag"]
    r = patch(api, bag["id"], notes="x")
    assert r.json()["warnings"] == []
    r = patch(api, bag["id"], roast_date="2025-06-06")
    assert [w["code"] for w in r.json()["warnings"]] == ["roast_after_purchase"]


@pytest.mark.parametrize("field,value", [("coffee_id", 2), ("purchased_weight_mg", 5),
                                         ("remaining_weight_mg", 1), ("status", "finished")])
def test_patch_immutable_fields_422(api, field, value):
    bag = mk_bag(api)["bag"]
    r = patch(api, bag["id"], **{field: value})
    assert r.status_code == 422
    assert get_bag(api, bag["id"]) == bag


def test_patch_price_currency_rules(api):
    bag = mk_bag(api, price="10", currency="USD")["bag"]
    for body in ({"price": "5"}, {"currency": "EUR"}):
        r = patch(api, bag["id"], **body)
        assert r.status_code == 422 and field_codes(r) == [("price", "price_currency_pair")]
    r = patch(api, bag["id"], price="5.5", currency="EUR")
    assert (r.json()["bag"]["price"], r.json()["bag"]["currency"]) == ("5.50", "EUR")
    b = patch(api, bag["id"], price=None, currency=None).json()["bag"]
    assert b["price"] is None and b["price_minor"] is None and b["currency"] is None
    assert patch(api, bag["id"], price=None, currency="USD").status_code == 422
    assert patch(api, bag["id"], price="1", currency=None).status_code == 422


def test_patch_cancelled_409_finished_editable(api):
    can = mk_bag(api)["bag"]["id"]
    cancel(api, can)
    r = patch(api, can, notes="x")
    assert r.status_code == 409 and r.json()["code"] == "bag_cancelled"
    fin = mk_bag(api)["bag"]["id"]
    finish(api, fin, disposition="discarded")
    assert patch(api, fin, notes="after").json()["bag"]["notes"] == "after"
    assert patch(api, 999, notes="x").status_code == 404


# --- open ----------------------------------------------------------------------


def test_open_defaults_to_local_today_and_preserves_original(api, clock):
    bag = mk_bag(api)["bag"]
    r = api.post(f"{B}/{bag['id']}/open")
    assert r.status_code == 200 and r.json()["bag"]["opened_on"] == TODAY
    assert r.json()["bag"]["opening_state"] == "opened"
    clock.tick(days=3)
    r = api.post(f"{B}/{bag['id']}/open")
    assert r.status_code == 200 and r.json()["bag"]["opened_on"] == TODAY
    assert api.post(f"{B}/{bag['id']}/open", json={}).json()["bag"]["opened_on"] == TODAY


def test_open_explicit_dates(api, clock):
    bag = mk_bag(api)["bag"]
    r = api.post(f"{B}/{bag['id']}/open", json={"opened_on": "2025-06-12"})
    assert r.json()["bag"]["opened_on"] == "2025-06-12"
    same = api.post(f"{B}/{bag['id']}/open", json={"opened_on": "2025-06-12"})
    assert same.status_code == 200 and same.json()["bag"]["opened_on"] == "2025-06-12"
    other = api.post(f"{B}/{bag['id']}/open", json={"opened_on": "2025-06-13"})
    assert other.status_code == 409 and other.json()["code"] == "already_opened"
    assert get_bag(api, bag["id"])["opened_on"] == "2025-06-12"


def test_open_validation_and_cancelled(api, clock):
    bag = mk_bag(api, roast_date="2025-06-10")["bag"]
    r = api.post(f"{B}/{bag['id']}/open", json={"opened_on": "2025-06-01"})
    assert r.status_code == 422 and field_codes(r) == [("opened_on", "opened_before_roast")]
    assert api.post(f"{B}/{bag['id']}/open", json={"opened_on": "2025-06-30"}).status_code == 422
    can = mk_bag(api)["bag"]["id"]
    cancel(api, can)
    r = api.post(f"{B}/{can}/open")
    assert r.status_code == 409 and r.json()["code"] == "bag_cancelled"
    assert api.post(f"{B}/999/open").status_code == 404
    assert api.post(f"{B}/{bag['id']}/open", json={"x": 1}).status_code == 422


def test_open_warns_when_before_purchase(api, clock):
    bag = mk_bag(api, purchased_on="2025-06-10")["bag"]
    r = api.post(f"{B}/{bag['id']}/open", json={"opened_on": "2025-06-05"})
    assert [w["code"] for w in r.json()["warnings"]] == ["opened_before_purchase"]


def test_open_on_finished_bag_allowed(api, clock):
    bag = mk_bag(api)["bag"]["id"]
    finish(api, bag, disposition="consumed")
    assert api.post(f"{B}/{bag}/open").status_code == 200


def test_opening_state_derivation(api, clock):
    cid = make_coffee(api)["id"]
    bag = mk_bag(api, cid)["bag"]["id"]
    assert get_bag(api, bag)["opening_state"] == "unopened"
    consume(api, bag, 1000)
    b = get_bag(api, bag)
    assert b["opening_state"] == "opened_date_unknown" and b["opened_on"] is None
    api.post(f"{B}/{bag}/open")
    assert get_bag(api, bag)["opening_state"] == "opened"
    # purchase-only bag stays unopened; also after a rejected consumption attempt
    other = mk_bag(api, cid)["bag"]["id"]
    assert consume(api, other, G250 + 1).status_code == 409
    assert get_bag(api, other)["opening_state"] == "unopened"


# --- query count -----------------------------------------------------------------


def _count_statements(engine, fn):
    from sqlalchemy import event

    n = []

    def before(conn, cursor, statement, params, context, executemany):
        n.append(statement)

    event.listen(engine, "before_cursor_execute", before)
    try:
        fn()
    finally:
        event.remove(engine, "before_cursor_execute", before)
    return len(n)


def test_bag_list_statement_count_constant(api, migrated_db):
    engine = migrated_db
    for _ in range(3):
        mk_bag(api, make_coffee(api)["id"])
    small = _count_statements(engine, lambda: api.get(B, params={"limit": 200}))
    for _ in range(12):
        mk_bag(api, make_coffee(api)["id"])
    assert api.get(B, params={"limit": 200}).json()["total"] == 15
    large = _count_statements(engine, lambda: api.get(B, params={"limit": 200}))
    assert small == large and small <= 4 + AUTH_STATEMENTS
