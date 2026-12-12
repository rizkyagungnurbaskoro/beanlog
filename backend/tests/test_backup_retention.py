"""Schedule and retention of the scheduled Core backups (deploy/backup_retention.py)."""
import datetime as dt
import importlib.util
import os
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "backup_retention", Path(__file__).resolve().parents[2] / "deploy" / "backup_retention.py")
br = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(br)

UTC = dt.timezone.utc


def name(y, mo, d, h=20, mi=0):  # UTC stamp; 20:00 UTC is 03:00 next day in Jakarta
    return f"beanlog-{y:04d}{mo:02d}{d:02d}T{h:02d}{mi:02d}00Z"


def test_boundary_is_0300_jakarta_whatever_the_mac_timezone():
    # 03:00 Jakarta (UTC+7) is 20:00 UTC the day before
    assert br.latest_boundary(dt.datetime(2026, 12, 12, 4, 0, tzinfo=UTC)) == dt.datetime(2026, 12, 11, 20, 0, tzinfo=UTC)
    # at 02:59 Jakarta the boundary is still yesterday's
    assert br.latest_boundary(dt.datetime(2026, 12, 11, 19, 59, tzinfo=UTC)) == dt.datetime(2026, 12, 10, 20, 0, tzinfo=UTC)
    assert br.latest_boundary(dt.datetime(2026, 12, 11, 20, 0, tzinfo=UTC)) == dt.datetime(2026, 12, 11, 20, 0, tzinfo=UTC)


def test_due_after_boundary_only_once_and_catches_up_after_sleep():
    last = [name(2026, 12, 11, 20, 5)]  # 03:05 Jakarta on 12 Dec
    assert not br.is_due(last, dt.datetime(2026, 12, 11, 23, 0, tzinfo=UTC))   # same day
    assert not br.is_due(last, dt.datetime(2026, 12, 12, 19, 0, tzinfo=UTC))   # 02:00 next day, not yet
    assert br.is_due(last, dt.datetime(2026, 12, 12, 20, 0, tzinfo=UTC))       # 03:00 next day
    assert br.is_due(last, dt.datetime(2026, 12, 15, 9, 0, tzinfo=UTC))        # Mac was off for days
    assert br.is_due([], dt.datetime(2026, 12, 12, 1, 0, tzinfo=UTC))          # first ever run


def test_retention_7_daily_4_weekly_3_monthly():
    names = []
    day = dt.date(2026, 12, 12)
    for i in range(200):  # one a day for 200 days
        d = day - dt.timedelta(days=i)
        names.append(name(d.year, d.month, d.day))
    keep = br.keep_set(names)
    assert len(keep) <= 7 + 4 + 3
    newest7 = {name((day - dt.timedelta(days=i)).year, (day - dt.timedelta(days=i)).month, (day - dt.timedelta(days=i)).day) for i in range(7)}
    assert newest7 <= keep, "the last 7 days are all kept"
    assert max(names) in keep
    # 4 weekly + 3 monthly add at most 7 older ones; far-old backups are not kept
    assert name(2026, 1, 1) not in keep and name(2026, 6, 1) not in keep
    months = {n[8:14] for n in keep}
    assert {"202612", "202611", "202610"} <= months


def test_one_backup_is_always_kept_and_unrelated_names_are_ignored():
    assert br.keep_set(["beanlog-20261211T200000Z"]) == {"beanlog-20261211T200000Z"}
    assert br.keep_set(["FAILED-beanlog-20261211T200000Z", "notes.txt", "beanlog-bad"]) == set()


def test_never_deletes_when_nothing_verifies():
    names = [name(2026, 12, d) for d in range(1, 12)]
    keep, delete, bad = br.make_plan(names, lambda n: False)
    assert keep == set() and delete == set() and bad == set(names)


def test_unverified_candidates_are_left_alone_and_not_counted():
    names = [name(2026, 12, d) for d in range(1, 12)]
    newest = max(names)
    keep, delete, bad = br.make_plan(names, lambda n: n != newest)
    assert newest in bad and newest not in keep and newest not in delete
    assert max(n for n in names if n != newest) in keep


def test_prune_deletes_only_inside_root_and_only_matching_names(tmp_path):
    root = tmp_path / "sched"
    root.mkdir()
    names = [name(2026, 11, d) for d in range(1, 29)] + [name(2026, 12, d) for d in range(1, 12)]
    for n in names:
        (root / n).mkdir()
        (root / n / "SHA256SUMS").write_text("x")
    (root / "FAILED-beanlog-20261101T200000Z").mkdir()
    (root / "keepme.txt").write_text("x")
    outside = tmp_path / "manual" / name(2026, 10, 1)
    outside.mkdir(parents=True)
    assert br.main(["prune", str(root), "--now", "2026-12-12T01:00:00"]) == 0
    left = sorted(os.listdir(root))
    assert "FAILED-beanlog-20261101T200000Z" in left and "keepme.txt" in left
    assert max(names) in left and outside.exists()
    assert len([n for n in left if br.parse(n)]) < len(names)


def test_safe_delete_refuses_symlink_and_foreign_names(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    target = tmp_path / "precious"
    target.mkdir()
    (root / name(2026, 1, 1)).symlink_to(target)
    with pytest.raises(RuntimeError):
        br._safe_delete(str(root), name(2026, 1, 1))
    with pytest.raises(RuntimeError):
        br._safe_delete(str(root), "../precious")
    assert target.exists()
