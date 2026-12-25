"""SQLite -> PostgreSQL transfer (app.ops.pg_import), with synthetic data only.

The source is built by running the real application on SQLite (two accounts, an
unclaimed legacy workspace, ledger, brews, blind cupping, visits, photos, sessions and an
open invite). The target is a fresh database on the disposable cluster.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.db.session import get_admin_session_factory, reset_db_state
from app.identity import service as identity
from app.main import app
from app.ops import pg_import, pg_schema
from app.ops.pg_import import ImportRefused, VerificationFailed
from tests import dbraw
from tests.auth_helpers import CSRF, PASSWORD, login
from tests.helpers import make_coffee
from tests.inv_helpers import B, consume, mk_bag, post
from tests.test_photos import png

pytestmark = pytest.mark.postgresql_only

BACKEND = Path(__file__).resolve().parents[1]
ROLE_ENV = ("BEANLOG_DATABASE_URL", "BEANLOG_ADMIN_DATABASE_URL", "BEANLOG_MIGRATION_DATABASE_URL")


def _use_sqlite(monkeypatch, data: Path) -> Path:
    db = data / "beanlog.db"
    for k in ROLE_ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BEANLOG_DATA_DIR", str(data))
    monkeypatch.setenv("BEANLOG_DATABASE_URL", f"sqlite:///{db}")
    get_settings.cache_clear()
    reset_db_state()
    return db


def _use_pg(monkeypatch, cluster, name: str, data: Path) -> None:
    monkeypatch.setenv("BEANLOG_DATA_DIR", str(data))
    monkeypatch.setenv("BEANLOG_DATABASE_URL", cluster.url("beanlog_app", name))
    monkeypatch.setenv("BEANLOG_ADMIN_DATABASE_URL", cluster.url("beanlog_maint", name))
    monkeypatch.setenv("BEANLOG_MIGRATION_DATABASE_URL", cluster.url("beanlog_owner", name))
    get_settings.cache_clear()
    reset_db_state()


@pytest.fixture(scope="module")
def source(tmp_path_factory, pg_cluster):
    """A SQLite deployment built through the application; returns facts to compare."""
    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("source")
    data = root / "data"
    data.mkdir()
    saved = {k: os.environ.get(k) for k in (*ROLE_ENV, "BEANLOG_DATA_DIR")}
    try:
        db = _use_sqlite(mp, data)
        cfg = Config(str(BACKEND / "alembic.ini"))
        cfg.attributes["configure_logger"] = False
        command.upgrade(cfg, "head")
        con = sqlite3.connect(db)
        con.execute("INSERT INTO workspace (public_id, name, kind, legacy_unclaimed, created_at) VALUES"
                    " ('00000000-0000-7000-8000-00000000a001', 'Legacy', 'personal', 1, '2024-01-01 00:00:00.000000')")
        legacy_ws = con.execute("SELECT id FROM workspace WHERE legacy_unclaimed = 1").fetchone()[0]
        con.execute("INSERT INTO roaster (workspace_id, public_id, name, is_favorite, created_at, updated_at) VALUES"
                    " (?, '00000000-0000-7000-8000-00000000a002', 'Legacy roaster', 0,"
                    " '2024-01-01 00:00:00.000000', '2024-01-01 00:00:00.000000')", (legacy_ws,))
        con.commit()
        con.close()
        db_ = __import__("app.db.session", fromlist=["x"]).get_session_factory()()
        for email in ("alice@example.test", "bob@example.test"):
            identity.create_account(db_, email, PASSWORD)
        invite = identity.create_invite(db_, note="open invite")
        db_.close()
        facts: dict = {"legacy_ws": legacy_ws, "invite": invite}
        with TestClient(app, headers=CSRF) as a:
            login(a, "alice@example.test")
            coffee = make_coffee(a, "Kenya AA", tasting_notes=["blackcurrant", "tomato"])
            bag = mk_bag(a, coffee["id"], 250_000, purchased_on="2026-03-01", roast_date="2026-02-20",
                         price="100000000000.00", currency="USD")["bag"]
            consume(a, bag["id"], 18_000)
            draft = post(a, "/api/v1/brews", {"bag_id": bag["id"]}).json()["id"]
            assert post(a, f"/api/v1/brews/{draft}/complete", {"dose_mg": 15_000}).status_code == 200
            cup = a.post("/api/v1/cupping", json={"title": "Blind", "blind": True}).json()["id"]
            s1 = a.post(f"/api/v1/cupping/{cup}/samples", json={"coffee_id": coffee["id"]}).json()["samples"][0]["id"]
            a.post(f"/api/v1/cupping/{cup}/samples", json={"coffee_label": "mystery"})
            assert post(a, f"/api/v1/cupping/{cup}/complete", {"preferred_sample_id": s1}).status_code == 200
            visit = a.post("/api/v1/visits", json={"venue_name": "Café Ümlaut", "city": "Jakarta"}).json()["id"]
            a.post("/api/v1/tastings", json={"visit_id": visit, "context": "cafe", "tasted_on": "2026-03-15",
                                             "observed_notes": ["jasmine"]})
            photo = a.post(f"/api/v1/coffees/{coffee['id']}/photos", content=png(4, 3, seed=7),
                           headers={"Content-Type": "image/png"})
            assert photo.status_code == 201, photo.text
            outline = [{"x": x, "y": y} for x, y in ((0.2, 0.1), (0.8, 0.1), (0.9, 0.4), (0.9, 0.9), (0.1, 0.9), (0.1, 0.4))]
            assert a.patch(f"/api/v1/photos/{photo.json()['id']}", json={"outline": outline}).status_code == 200
            vphoto = a.post(f"/api/v1/visits/{visit}/photos", content=png(2, 2, seed=8),
                            headers={"Content-Type": "image/png"})
            assert vphoto.status_code == 201, vphoto.text
            facts.update(
                coffee=coffee["id"], bag=bag["id"], cookies=dict(a.cookies),
                bag_json=a.get(f"{B}/{bag['id']}").json(), coffees=a.get("/api/v1/coffees").json(),
                journal=a.get("/api/v1/journal").json(), cupping=a.get(f"/api/v1/cupping/{cup}").json(),
                photo_id=photo.json()["id"], photo_bytes=png(4, 3, seed=7), outline=outline,
            )
        with TestClient(app, headers=CSRF) as b:
            login(b, "bob@example.test")
            make_coffee(b, "Bob's coffee")
        reset_db_state()
        facts.update(db=db, photos=data / "photos")
        yield facts
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        get_settings.cache_clear()
        reset_db_state()
        mp.undo()


@pytest.fixture
def target(pg_cluster):
    name = f"beanlog_t_import_{uuid.uuid4().hex[:8]}"
    pg_cluster.create_database(name)
    pg_cluster.migrate(name)
    yield name
    pg_cluster.drop_database(name)


def _run(pg_cluster, target, source, dest: Path | None, dry_run=False, db: Path | None = None):
    return pg_import.run(db or source["db"], pg_cluster.url("beanlog_owner", target), source["photos"], dest, dry_run)


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_import_preserves_everything_and_revokes_sign_in(pg_cluster, target, source, tmp_path, monkeypatch):
    before = _sha(source["db"])
    dest = tmp_path / "data" / "photos"
    m = _run(pg_cluster, target, source, dest)
    assert m.status == "committed" and _sha(source["db"]) == before
    con = sqlite3.connect(f"file:{source['db']}?mode=ro", uri=True)
    for t, info in m.tables.items():
        n = con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        assert info["source_rows"] == n, t
        assert info["copied"] == (0 if t in pg_import.NOT_COPIED else n), t
    con.close()
    assert m.photos["files"] == 2 and m.photos["copied"] == 2 and not (dest / pg_import.MARKER).exists()
    assert m.identity["legacy_unclaimed_workspaces"] == 1 and m.identity["accounts"] == 2
    assert m.identity["refresh_tokens_dropped"] >= 2 and m.identity["open_invites_expired"] == 1

    _use_pg(monkeypatch, pg_cluster, target, tmp_path / "data")
    with TestClient(app, headers=CSRF, cookies=source["cookies"]) as old:  # imported sessions are dead
        assert old.get("/api/v1/coffees").status_code == 401
    with TestClient(app, headers=CSRF) as a:
        login(a, "alice@example.test")  # the password hash travelled
        assert a.get("/api/v1/coffees").json() == source["coffees"]
        assert a.get(f"{B}/{source['bag']}").json() == source["bag_json"]  # dates, money, balance
        assert a.get("/api/v1/journal").json() == source["journal"]
        cup = a.get(f"/api/v1/cupping/{source['cupping']['id']}").json()
        assert cup == source["cupping"]
        f = a.get(f"/api/v1/photos/{source['photo_id']}/file")
        assert f.status_code == 200 and f.content == source["photo_bytes"]
        new = make_coffee(a, "After import")  # sequences moved past every imported id
        assert new["id"] > max(c["id"] for c in source["coffees"]["items"])
        assert consume(a, source["bag"], 1_000).status_code == 200
    with TestClient(app, headers=CSRF) as b:
        login(b, "bob@example.test")
        assert [c["name"] for c in b.get("/api/v1/coffees").json()["items"]] == ["Bob's coffee"]
    db = __import__("app.db.session", fromlist=["x"]).get_session_factory()()
    try:
        with pytest.raises(identity.Forbidden):  # the imported invite can no longer be used
            identity.register(db, email="carol@example.test", password=PASSWORD, invite_code=source["invite"],
                              display_name=None, client_addr="test")
        db.rollback()
        with get_admin_session_factory()() as operator:
            identity.claim_legacy(operator, "legacy@example.test", PASSWORD)
    finally:
        db.close()
    with TestClient(app, headers=CSRF) as c:
        login(c, "legacy@example.test")
        assert [r["name"] for r in c.get("/api/v1/roasters").json()["items"]] == ["Legacy roaster"]


def test_photo_outline_is_read_back_after_the_import(pg_cluster, target, source, tmp_path, monkeypatch):
    assert _run(pg_cluster, target, source, tmp_path / "data" / "photos").status == "committed"
    _use_pg(monkeypatch, pg_cluster, target, tmp_path / "data")
    with TestClient(app, headers=CSRF) as a:
        login(a, "alice@example.test")
        assert a.get(f"/api/v1/photos/{source['photo_id']}").json()["outline"] == source["outline"]


_RLS_FLAGS = """
    SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_catalog.pg_class
    WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'
      AND (relrowsecurity OR relforcerowsecurity)
