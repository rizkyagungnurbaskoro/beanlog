"""PostgreSQL roles and row-level security, tested at the database level (Phase 7B).

The application's own authorisation (session -> membership -> workspace-scoped ORM
criteria) is tested by the API suites on both backends. These tests bypass the
application entirely and show that the database refuses cross-workspace access by
itself: RLS is defence in depth, not the only line.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select, text

from app.core.config import get_settings
from app.db.ownership import WorkspaceContextError, bind_workspace
from app.db.session import get_session_factory, reset_db_state
from app.library.models import Coffee
from app.ops import pg_schema
from tests import dbraw
from tests.auth_helpers import access_by_workspace, authed_client, bind_authenticated, workspace_id_of
from tests.helpers import make_coffee
from tests.inv_helpers import mk_bag

pytestmark = pytest.mark.postgresql_only

RLS_VIOLATION = "row-level security policy"
DENIED = "permission denied|must be owner"
# Identity policies are separate from the workspace-owned product tables.
IDENTITY = {"auth_throttle", "workspace", "user_account", "auth_event", "recovery_token",
            "registration_invite", "workspace_membership", "auth_session", "auth_refresh_token"}
IDENTITY_WITH_WORKSPACE = {"workspace_membership", "auth_session"}


@pytest.fixture
def two(api):
    """Workspace 1 (the ``api`` client) and a second account's workspace, both with data."""
    mine = make_coffee(api, "Mine")
    mk_bag(api, mine["id"])
    with authed_client() as other:
        theirs = make_coffee(other, "Theirs")
        mk_bag(other, theirs["id"])
        ws2 = workspace_id_of(other.account_email)
    return {"mine": mine["id"], "theirs": theirs["id"], "ws2": ws2}


def _pg(role="app", workspace=None):
    """A raw psycopg connection; ``workspace`` None means no context at all."""
    import psycopg

    s = get_settings()
    url = {"app": s.resolved_database_url, "owner": s.resolved_migration_database_url,
           "maint": s.resolved_admin_database_url}[role]
    con = psycopg.connect(dbraw._pg_dsn(url))
    if workspace is not None:
        con.execute("SELECT set_config('beanlog.workspace_id', %s, true)", (str(workspace),))
    if role == "app" and workspace in access_by_workspace:
        assert con.execute("SELECT public.bl_bind(%s)", (access_by_workspace[workspace],)).fetchone() == (workspace,)
    return con


# --- roles ----------------------------------------------------------------------------------


def test_role_attributes(api):
    con = _pg("owner")
    try:
        rows = {r[0]: r[1:] for r in con.execute(
            "SELECT rolname, rolsuper, rolbypassrls, rolinherit, rolcreaterole, rolcreatedb FROM pg_roles"
            " WHERE rolname IN ('beanlog_owner','beanlog_app','beanlog_maint')")}
        assert rows["beanlog_app"] == (False, False, False, False, False)
        assert rows["beanlog_owner"] == (False, False, False, False, False)
        assert rows["beanlog_maint"] == (False, True, False, False, False)  # BYPASSRLS, read-mostly
        members = con.execute("SELECT r.rolname, pg_get_userbyid(m.member) FROM pg_auth_members m "
                              "JOIN pg_roles r ON r.oid = m.roleid WHERE r.rolname LIKE 'beanlog_%'").fetchall()
        assert members == [("beanlog_identity", "beanlog_owner")]
        owners = {r[0] for r in con.execute(
            "SELECT DISTINCT pg_get_userbyid(relowner) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
            " WHERE n.nspname = 'public'")}
        assert owners == {"beanlog_owner"}
    finally:
        con.close()


def test_runtime_role_passes_the_preflight_checks(api):
    con = _pg("app")
    try:
        from sqlalchemy import create_engine
        from sqlalchemy.pool import NullPool

        eng = create_engine(get_settings().resolved_database_url, poolclass=NullPool)
        with eng.connect() as c:
            assert pg_schema.runtime_role_problems(c) == []
            assert pg_schema.missing_objects(c) == []
        eng.dispose()
    finally:
        con.close()


