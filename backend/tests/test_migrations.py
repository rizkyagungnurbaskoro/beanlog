import logging
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND = Path(__file__).resolve().parents[1]
INI = BACKEND / "alembic.ini"


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "mig.db"


@pytest.fixture
def cfg(db_path):
    c = Config(str(INI))
    c.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    c.attributes["configure_logger"] = False  # keep the test process's logging intact
    return c


def head(cfg):
    return ScriptDirectory.from_config(cfg).get_current_head()


def versions(db_path):
    if not db_path.exists():
        return None
    con = sqlite3.connect(db_path)
    try:
        try:
            return [r[0] for r in con.execute("SELECT version_num FROM alembic_version")]
        except sqlite3.OperationalError:
            return None
    finally:
        con.close()


def test_single_head_and_script_location(cfg):
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1
    assert Path(script.dir).resolve() == (BACKEND / "alembic").resolve()


def test_ini_has_no_hardcoded_url():
    for line in INI.read_text().splitlines():
        s = line.strip()
        assert not (s.startswith("sqlalchemy.url") and not s.startswith("#"))


def tables(db_path):
    con = sqlite3.connect(db_path)
    try:
        return {
            r[0]
            for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
    finally:
        con.close()


BASELINE = "3f9c2a7b1d40"
LIBRARY = "a41d7e9c5b82"
INVENTORY = "c7e25b94d1a3"
PHOTOS = "e3a9d7c41f58"
BREWING = "b7d4e2a9c613"
LEDGER_GUARD = "d5c1e8f3a274"
SENSORY = "f8a3c6e2d915"
SENSORY_TABLES = {"visit", "cupping_session", "tasting", "visit_photo"}
IDENTITY = "9b2f6d1c7e45"
SYNC = "c4f1a2b9d3e7"
RATING_5 = "d6a3f8c1e592"
RECOVERY = "e7b2c9d4a186"
OUTLINE = "a3c9e1f47b20"
SYNC_TABLES = {
    "sync_workspace_state", "sync_change", "sync_device", "sync_operation", "import_batch",
    "import_source_record", "brew_observation", "brew_template_run", "recipe_favorite",
}
IDENTITY_TABLES = {
    "user_account", "workspace", "workspace_membership", "auth_session",
    "auth_refresh_token", "auth_throttle", "registration_invite", "auth_event", "recovery_token",
}
BREWING_TABLES = {
    "equipment", "recipe", "recipe_version", "recipe_step", "coffee_preferred_recipe",
    "brew_experiment", "experiment_variant", "brew_session", "brew_review", "brew_correction_grant",
}


def test_baseline_creates_no_application_tables(cfg, db_path):
    # Intent preserved against the baseline revision explicitly (head is no longer baseline).
    assert ScriptDirectory.from_config(cfg).get_revision(BASELINE).down_revision is None
    command.upgrade(cfg, BASELINE)
    assert tables(db_path) == {"alembic_version"}
    command.downgrade(cfg, "base")
    assert tables(db_path) <= {"alembic_version"}


def test_in_process_migration_leaves_logging_untouched(cfg):
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    command.upgrade(cfg, "head")
    assert root.handlers == handlers
    assert root.level == level


def test_upgrade_downgrade_cycle(cfg, db_path):
    h = head(cfg)
    assert versions(db_path) is None
    command.upgrade(cfg, "head")
    assert versions(db_path) == [h]
    command.upgrade(cfg, "head")  # idempotent
    assert versions(db_path) == [h]
    command.current(cfg)
    command.downgrade(cfg, "base")
    assert versions(db_path) in ([], None)
    command.upgrade(cfg, "head")
    assert versions(db_path) == [h]


def test_upgrade_via_env_only(db_path, monkeypatch):
    monkeypatch.setenv("BEANLOG_DATABASE_URL", f"sqlite:///{db_path}")
    from app.core.config import get_settings

    get_settings.cache_clear()
    c = Config(str(INI))
    c.attributes["configure_logger"] = False
    assert not c.get_main_option("sqlalchemy.url")
    command.upgrade(c, "head")
    assert versions(db_path) == [head(c)]


def test_cwd_independent(cfg, db_path, tmp_path, monkeypatch):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    command.upgrade(cfg, "head")
    assert versions(db_path) == [head(cfg)]


# --- library revision (roaster / coffee / coffee_tasting_note) ---------------

LIBRARY_TABLES = {"roaster", "coffee", "coffee_tasting_note"}
INVENTORY_TABLES = {"coffee_bag", "inventory_event", "idempotency_key"}
PHOTO_TABLES = {"coffee_photo"}


def _connect(db_path):
    return sqlite3.connect(db_path)


def _check_head_version(cfg, db_path):
    assert versions(db_path) == [head(cfg)]


def _check_library_version(db_path):
    assert versions(db_path) == [LIBRARY]


def test_head_is_library_revision_on_top_of_baseline(cfg):
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1
    assert script.get_revision(LIBRARY).down_revision == BASELINE
    assert head(cfg) == OUTLINE
    assert script.get_revision(OUTLINE).down_revision == RECOVERY
    assert script.get_revision(RECOVERY).down_revision == RATING_5
    assert script.get_revision(RATING_5).down_revision == SYNC
    assert script.get_revision(INVENTORY).down_revision == LIBRARY
    assert script.get_revision(PHOTOS).down_revision == INVENTORY
    assert script.get_revision(BREWING).down_revision == PHOTOS
    assert script.get_revision(LEDGER_GUARD).down_revision == BREWING
    assert script.get_revision(SENSORY).down_revision == LEDGER_GUARD
    assert script.get_revision(IDENTITY).down_revision == SENSORY
    assert script.get_revision(SYNC).down_revision == IDENTITY


def test_empty_to_head_creates_library_schema(cfg, db_path):
    command.upgrade(cfg, LIBRARY)
    _check_library_version(db_path)
    assert tables(db_path) == LIBRARY_TABLES | {"alembic_version"}
    con = _connect(db_path)
    try:
        idx = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    finally:
        con.close()
    assert "ix_coffee_roaster_id" in idx


def test_baseline_then_head_then_back(cfg, db_path):
    command.upgrade(cfg, BASELINE)
    assert versions(db_path) == [BASELINE]
    assert tables(db_path) == {"alembic_version"}
    command.upgrade(cfg, LIBRARY)
    _check_library_version(db_path)
    assert tables(db_path) == LIBRARY_TABLES | {"alembic_version"}
    command.downgrade(cfg, BASELINE)
    assert versions(db_path) == [BASELINE]
    assert tables(db_path) == {"alembic_version"}
    command.downgrade(cfg, "base")
    assert versions(db_path) in ([], None)
    assert tables(db_path) <= {"alembic_version"}
    command.upgrade(cfg, LIBRARY)
    _check_library_version(db_path)
    assert tables(db_path) == LIBRARY_TABLES | {"alembic_version"}
    command.upgrade(cfg, "head")
    _check_head_version(cfg, db_path)
    assert tables(db_path) == (
        LIBRARY_TABLES | INVENTORY_TABLES | PHOTO_TABLES | BREWING_TABLES | SENSORY_TABLES
        | IDENTITY_TABLES | SYNC_TABLES | {"alembic_version"}
    )


def _sql_by_table(db_path):
    con = _connect(db_path)
    try:
        return dict(
            con.execute(
                "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        )
    finally:
        con.close()


def _constraint_names(sql):
    import re

    return set(re.findall(r"CONSTRAINT\s+(\w+)", sql))


# No pk_* names: SQLite renders `INTEGER PRIMARY KEY AUTOINCREMENT` inline, which cannot
# carry a constraint name (asserted separately in test_catalog_tables_use_autoincrement).
EXPECTED_CONSTRAINTS = {
    "roaster": {
        "ck_roaster_name_not_blank",
        "ck_roaster_is_favorite_flag",
    },
    "coffee": {
        "fk_coffee_roaster_id_roaster",
        "ck_coffee_name_not_blank",
        "ck_coffee_enjoyment_rating_range",
        "ck_coffee_repurchase_values",
        "ck_coffee_altitude_min_m_range",
        "ck_coffee_altitude_max_m_range",
        "ck_coffee_altitude_order",
        "ck_coffee_harvest_year_range",
        "ck_coffee_default_rest_days_range",
        "ck_coffee_is_favorite_flag",
        "ck_coffee_is_blend_flag",
        "ck_coffee_wishlist_note_requires_wishlist",
    },
    "coffee_tasting_note": {
        "fk_coffee_tasting_note_coffee_id_coffee",
        "uq_coffee_tasting_note_coffee_id_position",
        "ck_coffee_tasting_note_note_not_blank",
        "ck_coffee_tasting_note_position_range",
    },
}


def test_expected_named_constraints_exist(cfg, db_path):
    command.upgrade(cfg, "head")
    sql = _sql_by_table(db_path)
    for table, names in EXPECTED_CONSTRAINTS.items():
        assert _constraint_names(sql[table]) == names, table


def test_catalog_tables_use_autoincrement(cfg, db_path):
    command.upgrade(cfg, "head")
    sql = _sql_by_table(db_path)
    for table in EXPECTED_CONSTRAINTS:
        assert "PRIMARY KEY AUTOINCREMENT" in sql[table], table
    command.downgrade(cfg, "3f9c2a7b1d40")
    assert not (set(EXPECTED_CONSTRAINTS) & set(_sql_by_table(db_path)))


def test_no_metadata_drift(cfg, db_path):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from sqlalchemy import create_engine

    from app.db.base import Base
    from app.inventory import models as inv_models  # noqa: F401
    from app.library import models  # noqa: F401

    command.upgrade(cfg, "head")
    engine = create_engine(f"sqlite:///{db_path}")
    try:
        with engine.connect() as conn:
            diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    finally:
        engine.dispose()
    assert diff == []


def _schema_snapshot(db_path):
    import re

    con = _connect(db_path)
    try:
        snap = {}
        for table in sorted(LIBRARY_TABLES | INVENTORY_TABLES):
            cols = [
                (r[1], r[2].upper(), r[3], r[5])
                for r in con.execute(f"PRAGMA table_info({table})")
            ]
            fks = sorted(
                (r[2], r[3], r[4], r[5], r[6]) for r in con.execute(f"PRAGMA foreign_key_list({table})")
            )
            idx = sorted(r[1] for r in con.execute(f"PRAGMA index_list({table})"))
            sql = con.execute("SELECT sql FROM sqlite_master WHERE name=?", (table,)).fetchone()[0]
            checks = set()
            for m in re.finditer(r"CONSTRAINT\s+(\w+)\s+CHECK\s*\(", sql):
                depth, i = 1, m.end()
                while depth:
                    depth += {"(": 1, ")": -1}.get(sql[i], 0)
                    i += 1
                checks.add((m.group(1), " ".join(sql[m.end() : i - 1].split())))
            # Index SQL incl. partial predicates (WHERE ...), whitespace-normalized.
            idx_sql = sorted(
                " ".join(r[0].split())
                for r in con.execute(
                    "SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? "
                    "AND sql IS NOT NULL",
                    (table,),
                )
            )
            snap[table] = {
                "cols": cols, "fks": fks, "idx": idx, "idx_sql": idx_sql, "checks": checks,
            }  # fmt: skip
        return snap
    finally:
        con.close()


def test_migrated_schema_matches_create_all(cfg, db_path, tmp_path):
    """Model CHECKs/indexes/FKs and the migration cannot diverge (tests-only create_all)."""
    from sqlalchemy import create_engine

    from app.db.base import Base
    from app.inventory import models as inv_models  # noqa: F401
    from app.library import models  # noqa: F401

    command.upgrade(cfg, "head")
    scratch = tmp_path / "scratch.db"
    engine = create_engine(f"sqlite:///{scratch}")
    try:
        Base.metadata.create_all(engine)
    finally:
        engine.dispose()
    migrated, created = _schema_snapshot(db_path), _schema_snapshot(scratch)
    assert set(migrated) == LIBRARY_TABLES | INVENTORY_TABLES
    for table in LIBRARY_TABLES | INVENTORY_TABLES:
        assert migrated[table]["checks"], table
        assert migrated[table] == created[table], table


def test_ledger_guard_revision_is_additive_and_reversible(cfg, db_path):
    guard = {"trg_inventory_event_brew_correction", "trg_inventory_event_brew_grant_used", "trg_brew_correction_grant_insert"}

    def triggers():
        con = _connect(db_path)
        try:
            return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        finally:
            con.close()

    command.upgrade(cfg, BREWING)
    before = triggers()
    command.upgrade(cfg, LEDGER_GUARD)
    assert triggers() == before | guard and "brew_correction_grant" in tables(db_path)
    command.downgrade(cfg, BREWING)
    assert triggers() == before and "brew_correction_grant" not in tables(db_path)
    command.upgrade(cfg, "head")
    assert guard <= triggers()


@pytest.mark.sqlite_only(reason="the SQLite session template; PostgreSQL clones its template database")
def test_session_template_equals_a_fresh_migration(sqlite_template, tmp_path, monkeypatch):
    """Tests copy one migrated database instead of migrating per test (tests/conftest.py).
    The copy must be indistinguishable from `alembic upgrade head` on an empty database:
    same schema objects (tables, indexes, triggers, with their SQL), same revision, same
    rows (none), same autoincrement state and pragmas that live in the file."""
    from app.core.config import get_settings
    from tests.conftest import _alembic_upgrade_head

    fresh = tmp_path / "fresh.db"
    monkeypatch.setenv("BEANLOG_DATABASE_URL", f"sqlite:///{fresh}")
    get_settings.cache_clear()
    _alembic_upgrade_head()

    def state(path):
        con = sqlite3.connect(path)
        try:
            schema = con.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name").fetchall()
            tables = [r[1] for r in schema if r[0] == "table"]
            rows = {t: con.execute(f'SELECT * FROM "{t}"').fetchall() for t in tables}
            pragmas = [con.execute(f"PRAGMA {p}").fetchone()[0] for p in ("user_version", "application_id", "page_size", "auto_vacuum", "encoding")]
            return schema, rows, pragmas
        finally:
            con.close()

    template = state(sqlite_template)
    assert template == state(fresh)
    assert template[1]["alembic_version"] == [(ScriptDirectory.from_config(Config("alembic.ini")).get_current_head(),)]
