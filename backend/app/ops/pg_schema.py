"""PostgreSQL schema and role checks for readiness and the production preflight (Phase 7B).

Read-only catalog queries through an existing connection. Nothing here creates a
database, a role or a schema object.

The required trigger set is derived from the SQLite lists, which makes the invariant
parity matrix executable: every SQLite lifecycle trigger must exist on PostgreSQL under
the same name, except the ones whose job PostgreSQL does declaratively (listed in
``SUPERSEDED`` with the replacing constraint). docs/postgresql.md section 4 is the prose
version of this module.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.brewing import schema_checks as brewing
from app.identity import schema_checks as identity
from app.inventory import schema_checks as inventory
from app.photos import schema_checks as photos
from app.sensory import schema_checks as sensory
from app.sync import schema_checks as sync

APP_ROLE = "beanlog_app"

# SQLite trigger -> the PostgreSQL mechanism that replaces it.
SUPERSEDED: dict[str, str] = {
    "trg_coffee_bag_insert": "pk_coffee_bag (no INSERT OR REPLACE in PostgreSQL)",
    **{f"trg_{t}_workspace_insert": f"NOT NULL workspace_id + fk_{t}_workspace_id_workspace + composite same-workspace FKs + uuid public_id"
       for t in identity.OWNED_TABLES},
    **{f"trg_{t}_no_replace": "primary key (no INSERT OR REPLACE in PostgreSQL)"
       for t in identity.OWNED_TABLES if t not in {"coffee_bag", "inventory_event"}},
    **{name: "composite same-workspace FKs + uuid public_id (Phase 7C tables)" for name in sync.ISOLATION_INSERT},
}

SQLITE_TRIGGERS: tuple[str, ...] = (
    *inventory.REQUIRED_TRIGGERS, *photos.REQUIRED_TRIGGERS, *brewing.REQUIRED_TRIGGERS,
    *sensory.REQUIRED_TRIGGERS, *identity.REQUIRED_TRIGGERS, *sync.REQUIRED_TRIGGERS,
)
REQUIRED_TRIGGERS: frozenset[str] = frozenset(t for t in SQLITE_TRIGGERS if t not in SUPERSEDED)
ALL_REQUIRED_TRIGGERS = REQUIRED_TRIGGERS | {"trg_account_forget_login"}
WORKSPACE_TABLES: tuple[str, ...] = (*identity.OWNED_TABLES, "idempotency_key", *sync.NEW_TABLES)
POLICY = "workspace_isolation"
IDENTITY_TABLES = (
    "user_account", "workspace", "workspace_membership", "auth_session", "auth_refresh_token",
    "registration_invite", "recovery_token", "auth_throttle", "auth_event", "auth_login_attempt",
)
# The importer restores FORCE on this complete set after its transaction-local COPY bypass.
RLS_TABLES = WORKSPACE_TABLES + IDENTITY_TABLES
IDENTITY_SIGNATURES = {
    "bl_principal": "text", "bl_bind": "text", "bl_bound": "", "bl_lock_workspace": "", "bl_login_attempt": "text, text",
    "bl_challenge": "text", "bl_budget": "text, text, boolean, integer", "bl_password": "text, text, text",
    "bl_login": "text, text, text, text, text, text, uuid, text, text, integer, integer, integer",
    "bl_refresh": "text, text, text, integer, integer", "bl_sessions": "text", "bl_revoke": "text, text, uuid",
    "bl_recover": "text, text", "bl_register": "text, text, text, text, text, uuid, uuid",
}
IDENTITY_ENTRY_POINTS = set(IDENTITY_SIGNATURES)
IDENTITY_PRIVATE = {
    "bl_now", "bl_hash", "bl_live", "bl_access", "bl_proof", "bl_matches", "bl_consume_attempt",
    "bl_audit", "bl_reset", "bl_issue",
}


def read_revision(conn: Connection) -> str | None:
    exists = conn.execute(text("SELECT to_regclass('public.alembic_version') IS NOT NULL")).scalar()
    if not exists:
        return None
    return conn.execute(text("SELECT version_num FROM alembic_version")).scalar()


def missing_objects(conn: Connection) -> list[str]:
    """Required triggers (enabled), RLS (ENABLE + FORCE) and the isolation policy."""
    problems: list[str] = []
    triggers = {
        name: enabled for name, enabled in conn.execute(text(
            "SELECT t.tgname, t.tgenabled FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND NOT t.tgisinternal"
        ))
    }
    for name in sorted(ALL_REQUIRED_TRIGGERS):
        if name not in triggers:
            problems.append(f"trigger {name} missing")
        elif triggers[name] == "D":
            problems.append(f"trigger {name} disabled")
    rls = {
        name: (enabled, forced) for name, enabled, forced in conn.execute(text(
            "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind = 'r'"
        ))
    }
    policies = {
        (t, p) for t, p in conn.execute(text("SELECT tablename, policyname FROM pg_policies WHERE schemaname = 'public'"))
    }
    for table in WORKSPACE_TABLES:
        enabled, forced = rls.get(table, (False, False))
        if not enabled or not forced:
            problems.append(f"row-level security not enabled and forced on {table}")
        if (table, POLICY) not in policies:
            problems.append(f"policy {POLICY} missing on {table}")
    for table in IDENTITY_TABLES:
        if rls.get(table) != (True, True) or (table, "identity_internal") not in policies:
            problems.append(f"identity isolation missing on {table}")
    if not conn.scalar(text("""
        SELECT NOT (rolcanlogin OR rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb
                    OR rolreplication OR rolinherit OR has_schema_privilege(oid, 'public', 'CREATE'))
        FROM pg_roles WHERE rolname = 'beanlog_identity'
    """)):
        problems.append("missing or unsafe beanlog_identity role")
    expected = IDENTITY_ENTRY_POINTS | IDENTITY_PRIVATE
    seen: set[str] = set()
    for name, protected, executable in conn.execute(text("""
        SELECT proname,
            pg_get_userbyid(proowner) = 'beanlog_identity' AND prosecdef
            AND proconfig = ARRAY['search_path=pg_catalog, pg_temp']
            AND NOT EXISTS (
                SELECT FROM aclexplode(coalesce(proacl, acldefault('f', proowner))) a
                WHERE a.grantee NOT IN (proowner, 'beanlog_app'::regrole)
                  AND NOT (proname='bl_bound' AND a.grantee='beanlog_owner'::regrole)
            ),
            has_function_privilege('beanlog_app', oid, 'EXECUTE')
        FROM pg_proc WHERE pronamespace='public'::regnamespace AND left(proname, 3) = 'bl_'
    """)):
        if name in seen or name not in expected or not protected or executable != (name in IDENTITY_ENTRY_POINTS):
            problems.append(f"unsafe identity function {name}")
        seen.add(name)
    for name in sorted(expected - seen):
        problems.append(f"missing identity function {name}")
    # Pin identity signatures in addition to the ACL and overload checks above.
    # No other executable definer is allowed, even outside public.
    for signature, identity_entry, args in conn.execute(text("""
        SELECT p.oid::regprocedure::text,
               CASE WHEN n.nspname='public' AND p.proowner='beanlog_identity'::regrole THEN p.proname END,
               oidvectortypes(p.proargtypes)
        FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE p.prosecdef AND n.nspname NOT IN ('pg_catalog','information_schema')
          AND has_function_privilege('beanlog_app', p.oid, 'EXECUTE')
          AND p.oid IS DISTINCT FROM to_regprocedure('public.beanlog_purge_account()')::oid
    """)):
        if IDENTITY_SIGNATURES.get(identity_entry) != args:
            problems.append(f"unexpected runtime definer {signature}")
    for signature, grantee in (
        ("beanlog_purge_account()", APP_ROLE),
        ("beanlog_operator_purge(bigint,bigint)", "beanlog_maint"),
    ):
        if not conn.scalar(text("""
            SELECT prosecdef AND proowner='beanlog_owner'::regrole
              AND proconfig=ARRAY['search_path=pg_catalog, public, pg_temp']
              AND has_function_privilege(:grantee, oid, 'EXECUTE')
              AND NOT has_function_privilege('public', oid, 'EXECUTE')
              AND has_function_privilege('beanlog_owner', to_regprocedure('public.bl_bound()'), 'EXECUTE')
            FROM pg_proc WHERE oid=to_regprocedure(:signature)
        """), {"signature": "public." + signature, "grantee": grantee}):
            problems.append(f"missing or unsafe purge function {signature}")
    return problems


def runtime_role_problems(conn: Connection, role: Optional[str] = None) -> list[str]:
    """The runtime role (the connected role, or ``role`` by name, e.g. from the maintenance
    connection after a restore) must be unable to bypass or disable row-level security."""
    who = "CAST(coalesce(CAST(:role AS text), CAST(current_user AS text)) AS name)"
    p = {"role": role}
    problems: list[str] = []
    row = conn.execute(text(f"SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = {who}"), p).one_or_none()
    if row is None:
        return [f"the runtime database role {role} does not exist"]
    if row.rolsuper:
        problems.append("the runtime database role is a superuser")
    if row.rolbypassrls:
        problems.append("the runtime database role has BYPASSRLS")
    # MEMBER, not USAGE: a NOINHERIT role does not "use" its memberships, but SET ROLE
    # would still give it the owner's or a BYPASSRLS role's powers (Phase 7B review).
    owned = conn.execute(text(
        "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        f"WHERE n.nspname = 'public' AND pg_has_role({who}, c.relowner, 'MEMBER')"
    ), p).scalar()
    privileged = conn.execute(text(
        f"SELECT count(*) FROM pg_roles r WHERE r.rolname <> {who} "
        f"AND pg_has_role({who}, r.oid, 'MEMBER') AND (r.rolsuper OR r.rolbypassrls)"
    ), p).scalar()
    if conn.execute(text(f"""
        SELECT EXISTS (SELECT FROM pg_roles WHERE rolname='beanlog_identity'
                       AND pg_has_role({who}, oid, 'MEMBER'))
    """), p).scalar():
        problems.append("the runtime database role can assume the identity role")
    if privileged:
        problems.append("the runtime database role is a member of a superuser or BYPASSRLS role")
    if owned:
        problems.append("the runtime database role owns (or inherits ownership of) schema objects")
    if conn.execute(text(f"SELECT has_schema_privilege({who}, 'public', 'CREATE')"), p).scalar():
        problems.append("the runtime database role can create objects in schema public")
    collate = conn.execute(text("SELECT datcollate FROM pg_database WHERE datname = current_database()")).scalar()
    if collate != "C":
        # Sorting and text unique indexes must not depend on a glibc/ICU collation version.
        problems.append(f"the database collation must be C (LC_COLLATE), found {collate}")
    return problems