@pytest.mark.parametrize("sql", [
    "CREATE TABLE evil (id int)",
    "ALTER TABLE coffee DISABLE TRIGGER USER",
    "ALTER TABLE coffee NO FORCE ROW LEVEL SECURITY",
    "ALTER TABLE coffee DISABLE ROW LEVEL SECURITY",
    "DROP POLICY workspace_isolation ON coffee",
    "TRUNCATE coffee CASCADE",
    "UPDATE inventory_event SET reason = 'x'",
    "DELETE FROM inventory_event",
    "DELETE FROM idempotency_key",
    "UPDATE idempotency_key SET status_code = 200",
    "DELETE FROM user_account",
    "SET ROLE beanlog_owner",
    "SET ROLE beanlog_maint",
    "SELECT setval('coffee_id_seq', 1)",
    "CREATE FUNCTION evil() RETURNS int LANGUAGE sql AS 'SELECT 1'",
])
def test_runtime_role_cannot(api, sql):
    import psycopg

    con = _pg("app", workspace=1)
    try:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            con.execute(sql)
    finally:
        con.close()


@pytest.mark.parametrize("sql", [
    "INSERT INTO roaster (workspace_id, public_id, name, is_favorite, created_at, updated_at)"
    " VALUES (1, gen_random_uuid(), 'x', FALSE, now(), now())",
    "UPDATE coffee SET name = 'x'",
    "DELETE FROM tasting",
])
def test_maintenance_role_cannot_write_domain_data(api, sql):
    import psycopg

    con = _pg("maint")
    try:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            con.execute(sql)
    finally:
        con.close()


# --- policies -----------------------------------------------------------------------------


def test_every_workspace_table_is_under_forced_rls_with_both_clauses(api):
    con = _pg("owner")
    try:
        with_ws = {r[0] for r in con.execute(
            "SELECT table_name FROM information_schema.columns WHERE table_schema='public' AND column_name='workspace_id'")}
        assert with_ws - set(pg_schema.WORKSPACE_TABLES) == IDENTITY_WITH_WORKSPACE
        flags = {r[0]: (r[1], r[2]) for r in con.execute(
            "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relkind='r'")}
        for table in set(pg_schema.WORKSPACE_TABLES) | IDENTITY:
            assert flags[table] == (True, True), table
        policies = {
            (table, name): (cmd, mode, roles, qual, check)
            for table, name, cmd, mode, roles, qual, check in con.execute(
                "SELECT tablename, policyname, cmd, permissive, roles, qual, with_check"
                " FROM pg_policies WHERE schemaname='public'")
        }
        ws = "(workspace_id = ( SELECT beanlog_current_workspace() AS beanlog_current_workspace))"
        expected = {
            (t, "workspace_isolation"): ("ALL", "PERMISSIVE", ["public"], ws, ws)
            for t in pg_schema.WORKSPACE_TABLES
        }
        expected.update({
            (t, "identity_internal"): ("ALL", "PERMISSIVE", ["beanlog_identity", "beanlog_owner"], "true", "true")
            for t in IDENTITY
        })
        expected["workspace", "own_workspace"] = ("SELECT", "PERMISSIVE", ["beanlog_app"], ws.replace("workspace_id", "id"), None)
        expected["auth_throttle", "own_login"] = (
            "ALL", "PERMISSIVE", ["beanlog_app"],
            "((scope = 'login_account'::text) AND (key_hash = bl_own_budget()))", "false",
        )
        assert policies == expected
    finally:
        con.close()


@pytest.mark.parametrize("context", [None, "", "2147483647"])
def test_no_or_foreign_context_sees_nothing(two, context):
    con = _pg("app", workspace=context)
    try:
        for t in pg_schema.WORKSPACE_TABLES:
            assert con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0, t
    finally:
        con.close()
    owner = _pg("owner", workspace=1)  # the rows are really there
    try:
        assert owner.execute("SELECT count(*) FROM coffee").fetchone()[0] == 1
    finally:
        owner.close()


