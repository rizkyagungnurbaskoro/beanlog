"""Exact decimal-string <-> integer minor unit conversion. Pure, no I/O."""

import re
from decimal import Decimal

CURRENCIES: dict[str, int] = {
    **dict.fromkeys(
        (
            "USD EUR GBP MYR IDR SGD THB AUD CAD NZD CHF CNY HKD TWD INR PHP AED SAR"
        ).split(),
        2,
    ),
    **dict.fromkeys(("JPY", "KRW", "VND"), 0),
    **dict.fromkeys(("KWD", "BHD", "OMR", "JOD", "TND"), 3),
}
MAX_PRICE_MINOR = 10**13

_PRICE_PATTERN = re.compile(r"[0-9]{1,15}(?:\.[0-9]{1,3})?")


class MoneyError(ValueError):
    """Invalid price or currency. Messages are constant and never echo input."""


def _exponent(currency: str) -> int:
    if not isinstance(currency, str) or currency not in CURRENCIES:
        raise MoneyError("Unsupported currency.")
    return CURRENCIES[currency]


def parse_price(price: str, currency: str) -> int:
    """Convert e.g. ``"12.50"`` + ``"USD"`` to 1250 minor units, exactly."""
    exponent = _exponent(currency)
    if not isinstance(price, str) or _PRICE_PATTERN.fullmatch(price) is None:
        raise MoneyError("Price must be a plain decimal string such as 12.50.")
    whole, _, fraction = price.partition(".")
    if len(fraction) > exponent:
        raise MoneyError("Price has more decimal places than the currency allows.")
    minor = int(whole + fraction.ljust(exponent, "0"))
    if minor > MAX_PRICE_MINOR:
        raise MoneyError("Price is too large.")
    return minor


def format_price(minor: int, currency: str) -> str:
    """Render minor units with exactly the currency's number of decimals."""
    exponent = _exponent(currency)
    if isinstance(minor, bool) or not isinstance(minor, int) or minor < 0:
        raise MoneyError("Amount must be a non-negative integer.")
    if exponent == 0:
        return str(minor)
    return str(Decimal(minor).scaleb(-exponent).quantize(Decimal(1).scaleb(-exponent)))
