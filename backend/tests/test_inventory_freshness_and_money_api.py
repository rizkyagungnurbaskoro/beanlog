"""Freshness derivation, timezone-dependent dates and money round-trips through the API."""

from tests.auth_helpers import relogin
from datetime import datetime, timezone

import pytest

from app.core.config import get_settings
from tests.helpers import make_coffee
from tests.inv_helpers import B, C, G250, assert_clean, consume, field_codes, get_bag, mk_bag, post


def set_tz(monkeypatch, name):
    monkeypatch.setenv("BEANLOG_TIMEZONE", name)
    get_settings.cache_clear()


def fresh(api, bag_id):
    return get_bag(api, bag_id)["freshness"]


# --- freshness ---------------------------------------------------------------------------


def test_unknown_roast_date_gives_nulls(api, clock):
    cid = make_coffee(api, default_rest_days=14)["id"]
    f = mk_bag(api, cid)["bag"]["freshness"]
    assert f == {"days_since_roast": None, "effective_rest_days": 14, "rest_source": "coffee",
                 "ready_from": None, "rest_period_reached": None}


def test_unknown_rest_preference_gives_null_derived(api, clock):
    f = mk_bag(api, roast_date="2025-06-10")["bag"]["freshness"]
    assert f == {"days_since_roast": 5, "effective_rest_days": None, "rest_source": None,
                 "ready_from": None, "rest_period_reached": None}


def test_bag_zero_rest_days_is_explicit_not_fallback(api, clock):
    cid = make_coffee(api, default_rest_days=14)["id"]
    f = mk_bag(api, cid, roast_date="2025-06-10", rest_days=0)["bag"]["freshness"]
    assert (f["effective_rest_days"], f["rest_source"]) == (0, "bag")
    assert f["ready_from"] == "2025-06-10" and f["rest_period_reached"] is True
    g = mk_bag(api, cid, roast_date="2025-06-10")["bag"]["freshness"]
    assert (g["effective_rest_days"], g["rest_source"], g["ready_from"]) == (14, "coffee", "2025-06-24")


def test_bag_rest_overrides_coffee_and_coffee_change_propagates(api, clock):
    cid = make_coffee(api, default_rest_days=14)["id"]
    own = mk_bag(api, cid, roast_date="2025-06-10", rest_days=7)["bag"]["id"]
    inherit = mk_bag(api, cid, roast_date="2025-06-10")["bag"]["id"]
    assert fresh(api, own)["effective_rest_days"] == 7 and fresh(api, inherit)["effective_rest_days"] == 14
    api.patch(f"{C}/{cid}", json={"default_rest_days": 21})
    assert fresh(api, inherit)["effective_rest_days"] == 21 and fresh(api, inherit)["ready_from"] == "2025-07-01"
    assert fresh(api, own)["effective_rest_days"] == 7
    api.patch(f"{C}/{cid}", json={"default_rest_days": None})
    f = fresh(api, inherit)
    assert f["effective_rest_days"] is None and f["rest_source"] is None and f["ready_from"] is None
    api.patch(f"{B}/{own}", json={"rest_days": None})
    assert fresh(api, own)["rest_source"] is None


def test_rest_boundary_day(api, clock):
    cid = make_coffee(api, default_rest_days=14)["id"]
    ready_today = mk_bag(api, cid, roast_date="2025-06-01")["bag"]["id"]
    ready_tomorrow = mk_bag(api, cid, roast_date="2025-06-02")["bag"]["id"]
    assert fresh(api, ready_today)["ready_from"] == "2025-06-15"
    assert fresh(api, ready_today)["rest_period_reached"] is True
    assert fresh(api, ready_tomorrow)["rest_period_reached"] is False
    clock.tick(days=1)
    assert fresh(api, ready_tomorrow)["rest_period_reached"] is True
    assert fresh(api, ready_tomorrow)["days_since_roast"] == 14


