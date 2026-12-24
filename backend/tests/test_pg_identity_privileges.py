"""DB-3/4. Use the real runtime login and bypass every HTTP and ORM guard."""

import uuid

import psycopg
import pytest

from app.core.config import get_settings
from app.identity import passwords, tokens
from tests import dbraw
from tests.auth_helpers import PASSWORD, authed_client
from tests.helpers import make_coffee

pytestmark = pytest.mark.postgresql_only

SECRETS = [
    ("auth_login_attempt", "digest"),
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
            'bl_lock_workspace', 'bl_budget', 'bl_login_attempt',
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


@pytest.mark.parametrize("signature", ["scratch.extra()", "public.bl_login(text)"])
def test_preflight_refuses_other_schemas_and_identity_overloads(migrated_db, pg_cluster, signature):
    from sqlalchemy.engine import make_url
    from app.db.session import get_engine
    from app.ops import pg_schema

    database = make_url(get_settings().resolved_database_url).database
    url = make_url(pg_cluster.admin_url).set(database=database).render_as_string(hide_password=False)
    with psycopg.connect(dbraw._pg_dsn(url)) as admin:
        if signature.startswith("scratch"):
            admin.execute("CREATE SCHEMA scratch")
            admin.execute("GRANT USAGE ON SCHEMA scratch TO beanlog_app")
        else:
            admin.execute("GRANT CREATE ON SCHEMA public TO beanlog_identity")
            admin.execute("SET LOCAL ROLE beanlog_identity")
        admin.execute(f"""CREATE FUNCTION {signature} RETURNS integer LANGUAGE sql SECURITY DEFINER
                          SET search_path=pg_catalog,pg_temp AS 'SELECT 1'""")
        admin.execute(f"REVOKE EXECUTE ON FUNCTION {signature} FROM PUBLIC")
        admin.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO beanlog_app")
        admin.execute("RESET ROLE")
        admin.execute("REVOKE CREATE ON SCHEMA public FROM beanlog_identity")
    with get_engine().connect() as conn:
        assert f"unexpected runtime definer {signature.removeprefix('public.')}" in pg_schema.missing_objects(conn)


def test_identity_sequences_are_private(migrated_db):
    with runtime() as con:
        for table in ("workspace", "workspace_membership", "user_account", "auth_session",
                      "auth_refresh_token", "recovery_token", "registration_invite", "auth_event", "auth_login_attempt"):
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
        _reserve(con, other, candidate)
        assert con.execute("SELECT public.bl_password(%s,%s,%s)",
                           (other.cookies["beanlog_at"], candidate, candidate)).fetchone() == (False,)
        _reserve(con, other, candidate)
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


def _reserve(con, api, value):
    retry = con.execute("SELECT public.bl_login_attempt(%s,%s)",
                        (api.account_email, tokens.digest(value))).fetchone()[0]
    con.commit()
    return retry


def _verify(con, api, entry, value):
    if entry == "login":
        return _login(con, api, value)
    return con.execute("SELECT public.bl_password(%s,%s,NULL)",
                       (api.cookies["beanlog_at"], value)).fetchone()[0]


@pytest.mark.parametrize("entry", ["login", "password"])
@pytest.mark.parametrize("rollback", [False, True])
def test_database_enforces_shared_lockout_even_for_correct_candidate(api, entry, rollback):
    uid, = dbraw.read("SELECT id FROM user_account")[0]
    before, = dbraw.read("SELECT max(id) FROM auth_event")[0]
    with runtime() as con:
        proof = _candidate(con, api)
        for i in range(5):
            value = f"wrong-{i}"
            assert _reserve(con, api, value) is None
            assert _verify(con, api, entry, value) is (False if entry == "password" else None)
            if rollback:
                con.rollback()
            else:
                con.commit()
        assert _reserve(con, api, proof) > 0
        assert _login(con, api, proof) is None
        assert _verify(con, api, "password", proof) is None
    assert dbraw.read("SELECT failures, locked_until>now() FROM auth_throttle WHERE scope='login_account'") == [(5, True)]
    assert dbraw.read("SELECT count(*) FROM auth_session") == [(1,)]
    assert dbraw.read("SELECT count(*) FROM auth_login_attempt") == [(5 if rollback else 0,)]
    # The refused sixth charge emits nothing. Rolling back verification can
    # undo the outcome event, but all five reservations must remain auditable.
    assert dbraw.read("SELECT user_id, session_id FROM auth_event "
                      "WHERE id > ? AND event_type='login_attempt_reserved'", (before,)) == [(uid, None)] * 5


def test_unknown_login_reservation_audits_no_identifier(migrated_db):
    with runtime() as con:
        con.execute("SELECT public.bl_login_attempt(%s,%s)",
                    ("unknown@example.test", tokens.digest("guess")))
        con.rollback()
        assert dbraw.read("SELECT count(*) FROM auth_event") == [(0,)]
        con.execute("SELECT public.bl_login_attempt(%s,%s)",
                    ("unknown@example.test", tokens.digest("guess")))
    assert dbraw.read("SELECT event_type, user_id, session_id FROM auth_event") == [
        ("login_attempt_reserved", None, None)
    ]


@pytest.mark.parametrize("entry", ["login", "password"])
def test_single_statement_without_commit_has_no_credential_result(api, entry):
    with runtime() as con:
        proof = _candidate(con, api)
        con.commit()
        con.autocommit = True
        # Both single statements finish normally with the same empty result.
        assert _verify(con, api, entry, "wrong") is None
        assert _verify(con, api, entry, proof) is None
    assert dbraw.read("SELECT count(*) FROM auth_session") == [(1,)]


@pytest.mark.parametrize("entry", ["login", "password"])
def test_attempt_must_commit_before_verification(api, entry):
    with runtime() as con:
        proof = _candidate(con, api)
        con.execute("SELECT public.bl_login_attempt(%s,%s)", (api.account_email, tokens.digest(proof)))
        assert _verify(con, api, entry, proof) is None
        con.rollback()
        assert _verify(con, api, entry, proof) is None
        assert _reserve(con, api, proof) is None
        assert _verify(con, api, entry, proof)
        con.commit()
        assert _verify(con, api, entry, proof) is None
    assert dbraw.read("SELECT count(*) FROM auth_login_attempt") == [(0,)]


@pytest.mark.parametrize("entry", ["login", "password"])
def test_attempt_matches_account_digest_and_expiry(api, entry):
    with authed_client() as other, runtime() as con:
        proof = _candidate(con, api)
        assert _reserve(con, other, proof) is None
        assert _verify(con, api, entry, proof) is None
        assert _reserve(con, api, "different") is None
        assert _verify(con, api, entry, proof) is None
        assert _reserve(con, api, proof) is None
        with psycopg.connect(dbraw._pg_dsn(get_settings().resolved_migration_database_url)) as owner:
            assert owner.execute("""UPDATE auth_login_attempt SET expires_at=now()-interval '1 second'
                                    WHERE expires_at BETWEEN now() + interval '50 seconds'
                                                         AND now() + interval '61 seconds'""").rowcount == 3
        assert _verify(con, api, entry, proof) is None
    assert dbraw.read("SELECT count(*) FROM auth_session") == [(2,)]


@pytest.mark.parametrize("entry", ["login", "password"])
def test_fifth_attempt_can_succeed_and_reauth_refunds_only_itself(api, entry):
    with runtime() as con:
        proof = _candidate(con, api)
        for i in range(4):
            assert _reserve(con, api, f"wrong-{i}") is None
            assert _login(con, api, f"wrong-{i}") is None
        assert _reserve(con, api, proof) is None
        assert _verify(con, api, entry, proof)
    remaining = dbraw.read("SELECT failures, locked_until FROM auth_throttle WHERE scope='login_account'")
    assert remaining == ([(4, None)] if entry == "password" else [])


def test_concurrent_logins_cannot_share_one_reservation(api):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from tests.test_pg_concurrency import DEADLINE_S

    with runtime() as con:
        proof = _candidate(con, api)
        assert _reserve(con, api, proof) is None
    ready = Barrier(2, timeout=DEADLINE_S)

    def verify(_):
        with runtime() as conn:
            ready.wait()
            return _login(conn, api, proof) is not None

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(verify, range(2))) == [False, True]
    assert dbraw.read("SELECT count(*) FROM auth_session") == [(2,)]


