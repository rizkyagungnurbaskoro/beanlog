"""Migration 9b2f6d1c7e45 on synthetic data only (ADR-10, Phase 7A).

The legacy path is exercised on a full, realistic single-user dataset: the preview demo
is seeded at head, the schema is downgraded to the Phase 6 revision (which removes every
7A column and table but keeps the data), then upgraded again exactly as an existing
alpha or personal database would be.
"""

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from app.core.config import get_settings
from app.db.session import reset_db_state
from app.devtools import preview
from app.identity.schema_checks import OWNED_TABLES, REQUIRED_INDEXES, REQUIRED_TRIGGERS
from app.ops.schema import missing_schema_objects
from tests.auth_helpers import authed_client

pytestmark = pytest.mark.sqlite_only("SQLite migration history (identity revision, upgrade/downgrade, sqlite_master); PostgreSQL: tests/test_pg_migrations.py")

PHASE6 = "f8a3c6e2d915"
HEAD = "9b2f6d1c7e45"
BACKEND = Path(__file__).resolve().parents[1]
PUBLIC = ["roaster", "coffee", "coffee_bag", "inventory_event", "coffee_photo", "equipment", "recipe",
          "recipe_version", "brew_experiment", "brew_session", "tasting", "cupping_session", "visit", "visit_photo"]


def _cfg() -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    return cfg


def _con(path) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys=ON")
    return con


