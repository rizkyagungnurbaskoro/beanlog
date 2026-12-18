"""After a PostgreSQL restore (app.ops.pg_post_restore). The pg_dump / pg_restore round
trip itself is exercised against the disposable cluster's own client tools and recorded
in docs/postgresql.md (the test host has no PostgreSQL client)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import app
from app.ops import pg_post_restore
from app.ops.pg_post_restore import RestoreCheckFailed
from tests import dbraw
from tests.auth_helpers import CSRF, login, new_account
from tests.helpers import make_coffee

pytestmark = pytest.mark.postgresql_only


def test_backup_omits_login_attempt_data_and_records_zero_count():
    script = (Path(__file__).resolve().parents[2] / "deploy/beta/backup.sh").read_text()

    assert "--exclude-table-data=public.auth_login_attempt" in script
    assert "then format('select %L, 0', table_name)" in script


def test_post_restore_ends_every_sign_in_and_keeps_data(api):
    make_coffee(api)
    email = new_account()
    with TestClient(app, headers=CSRF) as other:
        login(other, email)
        assert other.get("/api/v1/coffees").status_code == 200
        with dbraw.connect(None) as runtime:
            runtime.execute("SELECT public.bl_login_attempt(?, repeat('a',64))", (email,))
        check = pg_post_restore.run(get_settings().resolved_admin_database_url, revoke=False)
        assert dbraw.read("SELECT count(*) FROM auth_login_attempt") == [(1,)]
        assert check["live_sessions"] == 2 and check["rows"]["coffee"] == 1
        report = pg_post_restore.run(get_settings().resolved_admin_database_url)
        assert report["attempts_deleted"] == 1
        assert dbraw.read("SELECT count(*) FROM auth_login_attempt") == [(0,)]
        assert report["sessions_revoked"] == 2 and report["refresh_tokens_deleted"] >= 2
        assert report["sync_epochs_rotated"] >= 1  # every device cursor expires (Phase 7C)
        assert other.get("/api/v1/coffees").status_code == 401
    assert api.get("/api/v1/coffees").status_code == 401
    assert dbraw.read("SELECT count(*) FROM auth_session WHERE revoked_at IS NULL OR access_token_hash IS NOT NULL") == [(0,)]
    with TestClient(app, headers=CSRF) as again:
        login(again, email)  # accounts and passwords are untouched
        assert again.get("/api/v1/coffees").status_code == 200
    assert dbraw.read("SELECT count(*) FROM coffee") == [(1,)]


def test_post_restore_needs_the_maintenance_role(api):
    with pytest.raises(RestoreCheckFailed, match="maintenance role"):
        pg_post_restore.run(get_settings().resolved_migration_database_url)


def test_post_restore_refuses_an_incomplete_schema(api):
    con = dbraw.raw(role="owner")
    con.execute("DROP TRIGGER trg_inventory_event_insert ON inventory_event")
    con.commit()
    con.close()
    with pytest.raises(RestoreCheckFailed, match="trg_inventory_event_insert"):
        pg_post_restore.run(get_settings().resolved_admin_database_url)


def test_cli(api, capsys):
    assert pg_post_restore.main(["--check"]) == 0
    assert '"live_sessions": 1' in capsys.readouterr().out


def test_post_restore_expires_unused_invites(api):
    """An invite consumed after the backup was taken is unused again in the restored copy:
    every unused invite is expired, so none can be replayed."""
    from app.db.session import get_admin_session_factory
    from app.identity import service

    db = get_admin_session_factory()()
    try:
        service.create_invite(db)
        service.issue_recovery(db, api.account_email)
    finally:
        db.close()
    report = pg_post_restore.run(get_settings().resolved_admin_database_url)
    assert report["invites_expired"] == 1
    assert report["recovery_tokens_expired"] == 1
    for table in ("registration_invite", "recovery_token"):
        # Still expired if the database clock steps back a fraction of a second.
        assert dbraw.read(f"SELECT expires_at <= now() - interval '59 seconds' FROM {table} WHERE used_at IS NULL") == [(True,)]


@pytest.mark.serial  # GRANTs a role membership cluster-wide for the duration of the test
def test_post_restore_refuses_a_privileged_runtime_role(api, pg_cluster):
    """A restore into a cluster where the runtime role can SET ROLE to a BYPASSRLS role."""
    import psycopg

    admin = psycopg.connect(dbraw._pg_dsn(pg_cluster.admin_url), autocommit=True)
    try:
        admin.execute("GRANT beanlog_maint TO beanlog_app")
        with pytest.raises(RestoreCheckFailed, match="runtime role"):
            pg_post_restore.run(get_settings().resolved_admin_database_url)
    finally:
        admin.execute("REVOKE beanlog_maint FROM beanlog_app")
        admin.close()
