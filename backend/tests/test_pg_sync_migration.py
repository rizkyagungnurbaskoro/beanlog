"""Scenario 19 on PostgreSQL: migration fidelity of the sync substrate (Phase 7D follow-up).

PostgreSQL refuses a downgrade, so the existing database is built the way a real one was:
migrated to the Phase 7B baseline (identity, no sync), seeded with the synthetic preview
demo through the application, then upgraded to the sync head exactly as a deployment would.
The backfill must leave every domain row unchanged, give every existing entity exactly one
gapless revision, and a device bootstrap must then deliver every entity once with its
values (stock = ledger balance). Synthetic data only, on the disposable cluster.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.db.session import reset_db_state
from app.devtools import preview
from app.main import app
from tests.conftest import use_pg_database
from tests.sync_helpers import drain

pytestmark = pytest.mark.postgresql_only("PostgreSQL migration history; SQLite: tests/test_sync_migration.py")

BASELINE = "7b1e0c4a9d20"
ENTITIES = {"roaster": "roaster", "coffee": "coffee", "coffee_bag": "bag", "equipment": "equipment",
            "recipe": "recipe", "recipe_version": "recipe_version", "brew_session": "brew"}
DOMAIN = tuple(ENTITIES) + ("coffee_tasting_note", "inventory_event", "brew_review", "recipe_step",
                            "coffee_preferred_recipe", "tasting", "cupping_session", "visit")


def _rows(url: str) -> dict:
    eng = create_engine(url, poolclass=NullPool)
    try:
        with eng.connect() as conn:
            conn.execute(text("SET LOCAL row_security = off"))
            out = {}
            for t in DOMAIN:
                # brew_review.rating_5 (7E, 9e4b7a2d6c15) is added after this revision's snapshot.
                out[t] = sorted(tuple(str(v) for k, v in r._mapping.items() if not (t == "brew_review" and k == "rating_5"))
                                for r in conn.execute(text(f"SELECT * FROM {t}")))
            return out
    finally:
        eng.dispose()


def _admin(pg_cluster, name: str):
    from sqlalchemy.engine import make_url

    return make_url(pg_cluster.admin_url).set(database=name).render_as_string(hide_password=False).replace(
        "postgresql+psycopg://", "postgresql://")


def _copy_baseline_tables(pg_cluster, source: str, target: str) -> None:
    """Copy every row of every table the baseline schema has (its own columns only) from
    ``source`` (seeded at head by the real application) into ``target`` (at the baseline).
    Superuser COPY with ``session_replication_role = replica`` on the disposable cluster:
    the rows are already consistent, so the copy is a faithful pre-7C database."""
    import psycopg

    with psycopg.connect(_admin(pg_cluster, source)) as src, psycopg.connect(_admin(pg_cluster, target)) as dst:
        tables = [r[0] for r in dst.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename <> 'alembic_version'")]
        dst.execute("SET session_replication_role = replica")
        for t in tables:
            cols = [r[0] for r in dst.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name=%s "
                "ORDER BY ordinal_position", (t,))]
            collist = ", ".join(f'"{c}"' for c in cols)
            with src.cursor().copy(f"COPY {t} ({collist}) TO STDOUT") as out, \
                    dst.cursor().copy(f"COPY {t} ({collist}) FROM STDIN") as inp:
                for block in out:
                    inp.write(block)
        for seq, table, col in dst.execute(
            "SELECT s.relname, t.relname, a.attname FROM pg_class s JOIN pg_depend d ON d.objid = s.oid "
            "JOIN pg_class t ON t.oid = d.refobjid JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = d.refobjsubid "
            "WHERE s.relkind = 'S'").fetchall():
            dst.execute(f"SELECT setval('{seq}', coalesce((SELECT max({col}) FROM {table}), 0) + 1, false)")
        dst.commit()


@pytest.fixture
def preview_dbs(pg_cluster, monkeypatch, tmp_path):
    names = [f"beanlog_preview_s19_{uuid.uuid4().hex[:8]}" for _ in range(2)]
    for n in names:
        pg_cluster.create_database(n)
    data_dir = tmp_path / "preview"
    data_dir.mkdir()
    monkeypatch.setenv("BEANLOG_DATA_DIR", str(data_dir))
    yield names, data_dir
    reset_db_state()
    for n in names:
        pg_cluster.drop_database(n)


def test_s19_backfill_on_postgresql_preserves_rows_and_bootstraps_every_entity(pg_cluster, preview_dbs, monkeypatch):
    (seed_db, name), data_dir = preview_dbs
    pg_cluster.migrate(seed_db)
    use_pg_database(monkeypatch, pg_cluster, seed_db)
    preview.init()
    preview.seed()
    reset_db_state()
    pg_cluster.migrate(name, BASELINE)
    _copy_baseline_tables(pg_cluster, seed_db, name)
    use_pg_database(monkeypatch, pg_cluster, name)
    owner = _admin(pg_cluster, name).replace("postgresql://", "postgresql+psycopg://")
    before = _rows(owner)
    assert sum(len(before[t]) for t in ENTITIES) > 20  # a realistic dataset, not an empty shell
    pg_cluster.migrate(name)  # 8c2d5e7f1a30: sync substrate with backfill
    reset_db_state()
    assert _rows(owner) == before

    eng = create_engine(owner, poolclass=NullPool)
    try:
        with eng.connect() as conn:
            conn.execute(text("SET LOCAL row_security = off"))
            for table, etype in ENTITIES.items():
                ids = {str(r[0]) for r in conn.execute(text(f"SELECT public_id FROM {table}"))}
                got = {str(r[0]) for r in conn.execute(text(
                    "SELECT entity_public_id FROM sync_change WHERE entity_type=:t AND deleted = 0"), {"t": etype})}
                assert got == ids, table
            for ws, last, floor in conn.execute(text("SELECT workspace_id, last_rev, floor_rev FROM sync_workspace_state")):
                revs = [r[0] for r in conn.execute(text(
                    "SELECT rev FROM sync_change WHERE workspace_id=:w ORDER BY rev"), {"w": ws})]
                assert revs == list(range(1, last + 1)) and floor == 0
            ledger = {str(i): int(v) for i, v in conn.execute(text(
                "SELECT b.public_id, coalesce(sum(e.delta_mg), 0) FROM coffee_bag b "
                "LEFT JOIN inventory_event e ON e.bag_id = b.id GROUP BY b.public_id"))}
            names = {str(r[0]): r[1] for r in conn.execute(text("SELECT public_id, name FROM coffee"))}
    finally:
        eng.dispose()

    creds = dict(line.split(": ", 1) for line in (data_dir / preview.CREDENTIALS).read_text().splitlines() if ": " in line)
    with TestClient(app) as c:
        r = c.post("/api/v1/auth/login", headers={"X-BeanLog-CSRF": "1"}, json={
            "email": creds["email"], "password": creds["password"], "client": "mobile", "device_label": "S19"})
        assert r.status_code == 200, r.text
        c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        changes, _, pages = drain(c, limit=7)
    assert pages > 1
    keys = [(ch["type"], ch["id"]) for ch in changes]
    assert len(keys) == len(set(keys)), "an entity was delivered twice"
    by_type: dict[str, dict] = {}
    for ch in changes:
        by_type.setdefault(ch["type"], {})[ch["id"]] = ch["data"]
    assert {i: d["remaining_mg"] for i, d in by_type["bag"].items()} == ledger
    assert {i: d["name"] for i, d in by_type["coffee"].items()} == names
    for table, etype in ENTITIES.items():
        assert len(by_type.get(etype, {})) == len(before[table]), table
    assert any(v > 0 for v in ledger.values())