def _triggers(path) -> dict[str, str]:
    con = _con(path)
    try:
        return dict(con.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger'"))
    finally:
        con.close()


def _data(path, tables=OWNED_TABLES + ("idempotency_key",)) -> dict:
    """Every row of every owned table, without the 7A columns (and the later columns that older
    revisions lack: ``rating_5``, verified by tests/test_sync_rating5_migration.py, and the photo
    ``outline``, verified by tests/test_photo_outline.py)."""
    con = _con(path)
    try:
        out = {}
        for t in tables:
            cols = [r[1] for r in con.execute(f"PRAGMA table_info({t})") if r[1] not in ("workspace_id", "public_id") and (t, r[1]) not in (("brew_review", "rating_5"), ("coffee_photo", "outline"))]
            out[t] = con.execute(f"SELECT {', '.join(cols)} FROM {t} ORDER BY {', '.join(cols[:2])}").fetchall()
        return out
    finally:
        con.close()


def _healthy(path) -> None:
    con = _con(path)
    try:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        # the ledger invariant: every bag's stock is the sum of its events, never negative
        assert con.execute("SELECT count(*) FROM (SELECT bag_id, sum(delta_mg) s FROM inventory_event GROUP BY bag_id) WHERE s < 0").fetchone()[0] == 0
        # exactly-once link: each completed brew owns one consumption event, unique
        assert con.execute(
            "SELECT count(*) FROM brew_session WHERE status != 'draft' AND consumption_event_id IS NULL"
        ).fetchone()[0] == 0
    finally:
        con.close()


@pytest.fixture
def legacy_db(tmp_path, monkeypatch):
    """A preview database taken back to the Phase 6 schema: the legacy starting point."""
    target = tmp_path / "preview"
    target.mkdir()
    monkeypatch.setenv("BEANLOG_DATA_DIR", str(target))
    monkeypatch.setenv("BEANLOG_DATABASE_URL", f"sqlite:///{target / 'beanlog.db'}")
    get_settings.cache_clear()
    reset_db_state()
    preview.init()
    command.upgrade(_cfg(), "head")
    reset_db_state()
    preview.seed()
    reset_db_state()
    path = target / "beanlog.db"
    head_triggers = _triggers(path)
    data = _data(path)
    command.downgrade(_cfg(), PHASE6)
    (target / preview.CREDENTIALS).unlink()  # the account is gone with the identity tables
    return {"path": path, "data": data, "head_triggers": head_triggers, "dir": target}


def test_downgrade_keeps_every_row_and_restores_phase6_schema(legacy_db):
    path = legacy_db["path"]
    assert _data(path) == legacy_db["data"]
    con = _con(path)
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert not tables & {"user_account", "workspace", "auth_session"}
    assert not [r for r in con.execute("PRAGMA table_info(coffee)") if r[1] in ("workspace_id", "public_id")]
    con.close()
    assert len(_triggers(path)) == 40  # the Phase 3C-6 triggers, untouched
    _healthy(path)


def test_legacy_upgrade_backfills_one_unclaimed_workspace_and_keeps_triggers(legacy_db):
    path = legacy_db["path"]
    before_triggers = _triggers(path)
    command.upgrade(_cfg(), "head")
    after = _triggers(path)
    for name, sql in before_triggers.items():
        assert after[name] == sql, name  # verbatim
    assert after == legacy_db["head_triggers"]
    assert _data(path) == legacy_db["data"]
    _healthy(path)
    assert missing_schema_objects(path) == []
    con = _con(path)
    try:
        ws = con.execute("SELECT id, legacy_unclaimed FROM workspace").fetchall()
        assert len(ws) == 1 and ws[0][1] == 1
        assert con.execute("SELECT count(*) FROM workspace_membership").fetchone()[0] == 0
        assert con.execute("SELECT count(*) FROM user_account").fetchone()[0] == 0  # no default account
        for t in OWNED_TABLES + ("idempotency_key",):
            assert con.execute(f"SELECT count(*) FROM {t} WHERE workspace_id IS NOT ?", (ws[0][0],)).fetchone()[0] == 0, t
        seen = set()
        for t in PUBLIC:
            ids = [r[0] for r in con.execute(f"SELECT public_id FROM {t}")]
            assert all(len(i) == 36 and i[14] == "7" for i in ids), t  # UUIDv7
            seen |= set(ids)
            total = con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            assert len(ids) == total
        assert len(seen) == sum(con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in PUBLIC)  # globally unique
        assert con.execute("SELECT count(*) FROM idempotency_key").fetchone()[0] > 0
    finally:
        con.close()


def test_owner_claims_legacy_data_through_the_cli_only(legacy_db):
    path = legacy_db["path"]
    command.upgrade(_cfg(), "head")
    reset_db_state()
    with authed_client() as stranger:  # registering/creating accounts never grants legacy data
        assert stranger.get("/api/v1/coffees", params={"status": "all"}).json()["total"] == 0
    env = {"BEANLOG_DATA_DIR": str(legacy_db["dir"]), "BEANLOG_DATABASE_URL": f"sqlite:///{path}", "PATH": "/usr/bin:/bin"}
    run = subprocess.run(
        [sys.executable, "-m", "app.identity.admin", "claim-legacy", "--email", "owner@example.test", "--password-stdin"],
        input="a long synthetic passphrase\n", capture_output=True, text=True, cwd=BACKEND, env=env,
    )
    assert run.returncode == 0, run.stderr
    assert "a long synthetic passphrase" not in run.stdout + run.stderr
    again = subprocess.run(
        [sys.executable, "-m", "app.identity.admin", "claim-legacy", "--email", "x@example.test", "--password-stdin"],
        input="another synthetic passphrase\n", capture_output=True, text=True, cwd=BACKEND, env=env,
    )
    assert again.returncode == 1 and "no_legacy_workspace" in again.stderr
    reset_db_state()
    with authed_client(email="owner@example.test", password="a long synthetic passphrase") as owner:
        coffees = owner.get("/api/v1/coffees", params={"status": "all", "limit": 200}).json()
        assert coffees["total"] == len(legacy_db["data"]["coffee"])
        bags = owner.get("/api/v1/bags", params={"status": "all", "limit": 200}).json()["items"]
        con = _con(path)
        for bag in bags:  # stock still equals the ledger sum
            total = con.execute("SELECT sum(delta_mg) FROM inventory_event WHERE bag_id=?", (bag["id"],)).fetchone()[0]
            assert bag["remaining_weight_mg"] == total
        con.close()
        assert owner.get("/api/v1/intelligence/overview").status_code == 200


def test_upgrade_failure_rolls_back_everything(legacy_db, monkeypatch):
    """Transactional DDL: a failure half-way through (after columns were added and the
    existing triggers dropped for the backfill) leaves the Phase 6 database untouched."""
    path = legacy_db["path"]
    before_triggers, before_data = _triggers(path), _data(path)
    import app.db.ownership as ownership

    calls = {"n": 0}
    real = ownership.new_public_id

    def flaky():
        calls["n"] += 1
        if calls["n"] == 50:
            raise RuntimeError("simulated crash during backfill")
        return real()

    monkeypatch.setattr(ownership, "new_public_id", flaky)
    with pytest.raises(RuntimeError, match="simulated crash"):
        command.upgrade(_cfg(), "head")
    assert calls["n"] == 50
    con = _con(path)
    try:
        assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == PHASE6
        assert not [r for r in con.execute("PRAGMA table_info(coffee)") if r[1] == "workspace_id"]
        assert con.execute("SELECT count(*) FROM sqlite_master WHERE name='workspace'").fetchone()[0] == 0
    finally:
        con.close()
    assert _triggers(path) == before_triggers
    assert _data(path) == before_data
    _healthy(path)
    monkeypatch.setattr(ownership, "new_public_id", real)
    command.upgrade(_cfg(), "head")  # and it still upgrades cleanly afterwards
    _healthy(path)


# --- database-level isolation (raw connections, no application code) --------------------


@pytest.fixture
def two(migrated_db):
    path = migrated_db.url.database
    con = _con(path)
    con.execute("INSERT INTO workspace (id, public_id, name, kind, legacy_unclaimed, created_at) "
                "VALUES (2, '00000000-0000-7000-8000-000000000002', 'B', 'personal', 0, '2025-01-01')")
    con.commit()
    yield con
    con.close()


U = "substr(lower(hex(randomblob(18))),1,36)"


def _ins(con, table, ws, **cols):
    names = ["workspace_id", *(["public_id"] if table in PUBLIC else []), *cols]
    values = [str(ws), *([U] if table in PUBLIC else []), *(["?"] * len(cols))]
    return con.execute(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join(values)})", tuple(cols.values())).lastrowid


