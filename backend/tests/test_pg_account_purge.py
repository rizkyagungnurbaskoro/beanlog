"""The PostgreSQL account purge function (migration b3e8a5c1d7f9): what it may do, and what it must not allow."""

from __future__ import annotations

import pytest

from app.ops import account_portability as portability
from tests import dbraw
from tests.account_helpers import populate
from tests.auth_helpers import authed_client

pytestmark = pytest.mark.postgresql_only


def _ids(email: str) -> tuple[int, int]:
    return dbraw.read(
        "SELECT u.id, m.workspace_id FROM workspace_membership m JOIN user_account u ON u.id = m.user_id"
        " WHERE u.email_normalized = ?", (email.lower(),))[0]


def test_purge_list_covers_every_workspace_owned_table():
    """A new workspace-owned table must be added to the purge function, or this fails."""
    import importlib.util
    from pathlib import Path

    path = next((Path(__file__).resolve().parents[1] / "alembic_postgresql" / "versions").glob("c9f4a7d2e6b1_*.py"))
    spec = importlib.util.spec_from_file_location("purge_revision", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    PURGE_ORDER = module.PURGE_ORDER

    owned = {r[0] for r in dbraw.read(
        "SELECT c.table_name FROM information_schema.columns c JOIN information_schema.tables t"
        " ON t.table_name = c.table_name AND t.table_schema = c.table_schema AND t.table_type = 'BASE TABLE'"
        " WHERE c.table_schema = 'public' AND c.column_name = 'workspace_id'")}
    assert owned - {"workspace_membership", "auth_session"} == set(PURGE_ORDER)
    assert owned - {"workspace_membership", "auth_session"} == {t.name for t in portability._owned_tables()}


def test_a_runtime_session_cannot_switch_the_delete_guards_off_itself(migrated_db):
    with authed_client() as a:
        populate(a, "pg1")
        _, ws = _ids(a.account_email)
        for table in ("brew_session", "inventory_event", "coffee_bag", "workspace"):
            with pytest.raises(Exception, match="permission denied|undeletable|immutable|workspace_undeletable"):
                with dbraw.connect(ws) as con:
                    con.execute("SELECT set_config('beanlog.purging', 'on', true)")
                    con.execute(f"DELETE FROM {table}" + (" WHERE id = ?" if table == "workspace" else ""),
                                (ws,) if table == "workspace" else ())
        assert dbraw.read("SELECT count(*) FROM brew_session WHERE workspace_id = ?", (ws,))[0][0] >= 1


def test_the_function_refuses_a_user_who_does_not_own_the_workspace(migrated_db):
    with authed_client() as a, authed_client() as b:
        user_a, ws_a = _ids(a.account_email)
        _, ws_b = _ids(b.account_email)
        with pytest.raises(Exception, match="account_not_found"):
            with dbraw.connect(None) as con:
                con.execute("SELECT beanlog_purge_account(?, ?)", (user_a, ws_b))
        assert dbraw.read("SELECT count(*) FROM user_account")[0][0] == 2


def test_the_function_is_security_definer_and_not_public(migrated_db):
    row = dbraw.read(
        "SELECT p.prosecdef, p.proconfig::text FROM pg_proc p WHERE p.proname = 'beanlog_purge_account'")[0]
    assert row[0] is True and "search_path" in row[1]
    privileges = dbraw.read(
        "SELECT has_function_privilege('public', 'beanlog_purge_account(bigint,bigint)', 'EXECUTE')")[0][0]
    assert privileges is False


def test_operator_cli_deletes_on_postgresql(migrated_db):
    from app.db.session import get_admin_session_factory
    from app.identity import admin

    with authed_client() as a, authed_client() as b:
        populate(a, "pg2")
        populate(b, "pg3")
        _, ws_a = _ids(a.account_email)
        _, ws_b = _ids(b.account_email)
        before_b = dbraw.read("SELECT count(*) FROM brew_session WHERE workspace_id = ?", (ws_b,))[0][0]
        db = get_admin_session_factory()()
        try:
            dry = portability.delete_account(db, a.account_email, confirm_email=a.account_email, dry_run=True)
            assert dry.dry_run and dry.rows["coffee"] == 2
        finally:
            db.close()
        assert admin.main(["delete-account", "--email", a.account_email, "--confirm-email", a.account_email]) == 0
        assert dbraw.read("SELECT count(*) FROM coffee WHERE workspace_id = ?", (ws_a,))[0][0] == 0
        assert dbraw.read("SELECT count(*) FROM brew_session WHERE workspace_id = ?", (ws_b,))[0][0] == before_b