def test_attempt_cleanup_is_bounded_and_skips_live_rows(api):
    with psycopg.connect(dbraw._pg_dsn(get_settings().resolved_migration_database_url)) as owner:
        owner.execute("""INSERT INTO auth_login_attempt(key_hash,digest,xid,expires_at)
                         SELECT 'old','old',pg_current_xact_id(),now()-interval '1 minute'
                         FROM generate_series(1,65)""")
    with runtime() as con:
        proof = _candidate(con, api)
        _reserve(con, api, proof)
        assert dbraw.read("SELECT count(*) FROM auth_login_attempt WHERE expires_at < now()") == [(1,)]
        _reserve(con, api, "other")
        assert dbraw.read("SELECT count(*) FROM auth_login_attempt WHERE expires_at < now()") == [(0,)]
        assert _login(con, api, proof)


def test_bound_runtime_cannot_erase_reauthentication_charges(api):
    with runtime() as con:
        _reserve(con, api, "wrong")
        con.execute("SELECT public.bl_bind(%s)", (api.cookies["beanlog_at"],))
        with pytest.raises(psycopg.errors.InsufficientPrivilege), con.transaction():
            con.execute("DELETE FROM auth_throttle")
        con.execute("SELECT public.beanlog_purge_account()")
    assert dbraw.read("SELECT count(*) FROM auth_throttle WHERE scope='login_account'") == [(0,)]
    assert dbraw.read("SELECT count(*) FROM auth_login_attempt") == [(0,)]


