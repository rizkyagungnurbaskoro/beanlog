"""Migration c4f1a2b9d3e7 (sync substrate) on synthetic data only (Phase 7C, scenario 19).

The preview demo is seeded at head, taken back to the identity revision (which drops the
sync tables and triggers but keeps every domain row), then upgraded again exactly as an
existing database would be. The backfill must give every existing entity one change,
with gapless revisions, and leave every domain row byte-for-byte unchanged.
"""

import sqlite3

import pytest
from alembic import command
from alembic.config import Config

from app.core.config import get_settings
from app.db.session import reset_db_state
from app.devtools import preview
from app.ops.schema import missing_schema_objects
from app.sync.schema_checks import NEW_TABLES, REQUIRED_TRIGGERS
from tests.test_identity_migration import BACKEND, _data, _healthy

pytestmark = pytest.mark.sqlite_only("SQLite migration history; PostgreSQL: tests/test_pg_migrations.py")

IDENTITY = "9b2f6d1c7e45"
SYNC = "c4f1a2b9d3e7"
ENTITIES = {"roaster": "roaster", "coffee": "coffee", "coffee_bag": "bag", "equipment": "equipment",
            "recipe": "recipe", "recipe_version": "recipe_version", "brew_session": "brew"}


def _cfg() -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    return cfg


def _con(path) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys=ON")
    return con


@pytest.fixture
def seeded(tmp_path, monkeypatch):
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
    return target / "beanlog.db"


def test_downgrade_then_upgrade_backfills_and_preserves(seeded):
    path = seeded
    before = _data(path)
    command.downgrade(_cfg(), IDENTITY)
    con = _con(path)
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert not tables & set(NEW_TABLES)
    assert not [r for r in con.execute("SELECT name FROM sqlite_master WHERE type='trigger'") if "_sync_" in r[0]]
    con.close()
    assert _data(path) == before
    command.upgrade(_cfg(), "head")
    assert _data(path) == before
    _healthy(path)
    assert missing_schema_objects(path) == []
    con = _con(path)
    try:
        names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        assert set(REQUIRED_TRIGGERS) <= names
        total = 0
        for table, etype in ENTITIES.items():
            n = con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            got = con.execute("SELECT count(*) FROM sync_change WHERE entity_type=? AND deleted=0", (etype,)).fetchone()[0]
            assert got == n, table
            missing = con.execute(f"SELECT count(*) FROM {table} t WHERE NOT EXISTS (SELECT 1 FROM sync_change c "
                                  f"WHERE c.entity_type=? AND c.entity_public_id=t.public_id)", (etype,)).fetchone()[0]
            assert missing == 0, table
            total += n
        assert total > 20  # the demo is a realistic dataset, not an empty shell
        for ws, last, floor in con.execute("SELECT workspace_id, last_rev, floor_rev FROM sync_workspace_state"):
            revs = [r[0] for r in con.execute("SELECT rev FROM sync_change WHERE workspace_id=? ORDER BY rev", (ws,))]
            assert revs == list(range(1, last + 1)) and floor == 0
        # Capture is live after the upgrade.
        last = con.execute("SELECT last_rev FROM sync_workspace_state").fetchone()[0]
        con.execute("UPDATE coffee SET personal_notes='after upgrade' WHERE id=(SELECT min(id) FROM coffee)")
        con.commit()
        assert con.execute("SELECT last_rev FROM sync_workspace_state").fetchone()[0] == last + 1
    finally:
        con.close()


def test_downgrade_refuses_when_sync_data_exists(seeded):
    con = _con(seeded)
    ws, coffee = con.execute("SELECT workspace_id, id FROM coffee LIMIT 1").fetchone()
    con.execute("INSERT INTO brew_observation (workspace_id, public_id, origin, stock_status, coffee_id, coffee_name,"
                " dose_mg, brewed_at, tags, created_at, updated_at) VALUES (?, '01900000-0000-7000-8000-00000000abcd',"
                " 'mobile', 'not_tracked', ?, 'x', 18000, '2026-01-01 00:00:00.000000', '[]',"
                " '2026-01-01 00:00:00.000000', '2026-01-01 00:00:00.000000')", (ws, coffee))
    con.commit()
    con.close()
    before = _data(seeded)
    with pytest.raises(Exception, match="brew_observation"):
        command.downgrade(_cfg(), IDENTITY)
    con = _con(seeded)
    assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == SYNC  # 7E was downgraded (committed) before this revision refused
    assert con.execute("SELECT count(*) FROM brew_observation").fetchone()[0] == 1
    con.close()
    assert _data(seeded) == before


