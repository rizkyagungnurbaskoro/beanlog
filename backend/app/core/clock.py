"""Single source of the current time (tests patch ``app.core.clock.utcnow``
or ``app.core.clock.local_today``)."""

from datetime import date, datetime, timezone

from app.core.config import get_timezone


def utcnow() -> datetime:
    """Timezone-aware current UTC time."""
    return datetime.now(timezone.utc)


def local_today() -> date:
    """Today's calendar date in the configured timezone (BEANLOG_TIMEZONE)."""
    return utcnow().astimezone(get_timezone()).date()


def to_local_date(moment: datetime) -> date:
    """Calendar date of an aware timestamp in the configured timezone."""
    return moment.astimezone(get_timezone()).date()