"""


def _assert_all_rls(rows) -> None:
    flags = {name: (enabled, forced) for name, enabled, forced in rows}
    assert set(flags) == set(pg_schema.RLS_TABLES) and len(flags) == 40
    for table in pg_schema.RLS_TABLES:
        assert flags[table] == (True, True), table


def test_committed_import_restores_forced_rls_on_all_tables(pg_cluster, target, source, tmp_path, monkeypatch):
    result = _run(pg_cluster, target, source, tmp_path / "photos")
    assert result.status == "committed"
    _use_pg(monkeypatch, pg_cluster, target, tmp_path / "data")
    _assert_all_rls(dbraw.read(_RLS_FLAGS))
    assert dbraw.read("SELECT count(*) FROM auth_login_attempt") == [(0,)]


def test_dry_run_writes_nothing(pg_cluster, target, source, tmp_path):
    dest = tmp_path / "photos"
    m = _run(pg_cluster, target, source, dest, dry_run=True)
    assert m.status == "dry-run-verified" and m.photos["verified_sha256"] == 2 and m.photos["copied"] == 0
    assert not dest.exists()
    _assert_empty(pg_cluster, target)


def test_refuses_a_non_empty_target(pg_cluster, target, source, tmp_path):
    _run(pg_cluster, target, source, tmp_path / "a")
    with pytest.raises(ImportRefused, match="not empty"):
        _run(pg_cluster, target, source, tmp_path / "b")
    assert not (tmp_path / "b").exists()


def test_refuses_an_unmigrated_target(pg_cluster, source, tmp_path):
    name = f"beanlog_t_import_{uuid.uuid4().hex[:8]}"
    pg_cluster.create_database(name)
    try:
        with pytest.raises(ImportRefused, match="migrated"):
            _run(pg_cluster, name, source, tmp_path / "p")
    finally:
        pg_cluster.drop_database(name)


def test_refuses_a_source_at_another_revision(pg_cluster, target, source, tmp_path):
    copy = tmp_path / "old.db"
    shutil.copy(source["db"], copy)
    con = sqlite3.connect(copy)
    con.execute("UPDATE alembic_version SET version_num='e3a9d7c41f58'")
    con.commit()
    con.close()
    with pytest.raises(ImportRefused, match="SQLite head"):
        _run(pg_cluster, target, source, tmp_path / "p", db=copy)
    _assert_empty(pg_cluster, target)


def test_refuses_runtime_role(pg_cluster, target, source, tmp_path):
    with pytest.raises(ImportRefused, match="owner"):
        pg_import.run(source["db"], pg_cluster.url("beanlog_app", target), source["photos"], tmp_path / "p")


def test_photo_checksum_mismatch_rolls_everything_back(pg_cluster, target, source, tmp_path):
    photos = tmp_path / "bad-photos"
    shutil.copytree(source["photos"], photos)
    victim = sorted(p for p in photos.rglob("*.png"))[-1]
    victim.write_bytes(victim.read_bytes() + b"tampered")
    dest = tmp_path / "dest"
    with pytest.raises(VerificationFailed, match="checksum"):
        pg_import.run(source["db"], pg_cluster.url("beanlog_owner", target), photos, dest)
    _assert_empty(pg_cluster, target)
    assert not [p for p in dest.rglob("*") if p.is_file()]  # copies and marker removed


def test_retry_after_a_rolled_back_import_succeeds(pg_cluster, target, source, tmp_path):
    """Cleanup leaves the destination empty (no key directories, no .part files), so the
    operator can simply run the import again (Phase 7B review)."""
    photos = tmp_path / "bad-photos"
    shutil.copytree(source["photos"], photos)
    victim = sorted(p for p in photos.rglob("*.png"))[-1]
    victim.write_bytes(victim.read_bytes() + b"tampered")
    dest = tmp_path / "dest"
    with pytest.raises(VerificationFailed):
        pg_import.run(source["db"], pg_cluster.url("beanlog_owner", target), photos, dest)
    assert not dest.exists() or not any(dest.iterdir())
    m = pg_import.run(source["db"], pg_cluster.url("beanlog_owner", target), source["photos"], dest)
    assert m.status == "committed"


def test_unknown_commit_outcome_keeps_photos_and_marker(pg_cluster, target, source, tmp_path, monkeypatch):
    """COMMIT reached the server but the client saw an error: deleting the copies would leave
    committed rows pointing at missing files, so they and the marker stay."""
    import psycopg

    real_commit = psycopg.Connection.commit

    def commit_then_fail(self):
        real_commit(self)
        raise psycopg.OperationalError("connection lost during COMMIT (simulated)")

    monkeypatch.setattr(psycopg.Connection, "commit", commit_then_fail)
    dest = tmp_path / "dest"
    with pytest.raises(VerificationFailed, match="commit outcome is unknown"):
        pg_import.run(source["db"], pg_cluster.url("beanlog_owner", target), source["photos"], dest)
    assert (dest / pg_import.MARKER).exists()
    assert [p for p in dest.rglob("*.png")]  # the committed rows' files are still there


def test_unfinished_import_marker_is_refused(pg_cluster, target, source, tmp_path):
    dest = tmp_path / "dest"
    dest.mkdir()
    (dest / pg_import.MARKER).write_text("x")
    with pytest.raises(ImportRefused, match="unfinished import"):
        _run(pg_cluster, target, source, dest)


def test_photo_rows_need_a_photo_directory(pg_cluster, target, source):
    with pytest.raises(ImportRefused, match="photos-from"):
        pg_import.run(source["db"], pg_cluster.url("beanlog_owner", target), None, None)
    _assert_empty(pg_cluster, target)


def test_value_conversion():
    conv = pg_import._to_pg
    assert conv("2026-01-02 03:04:05.000006", "timestamp with time zone", "x") == datetime(
        2026, 1, 2, 3, 4, 5, 6, tzinfo=timezone.utc)
    assert conv("2026-01-02T10:04:05+07:00", "timestamp with time zone", "x").hour == 3
    assert conv(1, "boolean", "x") is True and conv(0, "boolean", "x") is False
    assert conv(10_000_000_000_000, "bigint", "x") == 10_000_000_000_000
    for value, kind in ((2, "boolean"), ("1", "integer"), ("not-a-uuid", "uuid"), ("a\x00b", "text"), (1.5, "bigint")):
        with pytest.raises(ImportRefused):
            conv(value, kind, "t.c")


def test_cli_refuses_without_owner_url(capsys, tmp_path, monkeypatch):
    monkeypatch.delenv("BEANLOG_MIGRATION_DATABASE_URL", raising=False)
    get_settings.cache_clear()
    assert pg_import.main(["--source", str(tmp_path / "x.db"), "--dry-run"]) == 2
    assert "BEANLOG_MIGRATION_DATABASE_URL" in capsys.readouterr().err


def _assert_empty(pg_cluster, name: str) -> None:
    import psycopg
    from sqlalchemy.engine import make_url

    u = make_url(pg_cluster.url("beanlog_owner", name))
    with psycopg.connect(host=u.host, port=u.port, user=u.username, password=u.password, dbname=name) as con:
        con.execute("SELECT set_config('beanlog.workspace_id', '', false)")
        tables = [r[0] for r in con.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'"
                                            " AND tablename <> 'alembic_version'")]
        con.execute("SET row_security = on")
        for t in tables:
            con.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
            assert con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0, t
        con.rollback()  # restores FORCE
        _assert_all_rls(con.execute(_RLS_FLAGS))