def test_sync_integrity_triggers_on_sqlite(seeded):
    con = _con(seeded)
    ws, coffee = con.execute("SELECT workspace_id, id FROM coffee LIMIT 1").fetchone()
    con.execute("INSERT INTO brew_observation (workspace_id, public_id, origin, stock_status, coffee_id, coffee_name,"
                " dose_mg, brewed_at, tags, created_at, updated_at) VALUES (?, '01900000-0000-7000-8000-00000000abce',"
                " 'mobile', 'not_tracked', ?, 'x', 18000, '2026-01-01 00:00:00.000000', '[]',"
                " '2026-01-01 00:00:00.000000', '2026-01-01 00:00:00.000000')", (ws, coffee))
    obs = con.execute("SELECT max(id) FROM brew_observation").fetchone()[0]
    for sql, token in [
        ("UPDATE brew_observation SET dose_mg=1 WHERE id=?", "observation_immutable"),
        ("UPDATE brew_observation SET stock_status='pending' WHERE id=?", "observation_immutable"),
        ("DELETE FROM brew_observation WHERE id=?", "observation_undeletable"),
        ("UPDATE brew_observation SET public_id='01900000-0000-7000-8000-00000000ffff' WHERE id=?", "workspace_isolation"),
    ]:
        with pytest.raises(sqlite3.IntegrityError, match=token):
            con.execute(sql, (obs,))
    con.execute("UPDATE brew_observation SET note='fine' WHERE id=?", (obs,))
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("INSERT INTO brew_observation (workspace_id, public_id, origin, stock_status, coffee_id, coffee_name,"
                    " dose_mg, brewed_at, tags, created_at, updated_at) VALUES (?, 'not-a-uuid', 'mobile', 'not_tracked',"
                    " ?, 'x', 18000, '2026-01-01 00:00:00.000000', '[]', '2026-01-01 00:00:00.000000',"
                    " '2026-01-01 00:00:00.000000')", (ws, coffee))
    con.rollback()
    con.close()


def _bootstrap_by_entity(path) -> dict:
    """The full bootstrap a device would download, through the real API, keyed by
    (type, id), with the revision numbers removed (a backfill may renumber them)."""
    from fastapi.testclient import TestClient

    from app.main import app
    from tests.sync_helpers import drain

    reset_db_state()
    creds = dict(line.split(": ", 1) for line in (path.parent / preview.CREDENTIALS).read_text().splitlines() if ": " in line)
    with TestClient(app) as c:
        r = c.post("/api/v1/auth/login", headers={"X-BeanLog-CSRF": "1"}, json={
            "email": creds["email"], "password": creds["password"], "client": "mobile", "device_label": "S19"})
        assert r.status_code == 200, r.text
        c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        changes, _, _ = drain(c, limit=7)  # small pages: the backfilled feed is paged like any other
        c.post("/api/v1/auth/logout")
    out = {}
    for ch in changes:
        assert not ch["deleted"], ch
        key = (ch["type"], ch["id"])
        assert key not in out, f"{key} delivered twice in one bootstrap"
        data = dict(ch["data"])
        data.pop("rev")
        out[key] = data
    reset_db_state()
    return out


def test_s19_bootstrap_after_upgrade_reproduces_every_existing_entity(seeded):
    """Scenario 19, migration fidelity as a device sees it (Phase 7D follow-up).

    The original test proves the rows and the change log; this one proves what a device
    downloads. A bootstrap taken after the database was migrated forward from the identity
    schema must contain exactly the entities, and exactly the values (stock balances,
    tasting notes, preferred recipes, review and recipe links included), of a bootstrap
    taken before. Cursor-expiry and compaction tests do not cover this path.
    """
    before = _bootstrap_by_entity(seeded)
    assert {t for t, _ in before} >= {"roaster", "coffee", "bag", "equipment", "recipe", "recipe_version", "brew"}
    command.downgrade(_cfg(), IDENTITY)
    reset_db_state()
    command.upgrade(_cfg(), "head")
    after = _bootstrap_by_entity(seeded)
    assert after.keys() == before.keys()
    for key in before:
        assert after[key] == before[key], key
    con = _con(seeded)
    try:
        # Stock the device sees is the ledger balance, bag by bag.
        ledger = dict(con.execute("SELECT b.public_id, coalesce(sum(e.delta_mg), 0) FROM coffee_bag b "
                                  "LEFT JOIN inventory_event e ON e.bag_id = b.id GROUP BY b.public_id"))
        bags = {i: d["remaining_mg"] for (t, i), d in after.items() if t == "bag"}
        assert bags == ledger and any(v > 0 for v in bags.values())
        # Every owned entity row is delivered, and nothing else.
        for table, etype in ENTITIES.items():
            ids = {r[0] for r in con.execute(f"SELECT public_id FROM {table}")}
            assert ids == {i for (t, i) in after if t == etype}, table
    finally:
        con.close()
