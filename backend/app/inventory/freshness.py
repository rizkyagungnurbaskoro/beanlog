"""Derived bag freshness, status and date sanity rules. Pure, no I/O."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal, Optional

RestSource = Literal["bag", "coffee"]
OpeningState = Literal["opened", "opened_date_unknown", "unopened"]
BagStatus = Literal["active", "finished", "cancelled"]

# Dates up to one day ahead are accepted: the client's local date can be ahead of ours.
_FUTURE_SLACK = timedelta(days=1)
_MAX_ROAST_TO_PURCHASE = timedelta(days=365)


@dataclass(frozen=True)
class Freshness:
    days_since_roast: Optional[int]
    effective_rest_days: Optional[int]
    rest_source: Optional[RestSource]
    ready_from: Optional[date]
    rest_period_reached: Optional[bool]


def derive_freshness(
    roast_date: Optional[date],
    bag_rest_days: Optional[int],
    coffee_default_rest_days: Optional[int],
    today: date,
) -> Freshness:
    """0 rest days is an explicit preference and never falls back to the coffee default."""
    rest_days: Optional[int]
    source: Optional[RestSource]
    if bag_rest_days is not None:
        rest_days, source = bag_rest_days, "bag"
    elif coffee_default_rest_days is not None:
        rest_days, source = coffee_default_rest_days, "coffee"
    else:
        rest_days, source = None, None

    days_since_roast = None if roast_date is None else max(0, (today - roast_date).days)
    ready_from = (
        roast_date + timedelta(days=rest_days)
        if roast_date is not None and rest_days is not None
        else None
    )
    return Freshness(
        days_since_roast=days_since_roast,
        effective_rest_days=rest_days,
        rest_source=source,
        ready_from=ready_from,
        rest_period_reached=None if ready_from is None else today >= ready_from,
    )


def opening_state(opened_on: Optional[date], has_other_events: bool) -> OpeningState:
    """``has_other_events``: True when the bag has consumption or discard events (coffee was
    used). Other non-purchase events (positive adjustments, corrections, cancellations) do
    not imply the bag was opened."""
    if opened_on is not None:
        return "opened"
    return "opened_date_unknown" if has_other_events else "unopened"


def bag_status(finished_at: Optional[datetime], cancelled_at: Optional[datetime]) -> BagStatus:
    if cancelled_at is not None:
        return "cancelled"
    return "finished" if finished_at is not None else "active"


def date_problems(
    purchased_on: Optional[date],
    roast_date: Optional[date],
    opened_on: Optional[date],
    today: date,
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Return ``(errors, warnings)`` as ``(field, code)`` pairs; codes are constants."""
    errors: list[tuple[str, str]] = []
    warnings: list[tuple[str, str]] = []
    latest = today + _FUTURE_SLACK
    for field, value in (
        ("purchased_on", purchased_on),
        ("roast_date", roast_date),
        ("opened_on", opened_on),
    ):
        if value is not None and value > latest:
            errors.append((field, "date_in_future"))
    if opened_on is not None and roast_date is not None and opened_on < roast_date:
        errors.append(("opened_on", "opened_before_roast"))

    if purchased_on is not None and roast_date is not None:
        if roast_date > purchased_on:
            warnings.append(("roast_date", "roast_after_purchase"))
        elif purchased_on - roast_date > _MAX_ROAST_TO_PURCHASE:
            warnings.append(("roast_date", "roast_long_before_purchase"))
    if opened_on is not None and purchased_on is not None and opened_on < purchased_on:
        warnings.append(("opened_on", "opened_before_purchase"))
    return errors, warnings