def test_future_roast_date_clamps_days_since_roast(api, clock):
    f = mk_bag(api, roast_date="2025-06-16")["bag"]["freshness"]
    assert f["days_since_roast"] == 0


def test_leap_day(api, clock):
    clock.set(datetime(2028, 3, 1, 12, tzinfo=timezone.utc))
    relogin(api)  # the fake clock jumped past the session's lifetime
    cid = make_coffee(api, default_rest_days=14)["id"]
    f = mk_bag(api, cid, roast_date="2028-02-29")["bag"]["freshness"]
    assert f["days_since_roast"] == 1 and f["ready_from"] == "2028-03-14"
    r = post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": 5, "roast_date": "2027-02-29"})
    assert r.status_code == 422


def test_resting_never_blocks_consumption_or_open(api, clock):
    cid = make_coffee(api, default_rest_days=30)["id"]
    b = mk_bag(api, cid, roast_date="2025-06-15")["bag"]["id"]
    assert fresh(api, b)["rest_period_reached"] is False
    assert consume(api, b, 100).status_code == 200
    r = api.post(f"{B}/{b}/open")
    assert r.status_code == 200 and r.json()["bag"]["freshness"]["rest_period_reached"] is False


# --- timezones ----------------------------------------------------------------------------------


LATE_UTC = datetime(2025, 6, 15, 20, 0, tzinfo=timezone.utc)  # 2025-06-16 03:00 in Jakarta


def test_day_rollover_utc_vs_jakarta(api, clock, monkeypatch):
    clock.set(LATE_UTC)
    cid = make_coffee(api, default_rest_days=5)["id"]
    utc_bag = mk_bag(api, cid, roast_date="2025-06-10")["bag"]["id"]
    assert fresh(api, utc_bag)["days_since_roast"] == 5
    assert api.post(f"{B}/{utc_bag}/open").json()["bag"]["opened_on"] == "2025-06-15"
    set_tz(monkeypatch, "Asia/Jakarta")
    assert fresh(api, utc_bag)["days_since_roast"] == 6
    jak = mk_bag(api, cid, roast_date="2025-06-10")["bag"]["id"]
    assert fresh(api, jak)["rest_period_reached"] is True  # ready 2025-06-15
    assert api.post(f"{B}/{jak}/open").json()["bag"]["opened_on"] == "2025-06-16"
    # created_at stays in UTC regardless of the configured zone
    assert get_bag(api, jak)["created_at"] == "2025-06-15T20:00:00Z"


def test_future_slack_follows_local_date(api, clock, monkeypatch):
    clock.set(datetime(2025, 6, 15, 17, 30, tzinfo=timezone.utc))  # 06-16 01:30 in UTC+8
    cid = make_coffee(api)["id"]
    body = lambda d: {"purchased_weight_mg": 5, "purchased_on": d}  # noqa: E731
    assert post(api, f"{C}/{cid}/bags", body("2025-06-16")).status_code == 201
    assert post(api, f"{C}/{cid}/bags", body("2025-06-17")).status_code == 422  # UTC: today+2
    set_tz(monkeypatch, "Asia/Kuala_Lumpur")
    assert post(api, f"{C}/{cid}/bags", body("2025-06-17")).status_code == 201  # local today+1
    r = post(api, f"{C}/{cid}/bags", body("2025-06-18"))
    assert r.status_code == 422 and field_codes(r) == [("purchased_on", "date_in_future")]


def test_open_default_in_west_of_utc_zone(api, clock, monkeypatch):
    clock.set(datetime(2025, 6, 15, 3, 0, tzinfo=timezone.utc))  # still 06-14 in Los Angeles
    set_tz(monkeypatch, "America/Los_Angeles")
    b = mk_bag(api)["bag"]["id"]
    assert api.post(f"{B}/{b}/open").json()["bag"]["opened_on"] == "2025-06-14"