def test_triggers_reject_cross_workspace_references(two):
    con = two
    now = "2026-01-01 00:00:00"
    r1 = _ins(con, "roaster", 1, name="A", is_favorite=0, created_at=now, updated_at=now)
    c1 = _ins(con, "coffee", 1, name="A", is_blend=0, is_favorite=0, created_at=now, updated_at=now)
    e1 = _ins(con, "equipment", 1, category="brewer", name="V60", created_at=now, updated_at=now)
    v1 = _ins(con, "visit", 1, venue_name="Cafe", kind="cafe", visited_on="2026-01-01", is_favorite=0, created_at=now, updated_at=now)
    con.commit()
    attempts = [
        ("coffee", dict(name="B", roaster_id=r1, is_blend=0, is_favorite=0, created_at=now, updated_at=now)),
        ("coffee_tasting_note", dict(coffee_id=c1, note="x", position=0)),
        ("coffee_bag", dict(coffee_id=c1, purchased_weight_mg=1000, created_at=now, updated_at=now)),
        ("recipe", dict(name="R", method="pour_over", coffee_id=c1, origin="original", created_at=now, updated_at=now)),
        ("visit", dict(venue_name="x", kind="cafe", roaster_id=r1, visited_on="2026-01-01", is_favorite=0, created_at=now, updated_at=now)),
        ("cupping_session", dict(title="x", visit_id=v1, held_at=now, blind=0, status="draft", created_at=now, updated_at=now)),
    ]
    for table, cols in attempts:
        with pytest.raises(sqlite3.IntegrityError, match="workspace_isolation_violation"):
            _ins(con, table, 2, **cols)
    # same-workspace references are fine; changing a reference to a foreign row is not
    c2 = _ins(con, "coffee", 2, name="B", is_blend=0, is_favorite=0, created_at=now, updated_at=now)
    with pytest.raises(sqlite3.IntegrityError, match="workspace_isolation_violation"):
        con.execute("UPDATE coffee SET roaster_id=? WHERE id=?", (r1, c2))
    for sql in ("UPDATE coffee SET workspace_id=2 WHERE id=?", "UPDATE coffee SET public_id='x' WHERE id=?"):
        with pytest.raises(sqlite3.IntegrityError, match="workspace_isolation_violation"):
            con.execute(sql, (c1,))
    with pytest.raises(sqlite3.IntegrityError, match="workspace_isolation_violation"):
        con.execute("INSERT INTO roaster (name, is_favorite, created_at, updated_at) VALUES ('x',0,?,?)", (now, now))
    with pytest.raises(sqlite3.IntegrityError, match="workspace_isolation_violation"):
        con.execute(f"INSERT INTO roaster (workspace_id, public_id, name, is_favorite, created_at, updated_at) VALUES (99,{U},'x',0,?,?)", (now, now))
    with pytest.raises(sqlite3.IntegrityError, match="workspace_replace_refused"):
        con.execute(f"INSERT OR REPLACE INTO equipment (id, workspace_id, public_id, category, name, created_at, updated_at) VALUES (?,2,{U},'brewer','stolen',?,?)", (e1, now, now))
    with pytest.raises(sqlite3.IntegrityError, match="workspace_undeletable"):
        con.execute("DELETE FROM workspace WHERE id=2")
    # deleting a parent with ON DELETE SET NULL still works inside one workspace
    v = _ins(con, "visit", 1, venue_name="Roastery", kind="roastery", roaster_id=r1, visited_on="2026-01-01",
             is_favorite=0, created_at=now, updated_at=now)
    con.execute("DELETE FROM roaster WHERE id=?", (r1,))  # SET NULL fires the update trigger: allowed
    assert con.execute("SELECT roaster_id FROM visit WHERE id=?", (v,)).fetchone()[0] is None
    con.rollback()


