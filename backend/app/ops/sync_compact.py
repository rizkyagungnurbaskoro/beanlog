"""Compact the sync change log: purge old tombstones (Phase 7C, docs/sync.md section 3.5).

Live entities keep exactly one change row each (the log is already compacted per
entity), so only tombstones accumulate. A tombstone older than the retention period is
deleted and the workspace's ``floor_rev`` is raised to the highest purged revision: an
cursor below the floor (incremental, or a bootstrap continuation) could have missed a
deletion, so it expires (410 ``cursor_expired``) and that device bootstraps again from
the start. Only the first bootstrap page omits tombstones.

    python -m app.ops.sync_compact                 # default retention (180 days)
    python -m app.ops.sync_compact --days 365 --dry-run

SQLite: uses ``BEANLOG_DATABASE_URL``. PostgreSQL: runs as the maintenance role
(``BEANLOG_ADMIN_DATABASE_URL``: BYPASSRLS, DELETE on sync_change, UPDATE on
sync_workspace_state only).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

DEFAULT_DAYS = 180


def run(url: str, days: int = DEFAULT_DAYS, dry_run: bool = False, now: Optional[datetime] = None) -> dict:
    if days < 1:
        raise ValueError("retention must be at least one day")
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    pg = url.startswith("postgresql")
    engine = create_engine(url, poolclass=NullPool, **({"connect_args": {"options": "-c TimeZone=UTC"}} if pg else {}))
    bound = cutoff if pg else cutoff.replace(tzinfo=None).isoformat(sep=" ")
    report: dict = {"retention_days": days, "cutoff": cutoff.isoformat(), "dry_run": dry_run, "workspaces": {}}
    try:
        with engine.begin() as conn:
            rows = conn.execute(text(
                "SELECT workspace_id, count(*), max(rev) FROM sync_change WHERE deleted = :d AND changed_at < :c"
                " GROUP BY workspace_id"), {"d": 1, "c": bound}).all()
            for ws, n, top in rows:
                report["workspaces"][str(ws)] = {"tombstones_purged": n, "floor_rev": top}
                if dry_run:
                    continue
                # Lock the counter row first: the same order every writer uses, so no change of this
                # workspace can commit in between with a revision below the new floor.
                conn.execute(text("UPDATE sync_workspace_state SET floor_rev = CASE WHEN floor_rev < :f THEN :f"
                                  " ELSE floor_rev END WHERE workspace_id = :w"), {"f": top, "w": ws})
                conn.execute(text("DELETE FROM sync_change WHERE workspace_id = :w AND deleted = :d AND rev <= :f"
                                  " AND changed_at < :c"), {"w": ws, "d": 1, "f": top, "c": bound})
    finally:
        engine.dispose()
    return report


def main(argv: Optional[list[str]] = None) -> int:
    from app.core.config import get_settings

    p = argparse.ArgumentParser(prog="python -m app.ops.sync_compact", description=__doc__.split("\n\n")[0])
    p.add_argument("--days", type=int, default=DEFAULT_DAYS)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)
    settings = get_settings()
    url = settings.resolved_database_url
    if url.startswith("postgresql"):
        url = settings.resolved_admin_database_url
    print(json.dumps(run(url, args.days, args.dry_run), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
