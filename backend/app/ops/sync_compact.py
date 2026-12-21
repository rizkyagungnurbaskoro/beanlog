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

PostgreSQL only: every statement runs under ``statement_timeout`` and every lock wait under
``lock_timeout`` (default ``BEANLOG_DB_STATEMENT_TIMEOUT_MS`` / ``BEANLOG_DB_LOCK_TIMEOUT_MS``;
flags ``--statement-timeout-ms`` / ``--lock-timeout-ms``, accepted range 100-600000 ms, the same
bounds as those settings). They limit one statement and one lock wait, **not** the total runtime
and not connection establishment, so a run over many workspaces can take longer than either value.
A statement or lock wait that exceeds its limit fails the run (exit 2). The run is a single
transaction, so a failure rolls back everything it did: no tombstone is purged and no floor is
raised. Run it again later. SQLite has its own busy timeout and none of this applies.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

DEFAULT_DAYS = 180
_TIMEOUT_SQLSTATES = {"55P03", "57014"}  # lock_not_available, query_canceled (statement_timeout)


def timeout_bounds(field: str) -> tuple[int, int]:
    """The (minimum, maximum) in ms that the settings accept for ``db_lock_timeout_ms`` or
    ``db_statement_timeout_ms``, read from the settings model so the two cannot drift apart.
    The minimum also keeps 0 out: in PostgreSQL 0 means "wait forever"."""
    from app.core.config import Settings

    metadata = Settings.model_fields[field].metadata
    return next(m.ge for m in metadata if hasattr(m, "ge")), next(m.le for m in metadata if hasattr(m, "le"))


def _checked_timeout(field: str, label: str, value: int) -> int:
    low, high = timeout_bounds(field)
    if not low <= value <= high:
        raise ValueError(f"{label} must be between {low} and {high} ms, not {value}")
    return int(value)


def _pg_options(lock_timeout_ms: Optional[int] = None, statement_timeout_ms: Optional[int] = None) -> str:
    from app.core.config import get_settings

    settings = get_settings()
    lock_ms = _checked_timeout("db_lock_timeout_ms", "lock timeout",
                               settings.db_lock_timeout_ms if lock_timeout_ms is None else lock_timeout_ms)
    statement_ms = _checked_timeout("db_statement_timeout_ms", "statement timeout",
                                    settings.db_statement_timeout_ms if statement_timeout_ms is None else statement_timeout_ms)
    return f"-c TimeZone=UTC -c lock_timeout={lock_ms} -c statement_timeout={statement_ms}"


def _timeout_arg(field: str, label: str):
    def parse(raw: str) -> int:
        try:
            value = int(raw)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{label} must be a whole number of ms, not {raw!r}") from None
        try:
            return _checked_timeout(field, label, value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(str(exc)) from None

    return parse


def run(
    url: str,
    days: int = DEFAULT_DAYS,
    dry_run: bool = False,
    now: Optional[datetime] = None,
    *,
    lock_timeout_ms: Optional[int] = None,
    statement_timeout_ms: Optional[int] = None,
) -> dict:
    if days < 1:
        raise ValueError("retention must be at least one day")
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    pg = url.startswith("postgresql")
    engine = create_engine(
        url, poolclass=NullPool,
        **({"connect_args": {"options": _pg_options(lock_timeout_ms, statement_timeout_ms)}} if pg else {}),
    )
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
    low_lock, high_lock = timeout_bounds("db_lock_timeout_ms")
    low_stmt, high_stmt = timeout_bounds("db_statement_timeout_ms")
    p.add_argument("--lock-timeout-ms", type=_timeout_arg("db_lock_timeout_ms", "lock timeout"), default=None,
                   help=f"PostgreSQL only: longest wait for one lock, {low_lock}-{high_lock} ms "
                        f"(default BEANLOG_DB_LOCK_TIMEOUT_MS). Not a limit on the whole run.")
    p.add_argument("--statement-timeout-ms", type=_timeout_arg("db_statement_timeout_ms", "statement timeout"), default=None,
                   help=f"PostgreSQL only: longest time for one statement, {low_stmt}-{high_stmt} ms "
                        f"(default BEANLOG_DB_STATEMENT_TIMEOUT_MS). Not a limit on the whole run.")
    args = p.parse_args(argv)
    settings = get_settings()
    url = settings.resolved_database_url
    if url.startswith("postgresql"):
        url = settings.resolved_admin_database_url
    try:
        report = run(url, args.days, args.dry_run, lock_timeout_ms=args.lock_timeout_ms,
                     statement_timeout_ms=args.statement_timeout_ms)
    except OperationalError as exc:
        if getattr(getattr(exc, "orig", None), "sqlstate", None) in _TIMEOUT_SQLSTATES:
            print("sync_compact: gave up waiting for the database (lock or statement timeout); "
                  "nothing was purged. Run it again later.", file=sys.stderr)
            return 2
        raise
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
