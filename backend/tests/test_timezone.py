from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.core import clock
from app.core.config import Settings, get_settings, get_timezone
from app.db import session as session_mod

from tests.test_health import assert_sanitized


def set_tz(monkeypatch, value):
    monkeypatch.setenv("BEANLOG_TIMEZONE", value)
    get_settings.cache_clear()


def test_default_is_utc():
    assert get_settings().timezone == "UTC"
    assert str(get_timezone()) == "UTC"


@pytest.mark.parametrize("name", ["Asia/Jakarta", "Asia/Kuala_Lumpur", "UTC", "America/Los_Angeles"])
def test_valid_names(monkeypatch, name):
    set_tz(monkeypatch, name)
    assert get_settings().timezone == name
    assert str(get_timezone()) == name


@pytest.mark.parametrize("name", ["Mars/Base", "", "utc+8", "../x", "/etc/passwd", "Asia/../UTC", "x" * 300])
def test_invalid_names_fail_settings(monkeypatch, name):
    set_tz(monkeypatch, name)
    with pytest.raises((ValidationError, ValueError)):
        get_settings()
    with pytest.raises((ValidationError, ValueError)):
        Settings()


def test_invalid_timezone_message_is_helpful_not_leaky(monkeypatch):
    set_tz(monkeypatch, "Mars/Base")
    with pytest.raises(ValidationError) as ei:
        get_settings()
    assert "IANA" in str(ei.value)


def test_invalid_timezone_ready_503_sanitized(client, monkeypatch):
    set_tz(monkeypatch, "Mars/Base")
    session_mod.reset_db_state()
    assert_sanitized(client.get("/health/ready"), "Mars/Base", "Mars")


def at(monkeypatch, tz, y, mo, d, h, mi):
    set_tz(monkeypatch, tz)
    monkeypatch.setattr(clock, "utcnow", lambda: datetime(y, mo, d, h, mi, tzinfo=timezone.utc))
    return clock.local_today()


@pytest.mark.parametrize(
    "tz,expected",
    [
        ("Asia/Jakarta", (2026, 3, 2)),
        ("Asia/Kuala_Lumpur", (2026, 3, 2)),
        ("UTC", (2026, 3, 1)),
        ("America/Los_Angeles", (2026, 3, 1)),  # 09:30 local
    ],
)
def test_local_today_across_zones(monkeypatch, tz, expected):
    assert at(monkeypatch, tz, 2026, 3, 1, 17, 30).isoformat() == "%04d-%02d-%02d" % expected


def test_local_today_just_before_and_after_local_midnight(monkeypatch):
    assert at(monkeypatch, "Asia/Jakarta", 2026, 3, 1, 16, 59).isoformat() == "2026-03-01"
    assert at(monkeypatch, "Asia/Jakarta", 2026, 3, 1, 17, 0).isoformat() == "2026-03-02"


def test_local_today_dst_spring_forward_la(monkeypatch):
    # 2026-03-08: clocks jump 02:00 PST -> 03:00 PDT (10:00 UTC).
    assert at(monkeypatch, "America/Los_Angeles", 2026, 3, 8, 9, 59).isoformat() == "2026-03-08"  # 01:59 PST
    assert at(monkeypatch, "America/Los_Angeles", 2026, 3, 8, 10, 0).isoformat() == "2026-03-08"  # 03:00 PDT
    # midnight after the transition uses the PDT offset (-7), not PST (-8)
    assert at(monkeypatch, "America/Los_Angeles", 2026, 3, 9, 6, 59).isoformat() == "2026-03-08"
    assert at(monkeypatch, "America/Los_Angeles", 2026, 3, 9, 7, 0).isoformat() == "2026-03-09"


def test_local_today_leap_day(monkeypatch):
    assert at(monkeypatch, "Asia/Jakarta", 2028, 2, 29, 23, 30).isoformat() == "2028-03-01"
    assert at(monkeypatch, "UTC", 2028, 2, 29, 23, 30).isoformat() == "2028-02-29"
    assert at(monkeypatch, "Asia/Jakarta", 2027, 2, 28, 23, 30).isoformat() == "2027-03-01"


def test_local_today_follows_cache_clear(monkeypatch):
    monkeypatch.setattr(clock, "utcnow", lambda: datetime(2026, 3, 1, 20, 0, tzinfo=timezone.utc))
    assert clock.local_today().isoformat() == "2026-03-01"
    set_tz(monkeypatch, "Asia/Jakarta")
    assert clock.local_today().isoformat() == "2026-03-02"