def test_success_audits_rehash_and_preserves_client_budget(api):
    with runtime() as con:
        con.execute("SELECT public.bl_budget('login_client',repeat('a',64),true)")
        proof = _candidate(con, api)
        _reserve(con, api, proof)
        assert _login(con, api, proof, passwords.hash_password(PASSWORD))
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


def test_database_enforces_assistant_budget_limit(migrated_db):
    with runtime() as con:
        assert [con.execute("SELECT public.bl_budget('assistant_explain',repeat('b',64),true,2)")
                .fetchone()[0] for _ in range(3)] == [None, None, 901]


@pytest.mark.parametrize(("requested", "allowed"), [
    (0, 1), (-7, 1), (None, 12), (1000, 1000), (5000, 1000), (2147483647, 1000),
])
def test_database_clamps_assistant_budget_limit(migrated_db, requested, allowed):
    key = tokens.digest(uuid.uuid4().hex)
    with runtime() as con:
        results = [
            con.execute("SELECT public.bl_budget('assistant_explain',%s,true,%s)", (key, requested)).fetchone()[0]
            for _ in range(allowed + 1)
        ]
    assert results == [None] * allowed + [901]


def test_database_rejects_unknown_budget_and_keeps_scopes_independent(migrated_db):
    key = tokens.digest(uuid.uuid4().hex)
    with runtime() as con:
        with pytest.raises(psycopg.errors.RaiseException, match="unknown budget"), con.transaction():
            con.execute("SELECT public.bl_budget('unknown_scope',%s,true,3)", (key,))

        assert [con.execute("SELECT public.bl_budget('assistant_explain',%s,true,1)", (key,)).fetchone()[0]
                for _ in range(2)] == [None, 901]
        login_results = [con.execute("SELECT public.bl_budget('login_account',%s,true)", (key,)).fetchone()[0]
                         for _ in range(6)]
        assert login_results[:5] == [None] * 5
        assert isinstance(login_results[5], int) and login_results[5] > 0
        assert [con.execute("SELECT public.bl_budget('export_account',%s,true,2147483647)", (key,)).fetchone()[0]
                for _ in range(4)] == [None, None, None, 901]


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
def test_login_attempt_waits_for_account_before_locking_throttle(api):
    from concurrent.futures import ThreadPoolExecutor
    import time
    from tests.test_pg_concurrency import DEADLINE_S

    key = tokens.digest(api.account_email)
    with runtime() as budget:
        assert budget.execute("SELECT public.bl_budget('login_account',%s,true)", (key,)).fetchone() == (None,)
        budget.commit()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with psycopg.connect(dbraw._pg_dsn(get_settings().resolved_migration_database_url)) as holder, runtime() as reserve:
            holder.execute("SELECT id FROM user_account WHERE email_normalized=%s FOR UPDATE",
                           (api.account_email,)).fetchone()
            future = pool.submit(
                lambda: reserve.execute("SELECT public.bl_login_attempt(%s,%s)",
                                        (api.account_email, tokens.digest("wrong"))).fetchone()[0]
            )
            deadline = time.monotonic() + DEADLINE_S
            while not holder.execute("SELECT pg_backend_pid()=ANY(pg_blocking_pids(%s))",
                                      (reserve.info.backend_pid,)).fetchone()[0]:
                assert time.monotonic() < deadline and not future.done()
                time.sleep(0.005)
            assert holder.execute("UPDATE auth_throttle SET failures=failures "
                                  "WHERE scope='login_account' AND key_hash=%s", (key,)).rowcount == 1
            holder.commit()
            assert future.result(timeout=DEADLINE_S) is None
            reserve.commit()

    assert dbraw.read("SELECT failures FROM auth_throttle WHERE scope='login_account' AND key_hash=?",
                      (key,)) == [(2,)]


