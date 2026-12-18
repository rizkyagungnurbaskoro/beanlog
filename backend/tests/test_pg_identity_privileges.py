"""DB-3/4. Use the real runtime login and bypass every HTTP and ORM guard."""

import uuid

import psycopg
import pytest

from app.core.config import get_settings
from app.identity import passwords
from tests import dbraw
from tests.auth_helpers import PASSWORD, authed_client
from tests.helpers import make_coffee

pytestmark = pytest.mark.postgresql_only

SECRETS = [
    ("user_account", "password_hash"),
    ("auth_session", "access_token_hash"),
    ("auth_session", "previous_access_token_hash"),
    ("auth_refresh_token", "token_hash"),
    ("recovery_token", "token_hash"),
    ("registration_invite", "code_hash"),
]


def runtime():
    return psycopg.connect(dbraw._pg_dsn(get_settings().resolved_database_url))


@pytest.mark.parametrize("table,column", SECRETS)
def test_secret_column_denied(migrated_db, table, column):
    with runtime() as con:
        for sql in (
            f"SELECT {column} FROM public.{table} LIMIT 0",
            f"UPDATE public.{table} SET {column}='x' WHERE false",
            f"INSERT INTO public.{table} ({column}) SELECT 'x' WHERE false",
            f"DELETE FROM public.{table} WHERE false",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), con.transaction():
                con.execute(sql)


@pytest.mark.parametrize("sql", [
    "INSERT INTO public.auth_session DEFAULT VALUES",
    "INSERT INTO public.workspace_membership DEFAULT VALUES",
    "UPDATE public.workspace_membership SET user_id=1",
    "UPDATE public.auth_session SET revoked_at=NULL",
    "UPDATE public.auth_refresh_token SET used_at=NULL",
    "UPDATE public.recovery_token SET used_at=NULL",
    "UPDATE public.registration_invite SET used_at=NULL",
    "SET ROLE beanlog_identity",
    "SELECT public.bl_reset(1, 'x', NULL)",
])
def test_no_direct_identity_mutation(migrated_db, sql):
    with runtime() as con, pytest.raises(psycopg.errors.InsufficientPrivilege):
        con.execute(sql)


def test_function_boundary(migrated_db):
    with runtime() as con:
        assert con.execute("""
            SELECT rolcanlogin, rolsuper, rolbypassrls, rolcreaterole,
                   has_schema_privilege(oid,'public','CREATE')
            FROM pg_roles WHERE rolname='beanlog_identity'
        """).fetchone() == (False,) * 5
        rows = con.execute("""
            SELECT proname, pg_get_userbyid(proowner), prosecdef, proconfig,
                   has_function_privilege('public',oid,'EXECUTE'),
                   has_function_privilege('beanlog_maint',oid,'EXECUTE'),
                   has_function_privilege(current_user,oid,'EXECUTE')
            FROM pg_proc WHERE pronamespace='public'::regnamespace AND left(proname,3)='bl_'
        """).fetchall()
        assert {r[0] for r in rows if r[-1]} == {
            'bl_bind', 'bl_bound', 'bl_principal', 'bl_password', 'bl_login', 'bl_refresh',
            'bl_sessions', 'bl_revoke', 'bl_register', 'bl_recover', 'bl_challenge',
            'bl_lock_workspace', 'bl_budget', 'bl_own_budget',
        }
        for name, owner, definer, config, public, maint, _ in rows:
            assert owner == "beanlog_identity" and definer and not public and not maint, name
            assert config == ["search_path=pg_catalog, pg_temp"], name


