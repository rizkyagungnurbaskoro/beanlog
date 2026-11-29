from datetime import date, datetime

import pytest

from app.inventory.freshness import bag_status, date_problems, derive_freshness, opening_state

D = date
TODAY = D(2026, 3, 10)


def test_unknown_roast_date_hides_everything_date_based():
    f = derive_freshness(None, 14, 7, TODAY)
    assert f.days_since_roast is None
    assert f.ready_from is None
    assert f.rest_period_reached is None
    assert (f.effective_rest_days, f.rest_source) == (14, "bag")  # preference itself still known


def test_unknown_rest_preference():
    f = derive_freshness(D(2026, 3, 1), None, None, TODAY)
    assert f.days_since_roast == 9
    assert f.effective_rest_days is None
    assert f.rest_source is None
    assert f.ready_from is None
    assert f.rest_period_reached is None


def test_zero_bag_rest_days_is_explicit_and_not_falsy():
    f = derive_freshness(D(2026, 3, 1), 0, 14, TODAY)
    assert (f.effective_rest_days, f.rest_source) == (0, "bag")
    assert f.ready_from == D(2026, 3, 1)
    assert f.rest_period_reached is True


def test_zero_coffee_default_is_used():
    f = derive_freshness(D(2026, 3, 1), None, 0, TODAY)
    assert (f.effective_rest_days, f.rest_source) == (0, "coffee")


def test_sources_and_override():
    assert derive_freshness(D(2026, 3, 1), None, 14, TODAY).rest_source == "coffee"
    assert derive_freshness(D(2026, 3, 1), None, 14, TODAY).effective_rest_days == 14
    f = derive_freshness(D(2026, 3, 1), 7, 14, TODAY)
    assert (f.effective_rest_days, f.rest_source) == (7, "bag")


def test_ready_boundary_day():
    roast = D(2026, 3, 1)
    assert derive_freshness(roast, 9, None, D(2026, 3, 10)).rest_period_reached is True
    assert derive_freshness(roast, 9, None, D(2026, 3, 9)).rest_period_reached is False
    assert derive_freshness(roast, 9, None, D(2026, 3, 11)).rest_period_reached is True


def test_future_roast_clamps_days_since_roast():
    f = derive_freshness(D(2026, 3, 11), 5, None, TODAY)
    assert f.days_since_roast == 0
    assert f.rest_period_reached is False
    assert f.ready_from == D(2026, 3, 16)
    assert derive_freshness(TODAY, None, None, TODAY).days_since_roast == 0


def test_leap_day_math():
    assert derive_freshness(D(2028, 2, 28), 2, None, TODAY).ready_from == D(2028, 3, 1)
    assert derive_freshness(D(2027, 2, 28), 2, None, TODAY).ready_from == D(2027, 3, 2)
    assert derive_freshness(D(2028, 2, 28), 1, None, TODAY).ready_from == D(2028, 2, 29)
    assert derive_freshness(D(2028, 2, 29), None, None, D(2028, 3, 1)).days_since_roast == 1
    assert derive_freshness(D(2027, 3, 1), None, None, D(2028, 3, 1)).days_since_roast == 366


@pytest.mark.parametrize(
    "opened,others,state",
    [
        (D(2026, 1, 1), True, "opened"),
        (D(2026, 1, 1), False, "opened"),
        (None, True, "opened_date_unknown"),
        (None, False, "unopened"),
    ],
)
def test_opening_state(opened, others, state):
    assert opening_state(opened, others) == state


@pytest.mark.parametrize(
    "fin,canc,status",
    [
        (None, None, "active"),
        (datetime(2026, 1, 1), None, "finished"),
        (None, datetime(2026, 1, 1), "cancelled"),
        (datetime(2026, 1, 1), datetime(2026, 1, 2), "cancelled"),  # cancelled wins
    ],
)
def test_bag_status(fin, canc, status):
    assert bag_status(fin, canc) == status


def test_date_problems_clean_and_missing():
    assert date_problems(None, None, None, TODAY) == ([], [])
    assert date_problems(D(2026, 3, 1), D(2026, 2, 20), D(2026, 3, 2), TODAY) == ([], [])


def test_future_slack():
    assert date_problems(D(2026, 3, 11), None, None, TODAY) == ([], [])  # today + 1 allowed
    errors, _ = date_problems(D(2026, 3, 12), None, None, TODAY)
    assert errors == [("purchased_on", "date_in_future")]
    errors, _ = date_problems(None, D(2026, 3, 12), D(2026, 3, 12), TODAY)
    assert ("roast_date", "date_in_future") in errors and ("opened_on", "date_in_future") in errors


def test_opened_before_roast_error_and_boundary():
    errors, _ = date_problems(None, D(2026, 3, 5), D(2026, 3, 4), TODAY)
    assert errors == [("opened_on", "opened_before_roast")]
    assert date_problems(None, D(2026, 3, 5), D(2026, 3, 5), TODAY)[0] == []


def test_roast_after_purchase_warning():
    _, w = date_problems(D(2026, 3, 1), D(2026, 3, 2), None, TODAY)
    assert w == [("roast_date", "roast_after_purchase")]
    assert date_problems(D(2026, 3, 1), D(2026, 3, 1), None, TODAY)[1] == []


def test_roast_long_before_purchase_boundary():
    p = D(2026, 3, 1)
    assert date_problems(p, D(2025, 3, 1), None, TODAY)[1] == []  # exactly 365 days
    _, w = date_problems(p, D(2025, 2, 28), None, TODAY)  # 366 days
    assert w == [("roast_date", "roast_long_before_purchase")]


def test_opened_before_purchase_warning():
    _, w = date_problems(D(2026, 3, 5), None, D(2026, 3, 4), TODAY)
    assert w == [("opened_on", "opened_before_purchase")]
    assert date_problems(D(2026, 3, 5), None, D(2026, 3, 5), TODAY)[1] == []


def test_leap_day_dates_in_problems():
    today = D(2028, 3, 1)
    assert date_problems(D(2028, 2, 29), D(2028, 2, 29), D(2028, 2, 29), today) == ([], [])
    # 2027-03-01 -> 2028-02-29 is 365 days (no warning); 2027-02-28 -> 2028-02-29 is 366
    assert date_problems(D(2028, 2, 29), D(2027, 3, 1), None, today)[1] == []
    assert date_problems(D(2028, 2, 29), D(2027, 2, 28), None, today)[1] == [
        ("roast_date", "roast_long_before_purchase")
    ]


def test_codes_are_constant_snake_case_and_never_echo():
    errors, warnings = date_problems(D(2030, 1, 1), D(2030, 2, 1), D(2029, 1, 1), TODAY)
    assert errors and warnings
    for field, code in errors + warnings:
        assert field in {"purchased_on", "roast_date", "opened_on"}
        assert code.replace("_", "").isalpha() and code.islower()
        assert "2030" not in code and "2029" not in code
