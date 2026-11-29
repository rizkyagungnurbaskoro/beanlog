"""Inventory revision lifecycle, trigger/index presence and downgrade data safety."""

import importlib.util
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from app.inventory.schema_checks import REQUIRED_INDEXES, REQUIRED_TRIGGERS

BACKEND = Path(__file__).resolve().parents[1]
BASELINE = "3f9c2a7b1d40"
LIBRARY = "a41d7e9c5b82"
INVENTORY = "c7e25b94d1a3"
INVENTORY_TABLES = {"coffee_bag", "inventory_event", "idempotency_key"}
LIBRARY_TABLES = {"roaster", "coffee", "coffee_tasting_note"}
NOW = "2026-01-01 00:00:00"


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "inv.db"


@pytest.fixture
def cfg(db_path):
    c = Config(str(BACKEND / "alembic.ini"))
    c.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    c.attributes["configure_logger"] = False
    return c


@pytest.fixture(scope="module")
def migration():
    path = BACKEND / "alembic" / "versions" / f"{INVENTORY}_inventory_ledger.py"
    spec = importlib.util.spec_from_file_location("inventory_revision", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _q(db_path, sql, *args):
    con = sqlite3.connect(db_path)
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def version(db_path):
    rows = _q(db_path, "SELECT version_num FROM alembic_version")
    return [r[0] for r in rows]


def names(db_path, kind):
    return {
        r[0]
        for r in _q(
            db_path,
            "SELECT name FROM sqlite_master WHERE type=? AND name NOT LIKE 'sqlite_%'",
            kind,
        )
    }


def _norm(sql):
    return " ".join(sql.split())


# --- lifecycle ----------------------------------------------------------------


def test_empty_to_head(cfg, db_path):
    command.upgrade(cfg, INVENTORY)
    assert version(db_path) == [INVENTORY]
    assert names(db_path, "table") == LIBRARY_TABLES | INVENTORY_TABLES | {"alembic_version"}


def test_baseline_library_head_and_back(cfg, db_path):
    command.upgrade(cfg, BASELINE)
    assert version(db_path) == [BASELINE]
    command.upgrade(cfg, LIBRARY)
    assert version(db_path) == [LIBRARY]
    assert not (names(db_path, "table") & INVENTORY_TABLES)
    command.upgrade(cfg, INVENTORY)
    assert version(db_path) == [INVENTORY]
    command.downgrade(cfg, LIBRARY)
    assert version(db_path) == [LIBRARY]
    assert names(db_path, "table") == LIBRARY_TABLES | {"alembic_version"}
    assert names(db_path, "trigger") == set()
    command.downgrade(cfg, "base")
    assert names(db_path, "table") <= {"alembic_version"}
    command.upgrade(cfg, INVENTORY)
    assert version(db_path) == [INVENTORY]


def test_head_to_base_and_reupgrade(cfg, db_path):
    command.upgrade(cfg, INVENTORY)
    command.downgrade(cfg, "base")
    assert names(db_path, "table") <= {"alembic_version"}
    assert names(db_path, "trigger") == set()
    assert not [i for i in names(db_path, "index")]
    command.upgrade(cfg, INVENTORY)
    assert version(db_path) == [INVENTORY]


# --- schema content -----------------------------------------------------------


def test_autoincrement_and_fk_clean(cfg, db_path):
    command.upgrade(cfg, INVENTORY)
    sql = dict(_q(db_path, "SELECT name, sql FROM sqlite_master WHERE type='table'"))
    for table in ("coffee_bag", "inventory_event"):
        assert "PRIMARY KEY AUTOINCREMENT" in sql[table], table
    assert _q(db_path, "PRAGMA foreign_key_check") == []


def test_required_triggers_and_indexes_exist_and_no_extras(cfg, db_path):
    command.upgrade(cfg, INVENTORY)
    assert names(db_path, "trigger") == set(REQUIRED_TRIGGERS)
    assert set(REQUIRED_INDEXES) <= names(db_path, "index")


def test_partial_index_predicates(cfg, db_path):
    command.upgrade(cfg, INVENTORY)
    idx = {n: _norm(s) for n, s in _q(db_path, "SELECT name, sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL")}
    assert "CREATE UNIQUE INDEX uq_inventory_event_one_purchase" in idx["uq_inventory_event_one_purchase"]
    assert idx["uq_inventory_event_one_purchase"].endswith("WHERE event_type = 'purchase'")
    assert "(bag_id)" in idx["uq_inventory_event_one_purchase"]
    assert idx["ix_inventory_event_corrects_event_id"].endswith("WHERE corrects_event_id IS NOT NULL")
    assert "UNIQUE" not in idx["ix_inventory_event_corrects_event_id"]


def test_trigger_sql_matches_migration_constants(cfg, db_path, migration):
    """A silent edit/rebuild of any trigger (or a stray extra one) fails here."""
    assert set(migration.TRIGGERS) == set(REQUIRED_TRIGGERS)
    command.upgrade(cfg, INVENTORY)
    actual = {n: _norm(s) for n, s in _q(db_path, "SELECT name, sql FROM sqlite_master WHERE type='trigger'")}
    expected = {n: _norm(s) for n, s in migration.TRIGGERS.items()}
    assert actual == expected
    # Sanity: the comparison is not vacuous.
    assert all(v.startswith("CREATE TRIGGER") and "RAISE(ABORT" in v for v in actual.values())


def test_migrated_schema_has_no_metadata_drift_for_inventory(cfg, db_path):
    # Blind spot: compare_metadata ignores triggers and partial-index predicates;
    # those are covered by the explicit sqlite_master checks above.
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from sqlalchemy import create_engine

    from app.db.base import Base
    from app.inventory import models  # noqa: F401
    from app.library import models as lib_models  # noqa: F401
    from app.photos import models as photo_models  # noqa: F401

    assert INVENTORY_TABLES <= set(Base.metadata.tables)
    command.upgrade(cfg, "head")  # metadata includes later revisions (photos)
    engine = create_engine(f"sqlite:///{db_path}")
    try:
        with engine.connect() as conn:
            assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == []
    finally:
        engine.dispose()


# --- downgrade with data ------------------------------------------------------


def _seed(db_path):
    con = sqlite3.connect(db_path, isolation_level=None)
    con.execute("PRAGMA foreign_keys=ON")
    con.execute(f"INSERT INTO roaster(name,is_favorite,created_at,updated_at) VALUES ('R',0,'{NOW}','{NOW}')")
    con.execute(
        "INSERT INTO coffee(name,roaster_id,is_blend,is_favorite,created_at,updated_at) "
        f"VALUES ('C',1,0,0,'{NOW}','{NOW}')"
    )
    con.execute("INSERT INTO coffee_tasting_note(coffee_id,note,position) VALUES (1,'jasmine',0),(1,'plum',1)")
    for _ in range(2):
        con.execute(
            "INSERT INTO coffee_bag(coffee_id,purchased_weight_mg,created_at,updated_at) "
            f"VALUES (1,250000,'{NOW}','{NOW}')"
        )

    def ev(bag, typ, delta, corr=None, reason=None):
        con.execute(
            "INSERT INTO inventory_event(bag_id,event_type,delta_mg,corrects_event_id,reason,occurred_at,created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (bag, typ, delta, corr, reason, NOW, NOW),
        )

    ev(1, "purchase", 250000)
    ev(1, "consumption", -18000)
    ev(1, "correction", 3000, corr=2, reason="scale off")
    ev(2, "purchase", 250000)
    ev(2, "cancellation", -250000)
    con.execute(f"UPDATE coffee_bag SET cancelled_at='{NOW}' WHERE id=2")
    con.execute(
        "INSERT INTO idempotency_key(key,operation,request_hash,status_code,response_json,created_at) "
        f"VALUES ('key-12345678','op','{'a' * 64}',201,'{{}}','{NOW}')"
    )
    con.close()


def test_downgrade_with_data_preserves_library_and_reupgrade_is_empty(cfg, db_path):
    command.upgrade(cfg, INVENTORY)
    _seed(db_path)
    assert _q(db_path, "SELECT count(*) FROM inventory_event")[0][0] == 5
    command.downgrade(cfg, LIBRARY)
    assert version(db_path) == [LIBRARY]
    assert names(db_path, "table") == LIBRARY_TABLES | {"alembic_version"}
    assert names(db_path, "trigger") == set()
    assert not (names(db_path, "index") & set(REQUIRED_INDEXES))
    assert _q(db_path, "SELECT count(*) FROM roaster")[0][0] == 1
    assert _q(db_path, "SELECT name FROM coffee") == [("C",)]
    assert [r[0] for r in _q(db_path, "SELECT note FROM coffee_tasting_note ORDER BY position")] == ["jasmine", "plum"]
    command.upgrade(cfg, INVENTORY)
    for table in INVENTORY_TABLES:
        assert _q(db_path, f"SELECT count(*) FROM {table}")[0][0] == 0, table
    assert _q(db_path, "SELECT count(*) FROM coffee")[0][0] == 1
    assert names(db_path, "trigger") == set(REQUIRED_TRIGGERS)