@pytest.mark.parametrize("damage,name", [
    ("GRANT EXECUTE ON FUNCTION public.bl_reset TO beanlog_app", "bl_reset"),
    ("GRANT EXECUTE ON FUNCTION public.bl_login TO PUBLIC", "bl_login"),
    ("REVOKE EXECUTE ON FUNCTION public.bl_bind FROM beanlog_app", "bl_bind"),
])
def test_preflight_refuses_unsafe_grants(migrated_db, damage, name):
    from app.db.session import get_engine
    from app.ops import pg_schema

    with psycopg.connect(dbraw._pg_dsn(get_settings().resolved_migration_database_url)) as owner:
        owner.execute("SET LOCAL ROLE beanlog_identity")
        owner.execute(damage)
    with get_engine().connect() as conn:
        problems = pg_schema.missing_objects(conn)
        assert f"unsafe identity function {name}" in problems
        if name == "bl_reset":
            assert any(p.startswith("unexpected runtime definer bl_reset(") for p in problems)


def test_identity_sequences_are_private(migrated_db):
    with runtime() as con:
        for table in ("workspace", "workspace_membership", "user_account", "auth_session",
                      "auth_refresh_token", "recovery_token", "registration_invite", "auth_event"):
            assert con.execute("""
                SELECT has_sequence_privilege(current_user, pg_get_serial_sequence(%s, 'id'), 'USAGE')
            """, (table,)).fetchone() == (False,), table


def test_bad_redemption_inputs_leave_existing_account_untouched(api):
    from app.db.session import get_admin_session_factory
    from app.identity import service, tokens

    with get_admin_session_factory()() as operator:
        invite = service.create_invite(operator, email="bound@example.test")
        recovery = service.issue_recovery(operator, api.account_email)
    with runtime() as con:
        phc = passwords.hash_password("someone else's passphrase")
        assert con.execute("""
            SELECT public.bl_register(%s,'other@example.test','other@example.test',NULL,
                                      %s,gen_random_uuid(),gen_random_uuid())
        """, (invite, phc)).fetchone() == ("invalid",)
        for forged in (tokens.digest(recovery), invite, str(1)):
            assert con.execute("SELECT public.bl_recover(%s,%s)", (forged, phc)).fetchone() == (None,)
    assert api.get("/api/v1/auth/session").status_code == 200
    assert dbraw.read("SELECT count(*) FROM user_account") == [(1,)]


def test_forged_context_and_transaction_replay(api):
    make_coffee(api, "mine")
    with authed_client() as other:
        make_coffee(other, "theirs")
    with runtime() as con:
        con.execute("SET LOCAL beanlog.workspace_id='2'")
        assert con.execute("SELECT name FROM coffee").fetchall() == []
        assert con.execute("SELECT public.bl_bind(%s)", (api.cookies["beanlog_at"],)).fetchone() == (1,)
        assert con.execute("SELECT name FROM coffee").fetchall() == [("mine",)]
        proof, sid = con.execute("SELECT current_setting('beanlog.proof'), current_setting('beanlog.session_id')").fetchone()
        con.execute("SET LOCAL beanlog.workspace_id='2'")
        for statement in ("SELECT name FROM coffee", "UPDATE coffee SET name='stolen'"):
            with pytest.raises(psycopg.Error, match="session_invalid"), con.transaction():
                con.execute(statement)
        con.commit()
        con.execute("SET LOCAL beanlog.workspace_id='1'")
        con.execute("SELECT set_config('beanlog.proof',%s,true),set_config('beanlog.session_id',%s,true)", (proof, sid))
        with pytest.raises(psycopg.Error, match="session_invalid"):
            con.execute("SELECT name FROM coffee")
    assert dbraw.read("SELECT count(*) FROM coffee WHERE name='stolen'") == [(0,)]


