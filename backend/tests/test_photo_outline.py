"""The six-point bag outline of a photograph: API, validation, migration, backup and export."""

import json
import shutil
import sqlite3
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from alembic import command, op
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine import make_url

from app.core.config import BACKEND_DIR, get_settings
from app.db.ownership import mark_system
from app.db.session import get_admin_session_factory, reset_db_state
from app.ops import account_portability as portability
from app.ops import pg_import
from app.ops.backup import backup, restore
from app.ops.schema import alembic_config
from app.photos import service as photo_service
from app.photos.schemas import PhotoRead
from tests.helpers import make_coffee
from tests.test_photos import P, png, upload

BEFORE, REVISION = "e7b2c9d4a186", "a3c9e1f47b20"
OUTLINE = [{"x": x, "y": y} for x, y in ((0, 0.1), (0.9, 0.1), (1, 0.4), (0.95, 1), (0.05, 1), (0.0, 0.4))]


def _photo(api):
    coffee = make_coffee(api)
    r = upload(api, coffee["id"], png())
    assert r.status_code == 201, r.text
    return r.json()


def test_photo_outline_is_empty_until_set_then_read_everywhere_and_cleared(api):
    photo = _photo(api)
    url = f"{P}/{photo['id']}"
    assert photo["outline"] is None
    r = api.patch(url, json={"outline": OUTLINE})
    assert r.status_code == 200, r.text
    assert r.json()["outline"] == OUTLINE
    assert api.get(url).json()["outline"] == OUTLINE
    listed = api.get(f"/api/v1/coffees/{photo['coffee_id']}/photos").json()["items"]
    assert listed[0]["outline"] == OUTLINE
    # A change that does not name the outline keeps it; the file is never touched.
    assert api.patch(url, json={"kind": "label"}).json()["outline"] == OUTLINE
    assert api.get(photo["file_url"]).content == png()
    assert api.patch(url, json={"outline": None}).json()["outline"] is None


@pytest.mark.parametrize("sent", [OUTLINE, None])
def test_photo_outline_answer_is_what_that_request_saved(api, monkeypatch, sent):
    """Another tab saves right after this request commits: the answer must not be theirs."""
    url = f"{P}/{_photo(api)['id']}"
    theirs = [{"x": p["x"] / 2, "y": p["y"] / 2} for p in OUTLINE]
    commit, raced = photo_service.commit, []

    def commit_then_lose_the_race(db):
        commit(db)
        if not raced:
            raced.append(True)
            assert api.patch(url, json={"outline": theirs}).status_code == 200

    monkeypatch.setattr(photo_service, "commit", commit_then_lose_the_race)
    r = api.patch(url, json={"outline": sent})
    assert r.status_code == 200, r.text
    assert raced and r.json()["outline"] == sent
    assert api.get(url).json()["outline"] == theirs


@pytest.mark.parametrize(
    "outline",
    [
        OUTLINE[:5],
        [*OUTLINE, OUTLINE[0]],
        [],
        "0,0",
        [*OUTLINE[:5], {"x": 1.01, "y": 0}],
        [*OUTLINE[:5], {"x": 0, "y": -0.01}],
        [*OUTLINE[:5], {"x": "0.5", "y": 0}],
        [*OUTLINE[:5], {"x": True, "y": 0}],
        [*OUTLINE[:5], {"x": None, "y": 0}],
        [*OUTLINE[:5], {"x": 0}],
        [*OUTLINE[:5], {"x": 0, "y": 0, "z": 0}],
        [*OUTLINE[:5], [0, 0]],
    ],
)
def test_photo_outline_rejects_bad_input_and_keeps_the_saved_one(api, outline):
    url = f"{P}/{_photo(api)['id']}"
    assert api.patch(url, json={"outline": OUTLINE}).status_code == 200
    r = api.patch(url, json={"outline": outline})
    assert r.status_code == 422, r.text
    assert api.get(url).json()["outline"] == OUTLINE


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_photo_outline_rejects_numbers_that_are_not_finite(api, value):
    url = f"{P}/{_photo(api)['id']}"
    body = json.dumps({"outline": OUTLINE}).replace("0.95", value)
    r = api.patch(url, content=body, headers={"Content-Type": "application/json"})
    assert r.status_code == 422, r.text
    assert api.get(url).json()["outline"] is None


