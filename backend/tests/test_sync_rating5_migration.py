"""Migration d6a3f8c1e592 (Brew Bench 1-5 stars, Phase 7E) on synthetic data only.

``brew_observation`` is rebuilt on SQLite to lift ``rating_5_import_only``. The rebuild must
keep every row, the AUTOINCREMENT counter, every index and trigger (the immutability trigger
with its new column list), and the RESTRICT reference from ``brew_template_run``.
"""

import sqlite3

import pytest
from alembic import command

from app.ops.schema import missing_schema_objects
from app.sync.schema_checks import REQUIRED_TRIGGERS
from tests.test_identity_migration import _data, _healthy
from tests.test_sync_migration import _cfg, seeded  # noqa: F401 (fixture)

pytestmark = pytest.mark.sqlite_only("SQLite table rebuild; PostgreSQL: tests/test_pg_migrations.py")

SYNC = "c4f1a2b9d3e7"
T = "'2026-01-01 00:00:00.000000'"


def _con(path) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys=ON")
    return con


def _observation(con, ws, coffee, *, obs_id=None, public, rating=None, dose=18000) -> int:
    cols = "workspace_id, public_id, origin, stock_status, coffee_id, coffee_name, dose_mg, brewed_at, rating_5, tags, created_at, updated_at"
    vals = f"?, ?, 'mobile', 'not_tracked', ?, 'x', ?, {T}, ?, '[\"peach\"]', {T}, {T}"
    args = [ws, public, coffee, dose, rating]
    if obs_id is not None:
        cols, vals, args = "id, " + cols, "?, " + vals, [obs_id, *args]
    cur = con.execute(f"INSERT INTO brew_observation ({cols}) VALUES ({vals})", args)
    return cur.lastrowid


def _rows(con):
    return con.execute("SELECT * FROM brew_observation ORDER BY id").fetchall()


def _objects(con):
    return {r[0]: r[1] for r in con.execute(
        "SELECT name, sql FROM sqlite_master WHERE tbl_name='brew_observation' AND sql IS NOT NULL")}


def _table_sql(con) -> str:
    return con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='brew_observation'").fetchone()[0]


def test_rebuild_keeps_rows_counter_references_and_triggers(seeded):
    path = seeded
    command.downgrade(_cfg(), SYNC)
    con = _con(path)
    ws, coffee = con.execute("SELECT workspace_id, id FROM coffee LIMIT 1").fetchone()
    first = _observation(con, ws, coffee, obs_id=500, public="01900000-0000-7000-8000-000000000501")
    _observation(con, ws, coffee, public="01900000-0000-7000-8000-000000000502")
    con.execute("INSERT INTO brew_template_run (workspace_id, observation_id, template_id, engine_version, inputs_json,"
                f" calculated_json, created_at) VALUES (?, ?, 'hoffmann', 1, '{{}}', '{{}}', {T})", (ws, first))
    con.commit()
    rows, objects = _rows(con), _objects(con)
    seq = con.execute("SELECT seq FROM sqlite_sequence WHERE name='brew_observation'").fetchone()[0]
    assert seq == 501
    con.close()
    domain = _data(path)

    command.upgrade(_cfg(), "head")
    con = _con(path)
    try:
        assert _rows(con) == rows
        assert _data(path) == domain
        after = _objects(con)
        assert set(after) == set(objects)
        changed = {n for n in objects if objects[n] != after[n]}
        assert changed == {"brew_observation", "trg_brew_observation_immutable"}
        lifted = "\tCONSTRAINT ck_brew_observation_rating_5_import_only CHECK (origin = 'import' OR rating_5 IS NULL),\n"
        assert lifted in objects["brew_observation"]
        assert after["brew_observation"] == objects["brew_observation"].replace(lifted, "")
        assert "rating_5" not in after["trg_brew_observation_immutable"]
        assert con.execute("SELECT seq FROM sqlite_sequence WHERE name='brew_observation'").fetchone()[0] == 501
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        # The RESTRICT reference still points at the rebuilt table.
        with pytest.raises(sqlite3.IntegrityError):
            con.execute("INSERT INTO brew_template_run (workspace_id, observation_id, template_id, engine_version,"
                        f" inputs_json, calculated_json, created_at) VALUES (?, 999999, 'hoffmann', 1, '{{}}', '{{}}', {T})", (ws,))
        con.rollback()
        # Mobile stars are now storable and editable, and capture still bumps the feed.
        last = con.execute("SELECT last_rev FROM sync_workspace_state WHERE workspace_id=?", (ws,)).fetchone()[0]
        con.execute("UPDATE brew_observation SET rating_5=4 WHERE id=?", (first,))
        con.commit()
        assert con.execute("SELECT last_rev FROM sync_workspace_state WHERE workspace_id=?", (ws,)).fetchone()[0] == last + 1
        # Observed values stay immutable; observations stay undeletable.
        with pytest.raises(sqlite3.IntegrityError, match="observation_immutable"):
            con.execute("UPDATE brew_observation SET dose_mg=1 WHERE id=?", (first,))
        con.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="observation_undeletable"):
            con.execute("DELETE FROM brew_observation WHERE id=?", (first,))
        con.rollback()
        # A new row never reuses an id.
        new = _observation(con, ws, coffee, public="01900000-0000-7000-8000-000000000503", rating=5)
        con.commit()
        assert new == 502
        con.execute("UPDATE brew_observation SET rating_5=NULL WHERE id IN (?, ?)", (first, new))
        con.commit()
    finally:
        con.close()
    _healthy(path)
    assert missing_schema_objects(path) == []
    names = {r[0] for r in _con(path).execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
    assert set(REQUIRED_TRIGGERS) <= names


def test_downgrade_refuses_to_drop_ratings_then_round_trips(seeded):
    path = seeded
    con = _con(path)
    ws, coffee = con.execute("SELECT workspace_id, id FROM coffee LIMIT 1").fetchone()
    obs = _observation(con, ws, coffee, public="01900000-0000-7000-8000-000000000601", rating=3)
    con.commit()
    con.close()
    with pytest.raises(Exception, match="1-5 star"):
        command.downgrade(_cfg(), SYNC)
    con = _con(path)
    con.execute("UPDATE brew_observation SET rating_5=NULL WHERE id=?", (obs,))
    session = con.execute("SELECT session_id FROM brew_review LIMIT 1").fetchone()
    if session:
        con.execute("UPDATE brew_review SET rating_5=2 WHERE session_id=?", session)
    con.commit()
    con.close()
    if session:
        with pytest.raises(Exception, match="1-5 star"):
            command.downgrade(_cfg(), SYNC)
        con = _con(path)
        con.execute("UPDATE brew_review SET rating_5=NULL")
        con.commit()
        con.close()
    rows = _rows(_con(path))
    command.downgrade(_cfg(), SYNC)
    con = _con(path)
    assert _rows(con) == rows
    with pytest.raises(sqlite3.IntegrityError):  # the import-only CHECK is back
        con.execute("UPDATE brew_observation SET rating_5=1 WHERE id=?", (obs,))
    con.close()
    command.upgrade(_cfg(), "head")
    _healthy(path)
    assert missing_schema_objects(path) == []