def test_malformed_context_fails_closed_with_an_error(two):
    import psycopg

    con = _pg("app", workspace=1)
    con.execute("SET LOCAL beanlog.workspace_id='1 OR true'")
    try:
        with pytest.raises(psycopg.errors.InvalidTextRepresentation):
            con.execute("SELECT count(*) FROM coffee")
    finally:
        con.close()


def test_each_workspace_sees_only_its_own_rows(two):
    for ws, name in ((1, "Mine"), (two["ws2"], "Theirs")):
        con = _pg("app", workspace=ws)
        try:
            assert [r[0] for r in con.execute("SELECT name FROM coffee")] == [name]
            assert con.execute("SELECT count(DISTINCT workspace_id) FROM inventory_event").fetchone()[0] == 1
        finally:
            con.close()


def test_writes_outside_the_context_are_refused(two):
    import psycopg

    con = _pg("app", workspace=1)
    try:
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match=RLS_VIOLATION):
            con.execute("INSERT INTO roaster (workspace_id, public_id, name, is_favorite, created_at, updated_at)"
                        " VALUES (%s, gen_random_uuid(), 'x', FALSE, now(), now())", (two["ws2"],))
        con.rollback()
        con.execute("SELECT public.bl_bind(%s)", (access_by_workspace[1],))
        assert con.execute("UPDATE coffee SET name='hijack' WHERE id=%s", (two["theirs"],)).rowcount == 0
        assert con.execute("DELETE FROM coffee WHERE id=%s", (two["theirs"],)).rowcount == 0
    finally:
        con.close()
    con = _pg("app")  # no context: even its "own" workspace is not writable
    try:
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match=RLS_VIOLATION):
            con.execute("INSERT INTO roaster (workspace_id, public_id, name, is_favorite, created_at, updated_at)"
                        " VALUES (1, gen_random_uuid(), 'x', FALSE, now(), now())")
    finally:
        con.close()


def test_references_cannot_cross_workspaces_even_though_fk_checks_bypass_rls(two):
    """A bag in workspace 2 pointing at workspace 1's coffee id: the composite foreign key
    (workspace_id, coffee_id) -> coffee (workspace_id, id) has no matching parent."""
    import psycopg

    con = _pg("app", workspace=two["ws2"])
    try:
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            con.execute("INSERT INTO coffee_bag (workspace_id, public_id, coffee_id, purchased_weight_mg, created_at, updated_at)"
                        " VALUES (%s, gen_random_uuid(), %s, 1000, now(), now())", (two["ws2"], two["mine"]))
    finally:
        con.close()


def test_idempotency_keys_are_scoped_by_rls(two):
    con = _pg("app", workspace=1)
    try:
        con.execute("INSERT INTO idempotency_key (workspace_id, key, operation, request_hash, status_code, response_json,"
                    " created_at) VALUES (1, 'shared-key', 'op', %s, 200, '{}', now())", ("0" * 64,))
        con.commit()
    finally:
        con.close()
    con = _pg("app", workspace=two["ws2"])
    try:
        assert con.execute("SELECT count(*) FROM idempotency_key WHERE key='shared-key'").fetchone()[0] == 0
        con.execute("INSERT INTO idempotency_key (workspace_id, key, operation, request_hash, status_code, response_json,"
                    " created_at) VALUES (%s, 'shared-key', 'op', %s, 200, '{}', now())", (two["ws2"], "1" * 64))
        con.commit()  # the same key in another workspace is a different record
    finally:
        con.close()


def test_blind_cupping_rows_are_isolated(api):
    r = api.post("/api/v1/cupping", json={"title": "Blind", "blind": True})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    assert api.post(f"/api/v1/cupping/{sid}/samples", json={"coffee_label": "secret lot"}).status_code == 201
    with authed_client() as other:
        ws2 = workspace_id_of(other.account_email)
    con = _pg("app", workspace=ws2)
    try:
        assert con.execute("SELECT count(*) FROM tasting WHERE coffee_label='secret lot'").fetchone()[0] == 0
        assert con.execute("SELECT count(*) FROM cupping_session").fetchone()[0] == 0
    finally:
        con.close()