@pytest.mark.serial
@pytest.mark.parametrize("operation", ["password", "purge"])
def test_password_waiting_on_account_does_not_hold_session_lock(api, operation):
    from concurrent.futures import ThreadPoolExecutor
    import time
    from tests.test_pg_concurrency import DEADLINE_S

    with runtime() as con, ThreadPoolExecutor(max_workers=1) as pool:
        if operation == "password":
            args = (api.cookies["beanlog_at"], _candidate(con, api), passwords.hash_password(PASSWORD))
            _reserve(con, api, args[1])
            sql = "SELECT public.bl_password(%s,%s,%s)"
        else:
            con.execute("SELECT public.bl_bind(%s)", (api.cookies["beanlog_at"],))
            sql, args = "SELECT public.beanlog_purge_account()", ()
        with psycopg.connect(dbraw._pg_dsn(get_settings().resolved_admin_database_url)) as admin:
            admin.execute("SELECT id FROM user_account FOR UPDATE")
            future = pool.submit(con.execute, sql, args)
            deadline = time.monotonic() + DEADLINE_S
            while not admin.execute("SELECT pg_backend_pid()=ANY(pg_blocking_pids(%s))",
                                    (con.info.backend_pid,)).fetchone()[0]:
                assert time.monotonic() < deadline and not future.done()
                time.sleep(0.005)
            assert not future.done()
            assert admin.execute("SELECT id FROM auth_session FOR UPDATE NOWAIT").fetchone()
        result = future.result(timeout=DEADLINE_S).fetchone()[0]
        if operation == "password":
            assert result is True
        else:
            assert "rows" in result and con.execute("SELECT public.bl_bound()").fetchone() == (None,)


def test_refresh_during_export_returns_401_instead_of_a_partial_document(api, monkeypatch):
    from app.ops import account_portability
    from tests.auth_helpers import same_session_client

    make_coffee(api, "visible")
    iter_rows = account_portability.iter_rows
    rotated = []

    def rotate_after_data_read(db, table, workspace_id):
        yield from iter_rows(db, table, workspace_id)
        if table.name == "coffee":
            with same_session_client() as other:
                assert other.post("/api/v1/auth/refresh").status_code == 200
            rotated.append(True)

    monkeypatch.setattr(account_portability, "iter_rows", rotate_after_data_read)
    response = api.get("/api/v1/account/export")
    assert rotated and response.status_code == 401 and response.json()["code"] == "session_invalid"
    assert "tables" not in response.json()
