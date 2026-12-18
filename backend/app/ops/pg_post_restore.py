"""After restoring a PostgreSQL backup: verify the schema and end every sign-in (Phase 7B).

A backup is a point in time. Sessions and refresh tokens revoked after it was taken
would come back to life with it, so a restore ends all of them: every session is
revoked (``operator``) with its token hashes cleared, refresh tokens are deleted and
login throttles reset. Accounts, passwords and data are untouched; everyone signs in
again.

Runs as the maintenance role (``BEANLOG_ADMIN_DATABASE_URL``)::

    python -m app.ops.pg_post_restore            # verify, revoke, print a JSON report
    python -m app.ops.pg_post_restore --check    # verify only (no changes)

Exit status 0 only when the schema is at this image's head with every required object.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Optional

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

COUNTED = ("workspace", "user_account", "coffee", "coffee_bag", "inventory_event", "brew_session", "tasting",
           "coffee_photo", "visit_photo")


class RestoreCheckFailed(Exception):
    pass


def run(admin_url: str, revoke: bool = True) -> dict:
    from app.ops import pg_roles, pg_schema
    from app.ops.schema import expected_head

    engine = create_engine(admin_url, poolclass=NullPool, connect_args={"options": "-c TimeZone=UTC"})
    try:
        with engine.begin() as conn:
            revision = pg_schema.read_revision(conn)
            if revision != expected_head():
                raise RestoreCheckFailed(f"restored schema is at {revision}, this image expects {expected_head()}")
            problems = pg_schema.missing_objects(conn)
            if problems:
                raise RestoreCheckFailed("restored schema is incomplete: " + ", ".join(problems[:5]))
            if not conn.execute(text("SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user")).scalar():
                raise RestoreCheckFailed("run as the maintenance role (BEANLOG_ADMIN_DATABASE_URL)")
            role_problems = pg_schema.runtime_role_problems(conn, role=pg_roles.APP)
            if role_problems:
                raise RestoreCheckFailed("runtime role: " + ", ".join(role_problems))
            report: dict = {"revision": revision,
                            "rows": {t: conn.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in COUNTED}}
            ledger = conn.execute(text("SELECT count(*) FROM (SELECT bag_id FROM inventory_event GROUP BY bag_id"
                                       " HAVING sum(delta_mg) < 0) n")).scalar()
            if ledger:
                raise RestoreCheckFailed(f"{ledger} bag(s) with a negative ledger balance")
            if revoke:
                report["sessions_revoked"] = conn.execute(text(
                    "UPDATE auth_session SET revoked_at = now(), revoke_reason = 'operator',"
                    " access_token_hash = NULL, previous_access_token_hash = NULL WHERE revoked_at IS NULL"
                )).rowcount
                conn.execute(text(
                    "UPDATE auth_session SET access_token_hash = NULL, previous_access_token_hash = NULL"
                    " WHERE access_token_hash IS NOT NULL OR previous_access_token_hash IS NOT NULL"))
                report["refresh_tokens_deleted"] = conn.execute(text("DELETE FROM auth_refresh_token")).rowcount
                report["attempts_deleted"] = conn.execute(text("DELETE FROM auth_login_attempt")).rowcount
                report["throttles_reset"] = conn.execute(text("DELETE FROM auth_throttle")).rowcount
                # Sync cursors issued after the backup must expire: a new epoch per workspace (7C).
                report["sync_epochs_rotated"] = conn.execute(text(
                    "UPDATE sync_workspace_state SET epoch = replace(gen_random_uuid()::text, '-', '')")).rowcount
                # An invite used after the backup was taken would be usable again: expire
                # every unused invite. Leave a minute of slack for a backwards clock step.
                report["invites_expired"] = conn.execute(text(
                    "UPDATE registration_invite SET expires_at = now() - interval '1 minute' "
                    "WHERE used_at IS NULL AND expires_at > now() - interval '1 minute'"
                )).rowcount
                # Same for recovery tokens: one spent after the backup must not come back.
                report["recovery_tokens_expired"] = conn.execute(text(
                    "UPDATE recovery_token SET expires_at = now() - interval '1 minute' "
                    "WHERE used_at IS NULL AND expires_at > now() - interval '1 minute'"
                )).rowcount
            else:
                report["live_sessions"] = conn.execute(
                    text("SELECT count(*) FROM auth_session WHERE revoked_at IS NULL")).scalar()
        return report
    finally:
        engine.dispose()


def main(argv: Optional[list[str]] = None) -> int:
    from app.core.config import ConfigError, get_settings

    p = argparse.ArgumentParser(prog="python -m app.ops.pg_post_restore", description=__doc__.split("\n\n")[0])
    p.add_argument("--check", action="store_true", help="verify only; revoke nothing")
    args = p.parse_args(argv)
    try:
        url = get_settings().resolved_admin_database_url
    except ConfigError as exc:
        print(f"pg_post_restore: {exc}", file=sys.stderr)
        return 2
    if url is None:
        print("pg_post_restore: set BEANLOG_ADMIN_DATABASE_URL (maintenance role)", file=sys.stderr)
        return 2
    try:
        report = run(url, revoke=not args.check)
    except RestoreCheckFailed as exc:
        print(f"pg_post_restore: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # never print the DSN
        print(f"pg_post_restore: failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