def test_row_security_off_is_refused_not_honoured(two):
    import psycopg

    con = _pg("app", workspace=1)
    try:
        con.execute("SET row_security = off")
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match="row-level security"):
            con.execute("SELECT count(*) FROM coffee")
    finally:
        con.close()


# --- the application's connections ------------------------------------------------------


@pytest.fixture
def one_connection(api, monkeypatch):
    """The app's own pool, forced down to a single connection so every session reuses it."""
    monkeypatch.setenv("BEANLOG_DB_POOL_SIZE", "1")
    monkeypatch.setenv("BEANLOG_DB_MAX_OVERFLOW", "0")
    get_settings.cache_clear()
    reset_db_state()
    yield get_session_factory()
    reset_db_state()


def _ctx(db) -> tuple:
    return db.execute(text("SELECT pg_backend_pid(), current_setting('beanlog.workspace_id', true)")).one()


def test_workspace_context_never_survives_on_a_pooled_connection(one_connection, two):
    factory = one_connection
    db = factory()
    bind_authenticated(db, 1)
    pid, ctx = _ctx(db)
    assert ctx == "1" and [c.name for c in db.scalars(select(Coffee))] == ["Mine"]
    db.commit()
    pid2, ctx2 = _ctx(db)  # a new transaction on the same session re-applies it
    assert (pid2, ctx2) == (pid, "1")
    db.close()

    db = factory()  # next request, same physical connection, other workspace
    bind_authenticated(db, two["ws2"])
    pid3, ctx3 = _ctx(db)
    assert pid3 == pid and ctx3 == str(two["ws2"])
    assert [c.name for c in db.scalars(select(Coffee))] == ["Theirs"]
    db.close()

    db = factory()  # an unbound session on the same connection: no context
    pid4, ctx4 = _ctx(db)
    assert pid4 == pid and ctx4 in ("", None)
    with pytest.raises(WorkspaceContextError):  # the application refuses first ...
        db.execute(text("SELECT count(*) FROM coffee"))
    db.close()
    # ... and the database would return nothing anyway: test_no_or_foreign_context_sees_nothing


def test_connection_is_clean_after_an_exception(one_connection, two):
    import psycopg

    factory = one_connection
    db = factory()
    bind_authenticated(db, 1)
    pid, _ = _ctx(db)
    with pytest.raises(Exception) as exc:
        db.execute(text("SELECT 1/0"))
    assert isinstance(exc.value.orig, psycopg.errors.DivisionByZero)
    db.close()  # rolled back, connection back in the pool

    db = factory()
    bind_authenticated(db, two["ws2"])
    pid2, ctx = _ctx(db)
    assert pid2 == pid and ctx == str(two["ws2"])
    assert [c.name for c in db.scalars(select(Coffee))] == ["Theirs"]
    db.close()


def test_binding_after_the_transaction_started_is_refused(one_connection):
    db = one_connection()
    try:
        db.execute(text("SELECT 1"))
        with pytest.raises(RuntimeError):
            bind_workspace(db, 1)
    finally:
        db.close()


