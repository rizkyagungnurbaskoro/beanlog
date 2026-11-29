"""Single source of the current time (tests patch ``app.core.clock.utcnow``)."""

from datetime import datetime, timezone


def utcnow() -> datetime:
    """Timezone-aware current UTC time."""
    return datetime.now(timezone.utc)
