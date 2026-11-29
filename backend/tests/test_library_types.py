from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import Column, Integer, MetaData, Table, create_engine, select, text

from app.db.types import UTCDateTime

meta = MetaData()
t = Table("t", meta, Column("id", Integer, primary_key=True), Column("at", UTCDateTime))


@pytest.fixture
def eng(tmp_path):
    e = create_engine(f"sqlite:///{tmp_path / 'types.db'}")
    meta.create_all(e)
    yield e
    e.dispose()


def test_naive_datetime_rejected(eng):
    from sqlalchemy.exc import StatementError

    with eng.begin() as c, pytest.raises((ValueError, StatementError)):
        c.execute(t.insert().values(at=datetime(2025, 1, 1)))


def test_round_trip_returns_aware_utc(eng):
    value = datetime(2025, 3, 4, 5, 6, 7, 123456, tzinfo=timezone.utc)
    with eng.begin() as c:
        c.execute(t.insert().values(id=1, at=value))
    with eng.connect() as c:
        got = c.execute(select(t.c.at)).scalar_one()
        raw = c.execute(text("SELECT at FROM t")).scalar_one()
    assert got == value and got.tzinfo is not None and got.utcoffset() == timedelta(0)
    assert raw.startswith("2025-03-04 05:06:07")  # stored as naive UTC


def test_non_utc_offset_is_converted(eng):
    plus7 = timezone(timedelta(hours=7))
    with eng.begin() as c:
        c.execute(t.insert().values(id=1, at=datetime(2025, 1, 1, 7, 0, tzinfo=plus7)))
    with eng.connect() as c:
        got = c.execute(select(t.c.at)).scalar_one()
        raw = c.execute(text("SELECT at FROM t")).scalar_one()
    assert got == datetime(2025, 1, 1, 0, 0, tzinfo=timezone.utc)
    assert got.utcoffset() == timedelta(0)
    assert raw.startswith("2025-01-01 00:00:00")


def test_null_round_trips(eng):
    with eng.begin() as c:
        c.execute(t.insert().values(id=1, at=None))
    with eng.connect() as c:
        assert c.execute(select(t.c.at)).scalar_one() is None