GRANTS = {  # table: (runtime role, maintenance role); pinned so a new table needs deliberate grants
    "alembic_version": ("SELECT", "SELECT"),
    "auth_event": ("", "DELETE,INSERT,SELECT,UPDATE"),
    "auth_refresh_token": ("", "DELETE,INSERT,SELECT,UPDATE"),
    "auth_session": ("", "DELETE,INSERT,SELECT,UPDATE"),
    "auth_throttle": ("DELETE", "DELETE,INSERT,SELECT,UPDATE"),
    "brew_correction_grant": ("DELETE,INSERT,SELECT", "SELECT"),
    "brew_experiment": ("DELETE,INSERT,SELECT,UPDATE", "SELECT"),
    "brew_observation": ("INSERT,SELECT", "SELECT"),  # Phase 7C: UPDATE only on columns (SYNC_COLUMNS)
    "brew_template_run": ("INSERT,SELECT", "SELECT"),
    "import_batch": ("INSERT,SELECT", "SELECT"),
    "import_source_record": ("INSERT,SELECT", "SELECT"),
    "recipe_favorite": ("DELETE,INSERT,SELECT", "SELECT"),
    "sync_change": ("INSERT,SELECT", "DELETE,SELECT"),  # maint: tombstone compaction
    "sync_device": ("INSERT,SELECT", "SELECT"),
    "sync_operation": ("INSERT,SELECT", "SELECT"),
    "sync_workspace_state": ("INSERT,SELECT", "SELECT"),
    "brew_review": ("DELETE,INSERT,SELECT,UPDATE", "SELECT"),
    "brew_session": ("DELETE,INSERT,SELECT,UPDATE", "SELECT"),
    "coffee": ("DELETE,INSERT,SELECT,UPDATE", "SELECT"),
    "coffee_bag": ("INSERT,SELECT,UPDATE", "SELECT"),
    "coffee_photo": ("DELETE,INSERT,SELECT,UPDATE", "SELECT"),
    "coffee_preferred_recipe": ("DELETE,INSERT,SELECT,UPDATE", "SELECT"),
    "coffee_tasting_note": ("DELETE,INSERT,SELECT,UPDATE", "SELECT"),
    "cupping_session": ("DELETE,INSERT,SELECT,UPDATE", "SELECT"),
    "equipment": ("DELETE,INSERT,SELECT,UPDATE", "SELECT"),
    "experiment_variant": ("DELETE,INSERT,SELECT,UPDATE", "SELECT"),
    "idempotency_key": ("INSERT,SELECT", "SELECT"),
    "inventory_event": ("INSERT,SELECT", "SELECT"),
    "recipe": ("DELETE,INSERT,SELECT,UPDATE", "SELECT"),
    "recipe_step": ("DELETE,INSERT,SELECT", "SELECT"),
    "recipe_version": ("DELETE,INSERT,SELECT", "SELECT"),
    "recovery_token": ("", "DELETE,INSERT,SELECT,UPDATE"),
    "registration_invite": ("", "DELETE,INSERT,SELECT,UPDATE"),
    "roaster": ("DELETE,INSERT,SELECT,UPDATE", "SELECT"),
    "tasting": ("DELETE,INSERT,SELECT,UPDATE", "SELECT"),
    "user_account": ("", "DELETE,INSERT,SELECT,UPDATE"),
    "visit": ("DELETE,INSERT,SELECT,UPDATE", "SELECT"),
    "visit_photo": ("DELETE,INSERT,SELECT,UPDATE", "SELECT"),
    "workspace": ("SELECT", "DELETE,INSERT,SELECT,UPDATE"),
    "workspace_membership": ("", "DELETE,INSERT,SELECT,UPDATE"),
}


# Phase 7C: column-level UPDATE (table-level UPDATE above is absent for these tables).
SYNC_COLUMNS = {
    ("beanlog_app", "sync_workspace_state"): {"last_rev"},
    ("beanlog_app", "sync_change"): {"rev", "deleted", "changed_at"},
    ("beanlog_app", "sync_device"): {"label", "last_seen_at", "last_ack_rev"},
    ("beanlog_app", "brew_observation"): {"enjoyment", "rating_5", "tags", "note", "stock_status",
                                          "resolution_reason", "resolved_session_id", "resolved_at",
                                          "updated_at"},
    ("beanlog_maint", "sync_workspace_state"): {"floor_rev", "epoch"},
}


def test_sync_column_update_grants_are_exact(api):
    """The runtime role can advance revisions but never rewrite an epoch or the compaction
    floor, and can change only an observation's review and resolution (security review M4)."""
    con = _pg("owner")
    try:
        rows = con.execute(
            "SELECT grantee, table_name, column_name FROM information_schema.column_privileges"
            " WHERE privilege_type = 'UPDATE' AND grantee IN ('beanlog_app', 'beanlog_maint')"
            " AND table_name IN ('sync_workspace_state', 'sync_change', 'sync_device', 'brew_observation')").fetchall()
        got: dict = {}
        for grantee, table, column in rows:
            got.setdefault((grantee, table), set()).add(column)
        assert got == SYNC_COLUMNS
    finally:
        con.close()