def test_required_isolation_objects_exist(migrated_db):
    path = migrated_db.url.database
    con = _con(path)
    names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('trigger','index')")}
    con.close()
    assert set(REQUIRED_TRIGGERS) <= names and set(REQUIRED_INDEXES) <= names
    assert missing_schema_objects(Path(path)) == []
    con = _con(path)
    con.execute("DROP TRIGGER trg_coffee_bag_workspace_insert")
    con.commit()
    con.close()
    assert missing_schema_objects(Path(path)) == ["trigger trg_coffee_bag_workspace_insert"]


def test_no_metadata_drift_for_any_model(migrated_db):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from app.db.base import Base
    import app.brewing.models, app.identity.models, app.inventory.models, app.library.models  # noqa: F401,E401
    import app.photos.models, app.sensory.models  # noqa: F401,E401

    with migrated_db.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


def test_downgrade_refuses_to_merge_workspaces(two):
    """M3: with records in two workspaces the single-user schema would merge them."""
    now = "2026-01-01 00:00:00"
    _ins(two, "roaster", 1, name="A", is_favorite=0, created_at=now, updated_at=now)
    _ins(two, "roaster", 2, name="B", is_favorite=0, created_at=now, updated_at=now)
    two.commit()
    with pytest.raises(RuntimeError, match="merge private data"):
        command.downgrade(_cfg(), PHASE6)
    con = _con(two.execute("PRAGMA database_list").fetchone()[2])
    assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == HEAD
    assert con.execute("SELECT count(*) FROM roaster").fetchone()[0] == 2
    con.close()
