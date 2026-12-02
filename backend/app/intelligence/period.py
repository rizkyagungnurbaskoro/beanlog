"""Date-range handling in the configured timezone. Ranges are inclusive local calendar days."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional

from app.core.clock import local_today, to_local_date
from app.core.errors import DomainValidationError
from app.inventory.ledger import field_error


@dataclass(frozen=True)
class Period:
    date_from: Optional[date] = None
    date_to: Optional[date] = None

    def contains_date(self, d: Optional[date]) -> bool:
        if d is None:
            return False
        return (self.date_from is None or d >= self.date_from) and (self.date_to is None or d <= self.date_to)

    def contains(self, moment: Optional[datetime]) -> bool:
        return moment is not None and self.contains_date(to_local_date(moment))

    @property
    def is_open(self) -> bool:
        return self.date_from is None and self.date_to is None

    def describe(self) -> dict:
        return {"date_from": self.date_from, "date_to": self.date_to, "today": local_today()}


def make_period(date_from: Optional[date], date_to: Optional[date]) -> Period:
    if date_from and date_to and date_from > date_to:
        raise DomainValidationError([field_error("date_to", "date_range", "The end date is before the start date.")])
    return Period(date_from, date_to)


def month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"