def test_photo_outline_of_a_missing_photo_is_404(api):
    r = api.patch(f"{P}/999", json={"outline": OUTLINE})
    assert r.status_code == 404, r.text


@pytest.mark.sqlite_only("the SQLite migration history; the PostgreSQL revision refuses downgrade")
def test_photo_outline_migration_keeps_rows_and_triggers_up_and_down(tmp_path):
    path = tmp_path / "m.db"
    cfg = Config(str(alembic_config().config_file_name))
    cfg.attributes["configure_logger"] = False
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")

    def state():
        con = sqlite3.connect(path)
        try:
            return (
                [r[1] for r in con.execute("PRAGMA table_info(coffee_photo)")],
                {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='coffee_photo'")},
            )
        finally:
            con.close()

    command.upgrade(cfg, BEFORE)
    columns, triggers = state()
    assert "outline" not in columns and "trg_coffee_photo_immutable" in triggers
    command.upgrade(cfg, REVISION)
    assert state() == ([*columns, "outline"], triggers)
    command.downgrade(cfg, BEFORE)
    assert state() == (columns, triggers)
    command.upgrade(cfg, REVISION)
    assert state() == ([*columns, "outline"], triggers)


@pytest.mark.sqlite_only("SQLite file backup and restore; PostgreSQL uses pg_dump")
def test_photo_outline_survives_backup_restore_and_account_export(api, tmp_path):
    photo = _photo(api)
    assert api.patch(f"{P}/{photo['id']}", json={"outline": OUTLINE}).status_code == 200
    stored = [[p["x"], p["y"]] for p in OUTLINE]

    source = tmp_path / "source"  # the layout backup expects: the database beside photos/
    source.mkdir()
    shutil.copyfile(make_url(get_settings().resolved_database_url).database, source / "beanlog.db")
    shutil.copytree(get_settings().resolved_data_dir / "photos", source / "photos")
    out = backup(source, tmp_path / "backups", image="test")
    target = tmp_path / "restore"
    target.mkdir()
    restore(out, target, require_mount=False)
    con = sqlite3.connect(target / "beanlog.db")
    try:
        assert json.loads(con.execute("SELECT outline FROM coffee_photo").fetchone()[0]) == stored
        workspace = con.execute("SELECT workspace_id FROM coffee_photo").fetchone()[0]
    finally:
        con.close()

    reset_db_state()
    db = get_admin_session_factory()()
    mark_system(db)  # operator session, as export_account uses
    try:
        tables, _ = portability.collect_export(db, workspace)
    finally:
        db.close()
    assert json.loads(tables["coffee_photo"][0]["outline"]) == stored


def test_photo_outline_postgresql_revision_adds_the_column_and_refuses_downgrade(monkeypatch):
    """The SQLite twin goes up and down (above). PostgreSQL revisions are never downgraded."""
    script = ScriptDirectory.from_config(Config(str(BACKEND_DIR / "alembic.ini"), ini_section="postgresql"))
    revision = script.get_revision("b5d2f8a16c43").module
    sent: list[str] = []
    monkeypatch.setattr(op, "execute", sent.append)
    revision.upgrade()
    with pytest.raises(RuntimeError, match="(?i)restore a backup"):
        revision.downgrade()
    assert sent == ["ALTER TABLE coffee_photo ADD COLUMN outline text"]


@pytest.mark.sqlite_only("reads the SQLite source file the importer reads")
def test_photo_outline_is_carried_by_the_import_rows_and_reads_back(api):
    """The importer's own row reader over a real source database, with the column types the
    migrated PostgreSQL table reports. The server side of the import is in test_pg_import.py."""
    photo = _photo(api)
    assert api.patch(f"{P}/{photo['id']}", json={"outline": OUTLINE}).status_code == 200
    types = {"INTEGER": "bigint", "BOOLEAN": "boolean", "DATETIME": "timestamp with time zone",
             "VARCHAR(36)": "uuid"}
    src = sqlite3.connect(make_url(get_settings().resolved_database_url).database)
    try:
        cols = [(r[1], types.get(r[2].upper(), "text")) for r in src.execute("PRAGMA table_info(coffee_photo)")]
        rows = pg_import._read_rows(src, "coffee_photo", cols, ["id"], datetime.now(timezone.utc))
    finally:
        src.close()
    imported = dict(zip([name for name, _ in cols], rows[0]))
    assert [p.model_dump() for p in PhotoRead.model_validate(SimpleNamespace(**imported)).outline] == OUTLINE