# --- money ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("price,currency,minor,shown", [
    ("150000", "IDR", 15000000, "150000.00"),
    ("18.50", "MYR", 1850, "18.50"),
    ("18.5", "MYR", 1850, "18.50"),
    ("0", "USD", 0, "0.00"),
    ("12.34", "USD", 1234, "12.34"),
    ("1500", "JPY", 1500, "1500"),
    ("3.125", "KWD", 3125, "3.125"),
    ("3", "KWD", 3000, "3.000"),
    ("0.1", "USD", 10, "0.10"),
    ("0.29", "USD", 29, "0.29"),
    ("19.99", "EUR", 1999, "19.99"),
    ("100000000000.00", "USD", 10**13, "100000000000.00"),
])
def test_money_round_trip(api, price, currency, minor, shown):
    bag = mk_bag(api, price=price, currency=currency)["bag"]
    assert (bag["price_minor"], bag["price"], bag["currency"]) == (minor, shown, currency)
    again = get_bag(api, bag["id"])
    assert (again["price_minor"], again["price"]) == (minor, shown)
    listed = api.get(B, params={"coffee_id": bag["coffee"]["id"]}).json()["items"][0]
    assert listed["price"] == shown


def test_money_patch_round_trip(api):
    bag = mk_bag(api)["bag"]
    r = api.patch(f"{B}/{bag['id']}", json={"price": "1500", "currency": "JPY"}).json()["bag"]
    assert (r["price"], r["price_minor"]) == ("1500", 1500)
    r = api.patch(f"{B}/{bag['id']}", json={"price": "3.125", "currency": "KWD"}).json()["bag"]
    assert (r["price"], r["price_minor"], r["currency"]) == ("3.125", 3125, "KWD")


@pytest.mark.parametrize("price,currency,code", [
    ("1.5", "JPY", "invalid_price"),
    ("1e3", "USD", "invalid_price"),
    ("-1", "USD", "invalid_price"),
    ("-0.01", "USD", "invalid_price"),
    ("1.234", "USD", "invalid_price"),
    ("1.2345", "KWD", "invalid_price"),
    ("1,5", "USD", "invalid_price"),
    (" 5", "USD", "invalid_price"),
    ("", "USD", "invalid_price"),
    ("abc", "USD", "invalid_price"),
    ("NaN", "USD", "invalid_price"),
    (".5", "USD", "invalid_price"),
    ("100000000000.01", "USD", "invalid_price"),
    ("5", "usd", "unsupported_currency"),
    ("5", "XXX", "unsupported_currency"),
    ("5", "US", "unsupported_currency"),
    ("5", "", "unsupported_currency"),
])
def test_money_rejections_are_field_level_and_sanitized(api, price, currency, code):
    cid = make_coffee(api)["id"]
    r = post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": G250, "price": price, "currency": currency})
    assert r.status_code == 422 and r.json()["code"] == "validation_error"
    assert field_codes(r) == [("price" if code == "invalid_price" else "currency", code)]
    if len(price) > 5:  # shorter values collide with the constant example in the message
        assert price not in r.text
    assert_clean(r)
    assert api.get(B, params={"status": "all"}).json()["total"] == 0


@pytest.mark.parametrize("price", [12.5, 12, True, ["1"], {"a": 1}, "9" * 40])
def test_money_non_string_or_oversized_rejected_without_echo(api, price):
    cid = make_coffee(api)["id"]
    r = post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": G250, "price": price, "currency": "USD"})
    assert r.status_code == 422
    assert [f for f, _ in field_codes(r)] == ["price"]
    if isinstance(price, str):
        assert price not in r.text
    assert_clean(r)


def test_currency_unsupported_after_four_chars_and_long_currency(api):
    cid = make_coffee(api)["id"]
    r = post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": 5, "price": "5", "currency": "USDX"})
    assert r.status_code == 422 and "USDX" not in r.text
