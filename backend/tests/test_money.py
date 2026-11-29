import pytest

from app.inventory.money import CURRENCIES, MAX_PRICE_MINOR, MoneyError, format_price, parse_price

SENTINEL = "SENTINEL-XYZ-7"


@pytest.mark.parametrize(
    "price,cur,minor",
    [
        ("0", "JPY", 0),
        ("1500", "JPY", 1500),
        ("12.50", "USD", 1250),
        ("12.5", "USD", 1250),
        ("12", "MYR", 1200),
        ("0.29", "USD", 29),
        ("0.1", "USD", 10),
        ("0.01", "USD", 1),
        ("150000", "IDR", 15_000_000),
        ("1.234", "KWD", 1234),
        ("1.2", "BHD", 1200),
        ("7", "OMR", 7000),
        ("0.001", "JOD", 1),
        ("3.999", "TND", 3999),
    ],
)
def test_parse_exact(price, cur, minor):
    result = parse_price(price, cur)
    assert result == minor and type(result) is int


def test_decimal_float_traps_are_exact():
    assert parse_price("0.29", "USD") == 29  # 0.29*100 == 28.999999999999996 in float
    assert parse_price("1.15", "USD") == 115
    assert parse_price("4.35", "USD") == 435
    assert parse_price("0.1", "KWD") + parse_price("0.2", "KWD") == parse_price("0.3", "KWD")


@pytest.mark.parametrize(
    "minor,cur,text",
    [
        (0, "JPY", "0"),
        (1500, "JPY", "1500"),
        (1250, "USD", "12.50"),
        (5, "USD", "0.05"),
        (15_000_000, "IDR", "150000.00"),
        (1234, "KWD", "1.234"),
        (1, "JOD", "0.001"),
        (0, "USD", "0.00"),
        (MAX_PRICE_MINOR, "USD", "100000000000.00"),
    ],
)
def test_format_exact(minor, cur, text):
    assert format_price(minor, cur) == text


def test_round_trip_all_currencies():
    for cur, exp in CURRENCIES.items():
        for minor in (0, 1, 9, 10, 99, 100, 101, 12345, 10**9 + 7, MAX_PRICE_MINOR):
            assert parse_price(format_price(minor, cur), cur) == minor, (cur, minor)
        assert exp in (0, 2, 3)


def test_max_price_boundary():
    assert parse_price("100000000000.00", "USD") == MAX_PRICE_MINOR
    with pytest.raises(MoneyError):
        parse_price("100000000000.01", "USD")
    assert parse_price("10000000000000", "JPY") == MAX_PRICE_MINOR
    with pytest.raises(MoneyError):
        parse_price("10000000000001", "JPY")
    assert parse_price("10000000000.000", "KWD") == MAX_PRICE_MINOR
    with pytest.raises(MoneyError):
        parse_price("10000000000.001", "KWD")


@pytest.mark.parametrize(
    "bad",
    [1.5, 12, None, b"1", "", " 1", "1 ", "+1", "-1", "-0", "1e3", "1,000", "1.", ".5", ".",
     "NaN", "Infinity", "1_000", "0x10", "１２", "1\n", "1.2.3", "1" * 16, "9" * 16],
)  # fmt: skip
def test_rejects_malformed(bad):
    with pytest.raises(MoneyError):
        parse_price(bad, "USD")


@pytest.mark.parametrize("price,cur", [("1.234", "USD"), ("1.5", "JPY"), ("1.0", "JPY"), ("1.2345", "KWD"), ("0.001", "IDR")])
def test_rejects_too_many_decimals(price, cur):
    with pytest.raises(MoneyError):
        parse_price(price, cur)


def test_fifteen_digits_pattern_boundary():
    with pytest.raises(MoneyError):
        parse_price("9" * 15, "JPY")  # 15 digits > max, still rejected, via size
    with pytest.raises(MoneyError):
        parse_price("1" * 16, "JPY")  # pattern


@pytest.mark.parametrize("cur", ["usd", "XXX", "", "US", "USDD", None, 1, "Usd"])
def test_rejects_bad_currency(cur):
    with pytest.raises(MoneyError):
        parse_price("1", cur)
    with pytest.raises(MoneyError):
        format_price(1, cur)


@pytest.mark.parametrize("minor", [-1, 1.5, "100", None, True, False])
def test_format_rejects_bad_minor(minor):
    with pytest.raises(MoneyError):
        format_price(minor, "USD")


def test_errors_never_echo_input():
    cases = [
        lambda: parse_price(SENTINEL, "USD"),
        lambda: parse_price("1" + SENTINEL, "USD"),
        lambda: parse_price("1", SENTINEL),
        lambda: parse_price("1.2345" , SENTINEL),
        lambda: format_price(1, SENTINEL),
        lambda: format_price(SENTINEL, "USD"),
        lambda: parse_price("9" * 20, "USD"),
    ]
    for case in cases:
        with pytest.raises(MoneyError) as ei:
            case()
        msg = str(ei.value)
        assert SENTINEL not in msg and "99999" not in msg and "1.2345" not in msg


def test_messages_are_constant():
    msgs = set()
    for _ in range(2):
        for v in ("a", "b", "c"):
            with pytest.raises(MoneyError) as ei:
                parse_price(v, "USD")
            msgs.add(str(ei.value))
    assert len(msgs) == 1


def test_exponent_table_matches_spec():
    assert {c for c, e in CURRENCIES.items() if e == 0} == {"JPY", "KRW", "VND"}
    assert {c for c, e in CURRENCIES.items() if e == 3} == {"KWD", "BHD", "OMR", "JOD", "TND"}
    assert CURRENCIES["IDR"] == 2 and CURRENCIES["USD"] == 2 and CURRENCIES["MYR"] == 2
