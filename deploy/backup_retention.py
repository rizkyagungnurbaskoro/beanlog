#!/usr/bin/env python3
"""Backup schedule and retention for BeanLog Core scheduled backups.

    backup_retention.py due   ROOT                      exit 0 if a backup is due, 1 if not
    backup_retention.py plan  ROOT [--verify CMD] [--image IMG]    show keep/delete (changes nothing)
    backup_retention.py prune ROOT [--verify CMD] [--image IMG]    delete what the plan says

Schedule: one backup per day at 03:00 Asia/Jakarta. A backup is *due* when no backup directory
exists that is newer than the most recent 03:00 Jakarta, so a Mac that slept or was off at 03:00
backs up as soon as it is awake (the launchd job checks every 15 minutes). The Mac's own time zone
does not matter.

Retention (union of three buckets, by Jakarta calendar): the newest backup of each of the last 7
days that have one, of the last 4 ISO weeks, of the last 3 months. Only directories named
``beanlog-YYYYMMDDTHHMMSSZ`` are ever considered; anything else (manual backups elsewhere,
``FAILED-*``) is never touched. A candidate that fails ``--verify`` is neither counted as kept nor
deleted (it is reported). The newest verified backup is always kept, and nothing is deleted unless
at least one verified backup remains.
"""
import argparse
import datetime as dt
import os
import re
import shutil
import subprocess
import sys
from typing import Callable, Iterable, List, Optional, Set, Tuple
from zoneinfo import ZoneInfo

TZ = ZoneInfo(os.environ.get("BEANLOG_RETENTION_TZ", "Asia/Jakarta"))
NAME = re.compile(r"^beanlog-(\d{8}T\d{6})Z$")
DAILY, WEEKLY, MONTHLY = 7, 4, 3
DUE_HOUR = 3


def parse(name: str) -> Optional[dt.datetime]:
    m = NAME.match(name)
    if not m:
        return None
    return dt.datetime.strptime(m.group(1), "%Y%m%dT%H%M%S").replace(tzinfo=dt.timezone.utc)


def latest_boundary(now: dt.datetime) -> dt.datetime:
    """The most recent 03:00 Jakarta that is not after ``now`` (returned in UTC)."""
    local = now.astimezone(TZ)
    b = local.replace(hour=DUE_HOUR, minute=0, second=0, microsecond=0)
    if b > local:
        b -= dt.timedelta(days=1)
    return b.astimezone(dt.timezone.utc)


def is_due(names: Iterable[str], now: dt.datetime) -> bool:
    boundary = latest_boundary(now)
    return not any((t := parse(n)) is not None and t >= boundary for n in names)


def keep_set(names: Iterable[str]) -> Set[str]:
    stamps = sorted(((parse(n), n) for n in names if parse(n)), reverse=True)
    if not stamps:
        return set()
    keep = {stamps[0][1]}

    def bucket(key: Callable[[dt.datetime], tuple], limit: int) -> None:
        seen = []
        for t, n in stamps:  # newest first: the first of each bucket is its newest
            k = key(t.astimezone(TZ))
            if k in seen:
                continue
            if len(seen) >= limit:
                break
            seen.append(k)
            keep.add(n)

    bucket(lambda t: (t.year, t.month, t.day), DAILY)
    bucket(lambda t: t.isocalendar()[:2], WEEKLY)
    bucket(lambda t: (t.year, t.month), MONTHLY)
    return keep


def make_plan(names: List[str], verified: Callable[[str], bool]) -> Tuple[Set[str], Set[str], Set[str]]:
    good = []
    bad: Set[str] = set()
    for n in sorted(x for x in names if parse(x)):
        if verified(n):
            good.append(n)
        else:
            bad.add(n)
    keep = keep_set(good)
    delete = set(good) - keep
    if not keep:  # never delete the last verified recoverable backup
        delete = set()
    return keep, delete, bad


def _verifier(cmd: Optional[str], image: Optional[str], root: str) -> Callable[[str], bool]:
    def check(name: str) -> bool:
        path = os.path.join(root, name)
        if cmd is None:
            return os.path.isfile(os.path.join(path, "SHA256SUMS"))
        args = [cmd, path] + ([image] if image else [])
        return subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    return check


def _safe_delete(root: str, name: str) -> None:
    path = os.path.join(root, name)
    real_root = os.path.realpath(root)
    if not NAME.match(name) or os.path.islink(path) or os.path.dirname(os.path.realpath(path)) != real_root:
        raise RuntimeError(f"refusing to delete {path}")
    shutil.rmtree(path)


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("action", choices=["due", "plan", "prune"])
    p.add_argument("root")
    p.add_argument("--verify", help="command run as: CMD BACKUP_DIR [IMAGE]; exit 0 = verified")
    p.add_argument("--image")
    p.add_argument("--now", help="ISO UTC time (tests)")
    a = p.parse_args(argv)
    now = dt.datetime.fromisoformat(a.now).replace(tzinfo=dt.timezone.utc) if a.now else dt.datetime.now(dt.timezone.utc)
    names = [n for n in os.listdir(a.root) if os.path.isdir(os.path.join(a.root, n))] if os.path.isdir(a.root) else []
    if a.action == "due":
        valid = [n for n in names if os.path.isfile(os.path.join(a.root, n, "SHA256SUMS"))]
        return 0 if is_due(valid, now) else 1
    keep, delete, bad = make_plan(names, _verifier(a.verify, a.image, a.root))
    for n in sorted(keep):
        print(f"keep {n}")
    for n in sorted(bad):
        print(f"UNVERIFIED (left alone) {n}")
    for n in sorted(delete):
        print(f"delete {n}")
        if a.action == "prune":
            _safe_delete(a.root, n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