def test_password_proof_cannot_be_redirected_or_forged(api):
    with authed_client() as other, runtime() as con:
        challenge = con.execute("SELECT public.bl_challenge(%s)", (api.account_email,)).fetchone()[0]
        assert challenge.count("$") == 4  # no encoded digest
        candidate = passwords.derive_candidate(challenge, PASSWORD)
        assert con.execute("SELECT public.bl_password(%s,%s,%s)",
                           (other.cookies["beanlog_at"], candidate, candidate)).fetchone() == (False,)
        assert con.execute("""
            SELECT public.bl_login(%s,%s,NULL,'client','web',NULL,gen_random_uuid(),'fake','child',900,900,900)
        """, (other.account_email, candidate)).fetchone() == (None,)
        victim = other.get("/api/v1/auth/session").json()["session"]["public_id"]
        assert con.execute("SELECT public.bl_revoke(%s,'device_revoked',%s)",
                           (api.cookies["beanlog_at"], uuid.UUID(victim))).fetchone() == (False,)
        assert other.get("/api/v1/auth/session").status_code == 200


def test_revocation_invalidates_bound_context_and_refresh(api):
    access, refresh = api.cookies["beanlog_at"], api.cookies["beanlog_rt"]
    with runtime() as con:
        assert con.execute("SELECT public.bl_bind(%s)", (access,)).fetchone() == (1,)
        assert api.post("/api/v1/auth/logout").status_code == 204
        assert con.execute("SELECT public.bl_bound()").fetchone() == (None,)
        assert con.execute("SELECT public.bl_refresh(%s,'x','y',900,900)", (refresh,)).fetchone() == (None,)
        assert con.execute("SELECT public.bl_bind(%s)", (access,)).fetchone() == (None,)


def test_upgrade_preserves_existing_verifier(pg_cluster):
    name = "beanlog_t_identity_" + uuid.uuid4().hex[:10]
    pg_cluster.create_database(name)
    try:
        pg_cluster.migrate(name, "c9f4a7d2e6b1")
        verifier = passwords.hash_password(PASSWORD)
        dsn = dbraw._pg_dsn(pg_cluster.url("beanlog_app", name))
        with psycopg.connect(dsn) as con:
            con.execute("""INSERT INTO user_account(public_id,email,email_normalized,password_hash,
                password_changed_at,created_at,updated_at)
                VALUES(gen_random_uuid(),'old@example.test','old@example.test',%s,now(),now(),now())""", (verifier,))
        pg_cluster.migrate(name)
        with psycopg.connect(dsn) as con:
            challenge = con.execute("SELECT public.bl_challenge('old@example.test')").fetchone()[0]
            assert passwords.derive_candidate(challenge, PASSWORD) == verifier
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                con.execute("SELECT password_hash FROM user_account")
    finally:
        pg_cluster.drop_database(name)


def _candidate(con, api):
    salt = con.execute("SELECT public.bl_challenge(%s)", (api.account_email,)).fetchone()[0]
    proof = passwords.derive_candidate(salt, PASSWORD)
    assert proof is not None
    return proof


def _login(con, api, candidate, rehash=None):
    return con.execute("""
        SELECT public.bl_login(%s,%s,%s,repeat('a',64),'web',NULL,gen_random_uuid(),
                               gen_random_uuid()::text,gen_random_uuid()::text,900,900,900)
    """, (api.account_email, candidate, rehash)).fetchone()[0]


@pytest.mark.parametrize("entry", ["login", "password"])
def test_database_enforces_shared_lockout_even_for_correct_candidate(api, entry):
    with runtime() as con:
        proof = _candidate(con, api)

        def password(value):
            return con.execute("SELECT public.bl_password(%s,%s,NULL)",
                               (api.cookies["beanlog_at"], value)).fetchone()[0]

        for i in range(6):
            if entry == "login":
                assert _login(con, api, "wrong") is None
            else:
                assert password("wrong") is (False if i < 5 else None)
        assert _login(con, api, proof) is None
        assert password(proof) is None
    assert dbraw.read("SELECT failures, locked_until>now() FROM auth_throttle WHERE scope='login_account'") == [(5, True)]
    assert dbraw.read("SELECT count(*) FROM auth_session") == [(1,)]


