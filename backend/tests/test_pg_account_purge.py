"""The PostgreSQL account purge function (migration e5a91c7d4b02): what it may do, and what it must not allow."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from app.core.config import get_settings
from app.db.session import WORKSPACE_LOCK_NS
from app.ops import account_portability as portability
from tests import dbraw
from tests.account_helpers import populate
from tests.auth_helpers import authed_client
from tests.conftest import next_pg_name, use_pg_database
from tests.test_photos import png, upload

pytestmark = pytest.mark.postgresql_only

PURGE = "SELECT public.beanlog_purge_account()"
OPERATOR = "SELECT public.beanlog_operator_purge(?, ?)"


def _ids(email: str) -> tuple[int, int]:
    return dbraw.read(
        "SELECT u.id, m.workspace_id FROM workspace_membership m JOIN user_account u ON u.id = m.user_id"
        " WHERE u.email_normalized = ?", (email.lower(),))[0]


def test_purge_list_covers_every_workspace_owned_table():
    """A new workspace-owned table must be added to the purge function, or this fails."""
    import importlib.util
    from pathlib import Path

    path = next((Path(__file__).resolve().parents[1] / "alembic_postgresql" / "versions").glob("e5a91c7d4b02_*.py"))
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
        with pytest.raises(psycopg.errors.NoDataFound, match="account_not_found"):
            with psycopg.connect(dbraw._pg_dsn(get_settings().resolved_admin_database_url)) as con:
                con.execute("SELECT public.beanlog_operator_purge(%s,%s)", (user_a, ws_b))
        assert dbraw.read("SELECT count(*) FROM user_account")[0][0] == 2


def test_the_function_is_security_definer_and_not_public(migrated_db):
    row = dbraw.read(
        "SELECT p.prosecdef, p.proconfig::text FROM pg_proc p WHERE p.proname = 'beanlog_purge_account'")[0]
    assert row[0] is True and "search_path" in row[1]
    privileges = dbraw.read(
        "SELECT has_function_privilege('public', 'beanlog_purge_account()', 'EXECUTE')")[0][0]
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


def _assert_intact(uid: int, ws: int) -> None:
    assert dbraw.read(
        "SELECT user_id FROM workspace_membership WHERE workspace_id=? AND role='owner'", (ws,)
    ) == [(uid,)]
    assert dbraw.read("SELECT count(*) FROM auth_event WHERE event_type='account_deleted'") == [(0,)]


def test_unbound_runtime_cannot_purge_even_a_matching_pair(api):
    uid, ws = _ids(api.account_email)
    with pytest.raises(psycopg.errors.NoDataFound, match="account_not_found"):
        with dbraw.connect(None) as con:
            con.execute(PURGE)
    _assert_intact(uid, ws)


@pytest.mark.parametrize("forge", [False, True])
def test_runtime_cannot_purge_another_owner_and_workspace(api, forge):
    _, mine = _ids(api.account_email)
    with authed_client() as victim:
        uid, ws = _ids(victim.account_email)
        populate(victim, "foreign")
        with pytest.raises(psycopg.errors.NoDataFound, match="account_not_found"):
            with dbraw.connect(mine) as con:
                assert con.execute("SELECT public.bl_bound()").fetchone() == (mine,)
                con.execute("SELECT set_config('beanlog.workspace_id', ?, true)", (str(ws),))
                if forge:
                    sid = dbraw.read("SELECT id FROM auth_session WHERE user_id=?", (uid,))[0][0]
                    con.execute("SELECT set_config('beanlog.session_id', ?, true)", (str(sid),))
                    con.execute("SET LOCAL beanlog.purging='on'")
                con.execute(PURGE)
        _assert_intact(uid, ws)
        assert victim.get("/api/v1/coffees").json()["total"] == 2


@pytest.mark.parametrize("invalid", [None, -1, 9223372036854775807])
def test_missing_or_invalid_workspace_is_refused(api, invalid):
    uid, ws = _ids(api.account_email)
    with pytest.raises(psycopg.errors.NoDataFound, match="account_not_found"):
        with dbraw.connect(ws) as con:
            con.execute("SELECT set_config('beanlog.workspace_id', ?, true)", (str(invalid) if invalid else "",))
            con.execute(PURGE)
    _assert_intact(uid, ws)


def test_bound_workspace_cannot_be_purged_with_a_foreign_user_id(api):
    uid, ws = _ids(api.account_email)
    with authed_client() as other:
        foreign, _ = _ids(other.account_email)
        sid = dbraw.read("SELECT id FROM auth_session WHERE user_id=?", (foreign,))[0][0]
        with pytest.raises(psycopg.errors.NoDataFound, match="account_not_found"):
            with dbraw.connect(ws) as con:
                con.execute("SELECT set_config('beanlog.session_id', ?, true)", (str(sid),))
                con.execute(PURGE)
    _assert_intact(uid, ws)


def test_owner_context_is_not_operator_authority(api):
    uid, ws = _ids(api.account_email)
    with pytest.raises(psycopg.errors.NoDataFound, match="account_not_found"):
        with psycopg.connect(dbraw._pg_dsn(get_settings().resolved_migration_database_url)) as con:
            con.execute("SELECT set_config('beanlog.workspace_id', %s, true)", (str(ws),))
            assert con.execute("SELECT public.beanlog_current_workspace()").fetchone() == (ws,)
            con.execute(PURGE)
    _assert_intact(uid, ws)


@pytest.mark.parametrize("invalidate", ["logout", "access_expiry", "session_expiry", "rotation"])
def test_purge_rechecks_previously_valid_proof(api, invalidate):
    uid, ws = _ids(api.account_email)
    with pytest.raises(psycopg.errors.NoDataFound, match="account_not_found"):
        with dbraw.connect(ws) as con:
            assert con.execute("SELECT public.bl_bound()").fetchone() == (ws,)
            if invalidate == "logout":
                assert api.post("/api/v1/auth/logout").status_code == 204
            elif invalidate == "rotation":
                assert api.post("/api/v1/auth/refresh").status_code == 200
            else:
                column = "access_expires_at" if invalidate == "access_expiry" else "expires_at"
                with psycopg.connect(dbraw._pg_dsn(get_settings().resolved_admin_database_url)) as admin:
                    admin.execute(f"UPDATE auth_session SET {column}=now()-interval '1 minute' WHERE user_id=%s", (uid,))
            con.execute(PURGE)
    _assert_intact(uid, ws)


def test_purge_cannot_replay_a_proof_from_an_earlier_transaction(api):
    uid, ws = _ids(api.account_email)
    with dbraw.connect(ws) as con:
        sid, proof = con.execute(
            "SELECT current_setting('beanlog.session_id'), current_setting('beanlog.proof')"
        ).fetchone()
    with pytest.raises(psycopg.errors.NoDataFound, match="account_not_found"):
        with dbraw.connect(None) as con:
            con.execute("SELECT set_config('beanlog.workspace_id', ?, true)", (str(ws),))
            con.execute("SELECT set_config('beanlog.session_id', ?, true)", (sid,))
            con.execute("SELECT set_config('beanlog.proof', ?, true)", (proof,))
            con.execute(PURGE)
    _assert_intact(uid, ws)


def test_runtime_and_operator_have_separate_entry_points(api):
    rows = dbraw.read("""
        SELECT proname, pg_get_userbyid(proowner), prosecdef, proconfig,
          has_function_privilege('public',oid,'EXECUTE'),
          has_function_privilege('beanlog_app',oid,'EXECUTE'),
          has_function_privilege('beanlog_maint',oid,'EXECUTE'),
          has_function_privilege('beanlog_owner',oid,'EXECUTE')
        FROM pg_proc WHERE pronamespace='public'::regnamespace
          AND proname IN ('beanlog_operator_purge','beanlog_purge_account') ORDER BY proname
    """)
    assert rows == [
        ("beanlog_operator_purge", "beanlog_owner", True, ["search_path=pg_catalog, public, pg_temp"],
         False, False, True, True),
        ("beanlog_purge_account", "beanlog_owner", True, ["search_path=pg_catalog, public, pg_temp"],
         False, True, False, True),
    ]
    with authed_client() as other:
        _, mine = _ids(api.account_email)
        uid, ws = _ids(other.account_email)
        with pytest.raises(psycopg.errors.UndefinedFunction):
            with dbraw.connect(mine) as con:
                con.execute("SELECT public.beanlog_purge_account(?,?)", (uid, ws))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with dbraw.connect(mine) as con:
                con.execute(OPERATOR, (uid, ws))
        _assert_intact(uid, ws)


def test_preflight_refuses_even_an_overload_and_owner_cannot_inherit_a_forged_context(api):
    from app.db.session import get_engine
    from app.ops import pg_schema

    _, ws = _ids(api.account_email)
    with psycopg.connect(dbraw._pg_dsn(get_settings().resolved_migration_database_url)) as owner:
        owner.execute("""
            CREATE FUNCTION public.beanlog_purge_account(integer) RETURNS bigint
            LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp
            AS 'SELECT public.beanlog_current_workspace()'
        """)
        owner.execute("GRANT EXECUTE ON FUNCTION public.beanlog_purge_account(integer) TO beanlog_app")
    with dbraw.connect(None) as con:
        con.execute("SELECT set_config('beanlog.workspace_id', ?, true)", (str(ws),))
        assert con.execute("SELECT public.beanlog_purge_account(1)").fetchone() == (None,)
    with get_engine().connect() as conn:
        assert "unexpected runtime definer beanlog_purge_account(integer)" in pg_schema.missing_objects(conn)


@pytest.mark.serial
def test_revocation_while_purge_waits_for_a_writer_aborts_deletion(api):
    from tests.test_pg_concurrency import DEADLINE_S, wait_for_waiters

    uid, ws = _ids(api.account_email)
    populate(api, "waiting")

    def purge():
        with dbraw.connect(ws) as con:
            con.execute(PURGE)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with dbraw.connect(ws) as writer:
            writer.execute("SELECT pg_advisory_xact_lock(?, ?)", (WORKSPACE_LOCK_NS, ws))
            future = pool.submit(purge)
            wait_for_waiters(1)
            assert api.post("/api/v1/auth/logout").status_code == 204
            assert not future.done()
        with pytest.raises(psycopg.errors.NoDataFound, match="account_not_found"):
            future.result(timeout=DEADLINE_S)
    _assert_intact(uid, ws)
    assert dbraw.read("SELECT count(*) FROM coffee WHERE workspace_id=?", (ws,)) == [(2,)]


def test_rollback_restores_the_complete_account_and_session(api):
    uid, ws = _ids(api.account_email)
    populate(api, "rollback")
    with pytest.raises(RuntimeError, match="abort purge"):
        with dbraw.connect(ws) as con:
            result = con.execute(PURGE).fetchone()[0]
            assert result["rows"]["coffee"] == 2 and len(result["photo_keys"]) == 1
            assert con.execute("SELECT public.bl_bound()").fetchone() == (None,)
            raise RuntimeError("abort purge")
    _assert_intact(uid, ws)
    assert api.get("/api/v1/coffees").json()["total"] == 2


def test_upgrade_protects_existing_accounts_and_preserves_live_sessions(pg_cluster, monkeypatch):
    from fastapi.testclient import TestClient

    from app.db.session import get_session_factory, reset_db_state
    from app.identity import postgresql
    from app.main import app
    from tests.auth_helpers import CSRF, PASSWORD, access_by_workspace, new_account

    name = next_pg_name()
    pg_cluster.create_database(name)
    try:
        pg_cluster.migrate(name, "d8f2a6c4b901")
        use_pg_database(monkeypatch, pg_cluster, name)
        # Sign in through the previous revision's real one-step function.
        email = new_account()
        _, ws = _ids(email)
        with get_session_factory()() as db:
            proof = postgresql.candidate(db, email, PASSWORD)
            issued = postgresql.issue(db, email=email, proof=proof, client="web")
            assert issued is not None
            db.commit()
        monkeypatch.setitem(access_by_workspace, ws, issued.access_token)
        with TestClient(app, headers=CSRF, cookies={"beanlog_at": issued.access_token}) as client:
            # No photo yet: the app's photo table is newer than this revision's.
            coffee = populate(client, "upgrade", photo=False).coffee
            reset_db_state()
            pg_cluster.migrate(name)
            assert upload(client, coffee["id"], png()).status_code == 201  # the session still writes
            with pytest.raises(psycopg.errors.NoDataFound, match="account_not_found"):
                with dbraw.connect(None) as con:
                    con.execute(PURGE)
            assert client.get("/api/v1/coffees").json()["total"] == 2
            with dbraw.connect(ws) as con:
                result = con.execute(PURGE).fetchone()[0]
                assert result["rows"]["coffee"] == 2 and len(result["photo_keys"]) == 1
            assert client.get("/api/v1/auth/session").status_code == 401
    finally:
        reset_db_state()
        pg_cluster.drop_database(name)