def test_grant_matrix_is_exactly_as_designed(api):
    """Every table in public, with the privileges each role holds. A future migration that
    forgets a grant (pg_dump as maint would fail) or grants too much fails here."""
    con = _pg("owner")
    try:
        rows = con.execute(
            "SELECT c.relname,"
            " coalesce(string_agg(p, ',' ORDER BY p) FILTER (WHERE has_table_privilege('beanlog_app', c.oid, p)), ''),"
            " coalesce(string_agg(p, ',' ORDER BY p) FILTER (WHERE has_table_privilege('beanlog_maint', c.oid, p)), '')"
            " FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace,"
            " unnest(array['DELETE','INSERT','SELECT','UPDATE']) p"
            " WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') GROUP BY c.relname").fetchall()
        assert {r[0]: (r[1], r[2]) for r in rows} == GRANTS
        for priv in ("TRUNCATE", "REFERENCES", "TRIGGER"):
            assert not con.execute(
                "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
                " WHERE n.nspname = 'public' AND c.relkind = 'r'"
                " AND (has_table_privilege('beanlog_app', c.oid, %s) OR has_table_privilege('beanlog_maint', c.oid, %s))",
                (priv, priv)).fetchone()[0], priv
        seq = con.execute(
            "SELECT count(*), count(*) FILTER (WHERE has_sequence_privilege('beanlog_app', c.oid, 'USAGE')"
            " AND NOT has_sequence_privilege('beanlog_app', c.oid, 'UPDATE')),"
            " count(*) FILTER (WHERE has_sequence_privilege('beanlog_maint', c.oid, 'SELECT'))"
            " FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind = 'S'"
        ).fetchone()
        assert seq[0] > 0 and seq[0] == seq[2] and seq[0] - seq[1] == len(IDENTITY) - 1
    finally:
        con.close()


@pytest.mark.serial  # GRANTs a role membership cluster-wide for the duration of the test
@pytest.mark.parametrize("granted", ["beanlog_maint", "beanlog_owner", "beanlog_identity"])
def test_preflight_check_refuses_a_runtime_role_that_can_set_role(api, pg_cluster, granted):
    """NOINHERIT hides a membership from 'USAGE', but SET ROLE would still bypass RLS (via
    maint) or disable it (via owner). The runtime-role check must refuse both."""
    import psycopg

    admin = psycopg.connect(dbraw._pg_dsn(pg_cluster.admin_url), autocommit=True)
    try:
        admin.execute(f"GRANT {granted} TO beanlog_app")
        engine = __import__("sqlalchemy").create_engine(get_settings().resolved_database_url)
        try:
            with engine.connect() as conn:
                problems = pg_schema.runtime_role_problems(conn)
        finally:
            engine.dispose()
        assert problems, granted
    finally:
        admin.execute(f"REVOKE {granted} FROM beanlog_app")
        admin.close()


def test_bulk_insert_reserves_contiguous_revisions_and_rollback_releases_them(api):
    statement = """
        INSERT INTO roaster(workspace_id, public_id, name, is_favorite, created_at, updated_at)
        SELECT 1, gen_random_uuid(), 'r' || i, false, now(), now() FROM generate_series(1, 50) i
    """
    with dbraw.connect(1) as con:
        con.execute("SAVEPOINT bulk")
        for _ in range(2):
            con.execute(statement)
            assert con.execute("SELECT last_rev FROM sync_workspace_state").fetchall() == [(50,)]
            assert con.execute("""
                SELECT rev FROM sync_change c JOIN roaster r ON c.entity_public_id=r.public_id
                WHERE c.entity_type='roaster' AND c.deleted=0 ORDER BY r.id
            """).fetchall() == [(i,) for i in range(1, 51)]
            con.execute("ROLLBACK TO SAVEPOINT bulk")
        assert con.execute("SELECT count(*) FROM sync_change").fetchone() == (0,)