def test_success_audits_rehash_and_preserves_client_budget(api):
    with runtime() as con:
        con.execute("SELECT public.bl_budget('login_client',repeat('a',64),true)")
        assert _login(con, api, _candidate(con, api), passwords.hash_password(PASSWORD))
    assert dbraw.read("SELECT failures FROM auth_throttle WHERE key_hash=repeat('a',64)") == [(1,)]
    assert dbraw.read("SELECT count(*) FROM auth_event WHERE event_type='password_rehashed' AND user_id IS NOT NULL") == [(1,)]


@pytest.mark.parametrize("value", ["$argon2id$short", "$argon2id$v=16$m=19456,t=2,p=1$" + "a"*22 + "$" + "a"*43])
def test_challenge_rejects_malformed_or_legacy_verifiers(api, value):
    with psycopg.connect(dbraw._pg_dsn(get_settings().resolved_admin_database_url)) as admin:
        admin.execute("UPDATE user_account SET password_hash=%s", (value,))
    with runtime() as con:
        assert con.execute("SELECT public.bl_challenge(%s)", (api.account_email,)).fetchone() == (None,)


@pytest.mark.parametrize("requested", [-1, 2147483647, None])
def test_database_pins_export_limit(migrated_db, requested):
    with runtime() as con:
        assert [con.execute("SELECT public.bl_budget('export_account',repeat('a',64),true,%s)",
                            (requested,)).fetchone()[0] for _ in range(4)] == [None, None, None, 901]


def test_refresh_during_read_fails_loudly(api):
    make_coffee(api, "visible")
    with runtime() as con:
        con.execute("SELECT public.bl_bind(%s)", (api.cookies["beanlog_at"],))
        assert con.execute("SELECT name FROM coffee").fetchall() == [("visible",)]
        assert api.post("/api/v1/auth/refresh").status_code == 200
        with pytest.raises(psycopg.Error, match="session_invalid") as err:
            con.execute("SELECT name FROM coffee")
        assert err.value.sqlstate == "PBL01"
    assert api.get("/api/v1/coffees").json()["total"] == 1


@pytest.mark.serial
def test_password_waiting_on_account_does_not_hold_session_lock(api):
    from concurrent.futures import ThreadPoolExecutor
    import time
    from tests.test_pg_concurrency import DEADLINE_S

    with runtime() as con, ThreadPoolExecutor(max_workers=1) as pool:
        args = (api.cookies["beanlog_at"], _candidate(con, api), passwords.hash_password(PASSWORD))
        with psycopg.connect(dbraw._pg_dsn(get_settings().resolved_admin_database_url)) as admin:
            admin.execute("SELECT id FROM user_account FOR UPDATE")
            future = pool.submit(con.execute, "SELECT public.bl_password(%s,%s,%s)", args)
            deadline = time.monotonic() + DEADLINE_S
            while not admin.execute("SELECT pg_backend_pid()=ANY(pg_blocking_pids(%s))",
                                    (con.info.backend_pid,)).fetchone()[0]:
                assert time.monotonic() < deadline and not future.done()
                time.sleep(0.005)
            assert not future.done()
            assert admin.execute("SELECT id FROM auth_session FOR UPDATE NOWAIT").fetchone()
        assert future.result(timeout=DEADLINE_S).fetchone() == (True,)


def test_refresh_during_export_returns_401_instead_of_a_partial_document(api, monkeypatch):
    from app.ops import account_portability
    from tests.auth_helpers import same_session_client

    make_coffee(api, "visible")
    collect = account_portability.collect_export

    def rotate_after_data_read(db, workspace_id):
        result = collect(db, workspace_id)
        assert result[0]["coffee"]
        with same_session_client() as other:
            assert other.post("/api/v1/auth/refresh").status_code == 200
        return result

    monkeypatch.setattr(account_portability, "collect_export", rotate_after_data_read)
    response = api.get("/api/v1/account/export")
    assert response.status_code == 401 and response.json()["code"] == "session_invalid"
    assert "tables" not in response.json()
