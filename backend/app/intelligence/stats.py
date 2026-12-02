"""Small pure helpers. Missing values are never zero: they are dropped before any statistic."""

import math
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Iterable, Optional, TypeVar

from app.inventory.money import CURRENCIES, format_price

T = TypeVar("T")


def known(values: Iterable[Optional[float]]) -> list[float]:
    return [v for v in values if v is not None]


def mean(values: Iterable[Optional[float]], places: int = 2) -> Optional[float]:
    vals = known(values)
    if not vals:
        return None
    q = Decimal(1).scaleb(-places)
    total = sum(Decimal(str(v)) for v in vals)
    return float((total / Decimal(len(vals))).quantize(q, rounding=ROUND_HALF_UP))


def sd(values: Iterable[Optional[float]], places: int = 2) -> Optional[float]:
    vals = known(values)
    if len(vals) < 2:
        return None
    m = sum(vals) / len(vals)
    return round(math.sqrt(sum((v - m) ** 2 for v in vals) / (len(vals) - 1)), places)


def group(items: Iterable[T], key) -> dict:
    out: dict = defaultdict(list)
    for i in items:
        k = key(i)
        if k is not None:
            out[k].append(i)
    return out


def norm(text: Optional[str]) -> Optional[str]:
    """Group key for free-text attributes: case/space-insensitive, empty is missing."""
    if text is None:
        return None
    t = " ".join(text.split())
    return t.casefold() if t else None


def first_label(items: Iterable[Optional[str]]) -> Optional[str]:
    """Most common original spelling, ties by alphabetical order (deterministic)."""
    counts: dict[str, int] = defaultdict(int)
    for t in items:
        if t and t.strip():
            counts[" ".join(t.split())] += 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0] if counts else None


def exponent(currency: str) -> int:
    return CURRENCIES.get(currency, 2)


def money(minor: int, currency: str) -> dict:
    """Integer minor units plus the currency's exponent and a display string. Never mixed across currencies."""
    try:
        display = format_price(minor, currency)
    except Exception:  # unknown currency code in legacy data: show raw minor units
        display = str(minor)
    return {"currency": currency, "exponent": exponent(currency), "minor": int(minor), "display": display}


def round_minor(value: Fraction) -> int:
    return int((Decimal(value.numerator) / Decimal(value.denominator)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def per_gram_display(total_minor: Fraction | int, weight_mg: int, currency: str) -> Optional[str]:
    """Major-unit price per gram with two spare decimals, e.g. '0.4833' for USD."""
    if weight_mg <= 0:
        return None
    exp = exponent(currency)
    value = Decimal(Fraction(total_minor).numerator) / Decimal(Fraction(total_minor).denominator)
    per_g = value / (Decimal(weight_mg) / Decimal(1000))
    return str((per_g.scaleb(-exp)).quantize(Decimal(1).scaleb(-(exp + 2)), rounding=ROUND_HALF_UP))


def monthly_range(first: str, last: str) -> list[str]:
    y, m = int(first[:4]), int(first[5:])
    ly, lm = int(last[:4]), int(last[5:])
    out = []
    while (y, m) <= (ly, lm):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out
