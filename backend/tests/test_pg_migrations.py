"""PostgreSQL schema: fresh migration, structural parity with SQLite, readiness and the
production preflight gate (Phase 7B).

Each test that needs an empty or damaged database creates its own (``beanlog_t_*`` on
the disposable cluster) and drops it afterwards.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.db.session import reset_db_state
from app.ops import pg_schema, preflight
from app.ops.preflight import PreflightError
from app.ops.readiness import check_ready
from app.ops.schema import expected_head

pytestmark = pytest.mark.postgresql_only

BACKEND = Path(__file__).resolve().parents[1]
PG_HEAD = "a91d7e4b82c6"

# SQLite CHECKs that only pin a storage class; PostgreSQL column types do the same job.
TYPE_CHECKS = {
    ("brew_review", "ck_brew_review_would_repeat_flag"),
    ("coffee", "ck_coffee_is_favorite_flag"),
    ("coffee", "ck_coffee_is_blend_flag"),
    ("coffee_bag", "ck_coffee_bag_roast_date_date"),
    ("coffee_bag", "ck_coffee_bag_opened_on_date"),
    ("coffee_bag", "ck_coffee_bag_purchased_on_date"),
    ("coffee_photo", "ck_coffee_photo_is_primary_flag"),
    ("inventory_event", "ck_inventory_event_reason_text"),
    ("roaster", "ck_roaster_is_favorite_flag"),
    ("workspace", "ck_workspace_legacy_flag"),
}


@pytest.fixture
def scratch(pg_cluster):
    """An empty BeanLog database (roles, grants, no schema); dropped afterwards."""
    name = f"beanlog_t_scratch_{uuid.uuid4().hex[:10]}"
    pg_cluster.create_database(name)
    yield name
    pg_cluster.drop_database(name)


def _engine(url: str):
    return create_engine(url, poolclass=NullPool)


def _shape(url: str) -> dict:
    eng = _engine(url)
    try:
        insp = inspect(eng)
        out = {}
        for t in insp.get_table_names():
            if t in ("alembic_version", "sqlite_sequence"):
                continue
            if t == "auth_login_attempt":
                # SQLAlchemy cannot reflect xid8. Pin this PG-only table directly.
                with eng.connect() as conn:
                    out[t] = dict(conn.execute(text("""
                        SELECT column_name, udt_name FROM information_schema.columns
                        WHERE table_schema='public' AND table_name='auth_login_attempt'
                          AND is_nullable='NO'
                    """)).all())
                continue
            idx = insp.get_indexes(t)
            out[t] = {
                "cols": {c["name"]: c["nullable"] for c in insp.get_columns(t)},
                "checks": {c["name"] for c in insp.get_check_constraints(t)},
                "unique": {u["name"] for u in insp.get_unique_constraints(t)} | {i["name"] for i in idx if i["unique"]},
                "index": {i["name"]: i["column_names"] for i in idx if not i["unique"]},
                "unique_cols": [tuple(u["column_names"]) for u in insp.get_unique_constraints(t)]
                + [tuple(i["column_names"]) for i in idx if i["unique"]],
                "fks": {
                    f["name"]: (tuple(f["constrained_columns"]), f["referred_table"], tuple(f["referred_columns"]),
                                ((f.get("options") or {}).get("ondelete") or "NO ACTION").upper())
                    for f in insp.get_foreign_keys(t)
                },
            }
        return out
    finally:
        eng.dispose()


@pytest.fixture(scope="module")
def shapes(tmp_path_factory, pg_cluster):
    """Freshly migrated SQLite and PostgreSQL schemas, side by side."""
    sqlite_url = f"sqlite:///{tmp_path_factory.mktemp('shape') / 'shape.db'}"
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    cfg.set_main_option("sqlalchemy.url", sqlite_url)
    command.upgrade(cfg, "head")
    name = f"beanlog_t_shape_{os.getpid()}"
    pg_cluster.create_database(name)
    try:
        pg_cluster.migrate(name)
        pg = _shape(pg_cluster.url("beanlog_owner", name))
    finally:
        pg_cluster.drop_database(name)
    return _shape(sqlite_url), pg


# --- structural parity -----------------------------------------------------------------


def test_same_tables_and_columns(shapes):
    lite, pg = shapes
    # Only the PostgreSQL definer protocol needs committed login reservations.
    assert set(lite) | {"auth_login_attempt"} == set(pg)
    assert pg["auth_login_attempt"] == {
        "id": "int8", "key_hash": "text", "digest": "text", "xid": "xid8", "expires_at": "timestamptz",
    }
    for t in lite:
        assert set(lite[t]["cols"]) == set(pg[t]["cols"]), t


def test_nullability_matches_or_is_stricter_for_ownership_columns(shapes):
    lite, pg = shapes
    for t in lite:
        for col, nullable in lite[t]["cols"].items():
            if col in ("workspace_id", "public_id"):
                assert pg[t]["cols"][col] is False, (t, col)  # SQLite relied on insert triggers
            else:
                assert pg[t]["cols"][col] == nullable, (t, col)


def test_every_check_constraint_exists_except_storage_class_checks(shapes):
    lite, pg = shapes
    for t in lite:
        missing = {(t, n) for n in lite[t]["checks"] - pg[t]["checks"]}
        assert missing <= TYPE_CHECKS, missing


def test_every_unique_constraint_and_index_exists(shapes):
    lite, pg = shapes
    for t in lite:
        assert lite[t]["unique"] <= pg[t]["unique"], (t, lite[t]["unique"] - pg[t]["unique"])


def test_every_index_exists_or_is_covered_by_a_workspace_leading_key(shapes):
    lite, pg = shapes
    for t in lite:
        for name in lite[t]["index"]:
            if name in pg[t]["index"]:
                continue
            assert name == f"ix_{t}_workspace_id", (t, name)
            leading = [cols[0] for cols in list(pg[t]["index"].values()) + pg[t]["unique_cols"]]
            assert "workspace_id" in leading, t


def test_every_foreign_key_exists_same_or_workspace_scoped(shapes):
    """Same name, parent and ON DELETE; on PostgreSQL references between owned tables are
    composite (workspace_id, x) -> parent (workspace_id, id): a reference cannot cross
    workspaces even though foreign-key checks bypass row-level security."""
    lite, pg = shapes
    for t in lite:
        for name, (cols, parent, ref, ondelete) in lite[t]["fks"].items():
            assert name in pg[t]["fks"], (t, name)
            pcols, pparent, pref, pondelete = pg[t]["fks"][name]
            assert pparent == parent, (t, name)
            assert (pcols, pref) in {(cols, ref), (("workspace_id", *cols), ("workspace_id", *ref))}, (t, name)
            assert pondelete.split(" (")[0] == ondelete, (t, name, ondelete, pondelete)
            if pcols[0] == "workspace_id" and ondelete == "SET NULL":
                assert pondelete == f"SET NULL ({cols[0]})".upper(), (t, name)  # never nulls workspace_id


def test_trigger_parity_matrix_is_complete():
    """Every SQLite trigger is either required on PostgreSQL under the same name or
    explicitly superseded by a declarative mechanism."""
    assert set(pg_schema.SQLITE_TRIGGERS) == set(pg_schema.REQUIRED_TRIGGERS) | set(pg_schema.SUPERSEDED)
    assert not set(pg_schema.REQUIRED_TRIGGERS) & set(pg_schema.SUPERSEDED)


# --- fresh migration -------------------------------------------------------------------


def test_fresh_database_migrates_to_head_with_every_object(pg_cluster, scratch):
    pg_cluster.migrate(scratch)
    eng = _engine(pg_cluster.url("beanlog_app", scratch))
    try:
        with eng.connect() as conn:
            assert pg_schema.read_revision(conn) == PG_HEAD == expected_head()
            assert pg_schema.missing_objects(conn) == []
            assert pg_schema.runtime_role_problems(conn) == []
    finally:
        eng.dispose()


def test_upgrade_at_head_is_a_no_op(pg_cluster, scratch):
    pg_cluster.migrate(scratch)
    pg_cluster.migrate(scratch)
    eng = _engine(pg_cluster.url("beanlog_owner", scratch))
    try:
        with eng.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM alembic_version")).scalar() == 1
    finally:
        eng.dispose()


def test_runtime_role_cannot_run_migrations(pg_cluster, scratch):
    cfg = Config(str(BACKEND / "alembic.ini"), ini_section="postgresql")
    cfg.attributes["configure_logger"] = False
    cfg.set_main_option("sqlalchemy.url", pg_cluster.url("beanlog_app", scratch).replace("%", "%%"))
    with pytest.raises(DBAPIError, match="permission denied"):
        command.upgrade(cfg, "head")
    eng = _engine(pg_cluster.url("beanlog_owner", scratch))
    try:
        with eng.connect() as conn:  # the failed migration left nothing behind
            assert conn.execute(text("SELECT to_regclass('public.alembic_version')")).scalar() is None
            assert conn.execute(text("SELECT count(*) FROM pg_tables WHERE schemaname='public'")).scalar() == 0
    finally:
        eng.dispose()


def test_downgrade_is_refused(pg_cluster, scratch):
    pg_cluster.migrate(scratch)
    cfg = Config(str(BACKEND / "alembic.ini"), ini_section="postgresql")
    cfg.attributes["configure_logger"] = False
    cfg.set_main_option("sqlalchemy.url", pg_cluster.url("beanlog_owner", scratch).replace("%", "%%"))
    with pytest.raises(RuntimeError, match="(?i)restore a backup"):
        command.downgrade(cfg, "base")


def test_baseline_refuses_a_non_utf8_database(pg_cluster):
    from app.devtools.pgdev import admin_engine

    name = f"beanlog_t_ascii_{uuid.uuid4().hex[:8]}"
    eng = admin_engine(pg_cluster.admin_url)
    try:
        with eng.connect() as conn:
            conn.exec_driver_sql(
                f"CREATE DATABASE {name} OWNER beanlog_owner ENCODING 'SQL_ASCII' LC_COLLATE 'C' LC_CTYPE 'C' TEMPLATE template0"
            )
    finally:
        eng.dispose()
    from app.ops import pg_roles

    try:
        eng = admin_engine(pg_cluster.admin_url, name)  # the real bootstrap's schema step
        try:  # (PostgreSQL 15: a NOINHERIT owner gets no CREATE from pg_database_owner)
            with eng.connect() as conn:
                for statement in pg_roles.schema_statements():
                    conn.exec_driver_sql(statement)
        finally:
            eng.dispose()
        with pytest.raises(RuntimeError, match="UTF8"):
            pg_cluster.migrate(name)
    finally:
        pg_cluster.drop_database(name)


def test_sqlite_tree_refuses_postgresql_and_vice_versa(pg_cluster, scratch, tmp_path):
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    cfg.set_main_option("sqlalchemy.url", pg_cluster.url("beanlog_owner", scratch).replace("%", "%%"))
    with pytest.raises(RuntimeError, match="SQLite only"):
        command.upgrade(cfg, "head")
    cfg = Config(str(BACKEND / "alembic.ini"), ini_section="postgresql")
    cfg.attributes["configure_logger"] = False
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{tmp_path / 'x.db'}")
    with pytest.raises(RuntimeError, match="PostgreSQL"):
        command.upgrade(cfg, "head")
    assert not (tmp_path / "x.db").exists()


# --- readiness ----------------------------------------------------------------------------


def _point_app_at(monkeypatch, pg_cluster, name):
    monkeypatch.setenv("BEANLOG_DATABASE_URL", pg_cluster.url("beanlog_app", name))
    monkeypatch.setenv("BEANLOG_ADMIN_DATABASE_URL", pg_cluster.url("beanlog_maint", name))
    monkeypatch.setenv("BEANLOG_MIGRATION_DATABASE_URL", pg_cluster.url("beanlog_owner", name))
    get_settings.cache_clear()
    reset_db_state()


def test_readiness_never_creates_or_migrates(pg_cluster, scratch, monkeypatch):
    _point_app_at(monkeypatch, pg_cluster, scratch)
    assert check_ready() is False
    eng = _engine(pg_cluster.url("beanlog_owner", scratch))
    try:
        with eng.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM pg_tables WHERE schemaname='public'")).scalar() == 0
    finally:
        eng.dispose()
    reset_db_state()


def test_readiness_true_at_head_false_at_unknown_revision(pg_cluster, scratch, monkeypatch):
    pg_cluster.migrate(scratch)
    _point_app_at(monkeypatch, pg_cluster, scratch)
    assert check_ready() is True
    owner = _engine(pg_cluster.url("beanlog_owner", scratch))
    try:
        with owner.begin() as conn:
            conn.execute(text("UPDATE alembic_version SET version_num = 'ffffffffffff'"))
    finally:
        owner.dispose()
    reset_db_state()
    assert check_ready() is False
    reset_db_state()


def test_readiness_false_when_database_unreachable(monkeypatch, pg_cluster):
    url = pg_cluster.url("beanlog_app", "beanlog_t_does_not_exist")
    monkeypatch.setenv("BEANLOG_DATABASE_URL", url)
    get_settings.cache_clear()
    reset_db_state()
    assert check_ready() is False
    reset_db_state()


# --- production preflight ----------------------------------------------------------------


def _set_parameter_logging(pg_cluster, scratch, setting, value):
    from app.devtools.pgdev import admin_engine

    engine = admin_engine(pg_cluster.admin_url)
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql(f'ALTER DATABASE "{scratch}" SET {setting} = {value}')
    finally:
        engine.dispose()


@pytest.fixture
def vol(tmp_path, monkeypatch, pg_cluster, scratch):
    for setting in ("log_parameter_max_length", "log_parameter_max_length_on_error"):
        _set_parameter_logging(pg_cluster, scratch, setting, 0)
    data = tmp_path / "vol"
    data.mkdir()
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(f"1 0 0:1 / {data.resolve()} rw - ext4 /dev/x rw\n")
    monkeypatch.setenv("BEANLOG_ENV", "production")
    monkeypatch.setenv("BEANLOG_DATA_DIR", str(data))
    monkeypatch.setenv("BEANLOG_TIMEZONE", "UTC")
    monkeypatch.setattr(preflight.os, "geteuid", lambda: 10001)

    def url(role, var):
        """Production refuses inline passwords (DB-6): the password goes into a secret file.
        It also requires an explicit sslmode; the disposable cluster has no TLS (loopback)."""
        from sqlalchemy.engine import make_url

        parsed = make_url(pg_cluster.url(role, scratch))
        secret = tmp_path / f"{role}.pw"
        secret.write_text(parsed.password + "\n")
        monkeypatch.setenv(var, str(secret))
        return parsed._replace(password=None).render_as_string(hide_password=False) + "?sslmode=disable"

    monkeypatch.setenv("BEANLOG_DATABASE_URL", url("beanlog_app", "BEANLOG_DATABASE_PASSWORD_FILE"))
    monkeypatch.setenv("BEANLOG_MIGRATION_DATABASE_URL", url("beanlog_owner", "BEANLOG_MIGRATION_DATABASE_PASSWORD_FILE"))
    monkeypatch.delenv("BEANLOG_ADMIN_DATABASE_URL", raising=False)
    get_settings.cache_clear()
    reset_db_state()
    return data, str(mountinfo)


def _run(vol, **env):
    preflight.run(env, vol[1])


def test_preflight_refuses_an_empty_database_without_the_flag(vol):
    with pytest.raises(PreflightError, match="BEANLOG_MIGRATE=1 to initialise"):
        _run(vol)


def test_preflight_migrates_an_empty_database_with_the_flag(vol, pg_cluster, scratch):
    _run(vol, BEANLOG_MIGRATE="1")
    assert (vol[0] / "photos").is_dir()
    _run(vol)  # a second start validates without migrating


def test_preflight_flag_needs_the_migration_url(vol, monkeypatch):
    monkeypatch.delenv("BEANLOG_MIGRATION_DATABASE_URL")
    get_settings.cache_clear()
    with pytest.raises(PreflightError, match="BEANLOG_MIGRATION_DATABASE_URL"):
        _run(vol, BEANLOG_MIGRATE="1")


def test_preflight_refuses_unknown_revision(vol, pg_cluster, scratch):
    pg_cluster.migrate(scratch)
    owner = _engine(pg_cluster.url("beanlog_owner", scratch))
    try:
        with owner.begin() as conn:
            conn.execute(text("UPDATE alembic_version SET version_num = 'ffffffffffff'"))
    finally:
        owner.dispose()
    with pytest.raises(PreflightError, match="unknown revision"):
        _run(vol, BEANLOG_MIGRATE="1")
    with pytest.raises(PreflightError, match="unknown"):
        _run(vol)


@pytest.mark.parametrize("damage, message", [
    ("ALTER TABLE inventory_event DISABLE TRIGGER trg_inventory_event_insert", "trg_inventory_event_insert disabled"),
    ("DROP TRIGGER trg_coffee_bag_no_delete ON coffee_bag", "trg_coffee_bag_no_delete missing"),
    ("ALTER TABLE tasting NO FORCE ROW LEVEL SECURITY", "not enabled and forced on tasting"),
    ("DROP POLICY workspace_isolation ON visit", "policy workspace_isolation missing on visit"),
])
def test_preflight_refuses_a_damaged_schema(vol, pg_cluster, scratch, damage, message):
    pg_cluster.migrate(scratch)
    owner = _engine(pg_cluster.url("beanlog_owner", scratch))
    try:
        with owner.begin() as conn:
            conn.exec_driver_sql(damage)
    finally:
        owner.dispose()
    with pytest.raises(PreflightError, match=message):
        _run(vol)


def test_preflight_refuses_a_privileged_runtime_role(vol, pg_cluster, scratch, monkeypatch, tmp_path):
    """Pointing the runtime URL at the owner (or any role that owns the tables) is refused."""
    from sqlalchemy.engine import make_url

    pg_cluster.migrate(scratch)

    def as_role(role):  # production keeps the password in a file (DB-6)
        parsed = make_url(pg_cluster.url(role, scratch))
        secret = tmp_path / f"{role}.runtime.pw"
        secret.write_text(parsed.password + "\n")
        monkeypatch.setenv("BEANLOG_DATABASE_PASSWORD_FILE", str(secret))
        monkeypatch.setenv("BEANLOG_DATABASE_URL", parsed._replace(password=None).render_as_string(hide_password=False) + "?sslmode=disable")
        get_settings.cache_clear()

    as_role("beanlog_owner")
    with pytest.raises(PreflightError, match="owns"):
        _run(vol)
    as_role("beanlog_maint")
    with pytest.raises(PreflightError, match="BYPASSRLS"):
        _run(vol)


def test_preflight_errors_never_contain_credentials(vol, pg_cluster, monkeypatch, capsys):
    secret = pg_cluster.passwords["beanlog_app"]
    monkeypatch.setenv("BEANLOG_DATABASE_URL", pg_cluster.url("beanlog_app", "beanlog_t_missing") + "?sslmode=disable")
    get_settings.cache_clear()
    with pytest.raises(PreflightError) as exc:
        _run(vol)
    assert secret not in str(exc.value) and "beanlog_app" not in str(exc.value)
    assert secret not in capsys.readouterr().out


@pytest.mark.parametrize("setting", ["log_parameter_max_length", "log_parameter_max_length_on_error"])
def test_preflight_refuses_parameter_logging(vol, pg_cluster, scratch, setting):
    pg_cluster.migrate(scratch)
    _set_parameter_logging(pg_cluster, scratch, setting, 128)
    with pytest.raises(PreflightError, match=f"{setting} must be 0"):
        _run(vol)
