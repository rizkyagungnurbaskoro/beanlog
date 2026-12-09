"""Opt-in preview data: isolation and safety rules, and a full seed through the API."""

import pytest
from alembic import command
from alembic.config import Config
from pathlib import Path

from app.core import config
from app.core.config import get_settings
from app.db.session import reset_db_state
from app.devtools import preview


def _point_at(monkeypatch, directory: Path) -> None:
    monkeypatch.setenv("BEANLOG_DATA_DIR", str(directory))
    monkeypatch.setenv("BEANLOG_DATABASE_URL", f"sqlite:///{directory / 'beanlog.db'}")
    get_settings.cache_clear()
    reset_db_state()


def _preview_client(directory: Path):
    """Signed in with the synthetic preview account the seeder created."""
    from tests.auth_helpers import authed_client

    fields = dict(
        line.split(": ", 1) for line in (directory / preview.CREDENTIALS).read_text().splitlines() if ": " in line
    )
    assert (directory / preview.CREDENTIALS).stat().st_mode & 0o077 == 0  # owner-only file
    return authed_client(email=fields["email"], password=fields["password"])


def _migrate() -> None:
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")
    reset_db_state()


def test_refuses_default_dir_unmarked_and_non_empty(tmp_path, monkeypatch):
    monkeypatch.delenv("BEANLOG_DATA_DIR")
    monkeypatch.delenv("BEANLOG_DATABASE_URL")
    get_settings.cache_clear()
    with pytest.raises(preview.PreviewError, match="BEANLOG_DATA_DIR"):
        preview.seed()
    # Pretend the configured directory IS the default one (without touching it on disk).
    original = config.Settings.resolved_data_dir
    monkeypatch.setenv("BEANLOG_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config.Settings, "resolved_data_dir", property(lambda self: config.DEFAULT_DATA_DIR))
    get_settings.cache_clear()
    with pytest.raises(preview.PreviewError, match="default data directory"):
        preview.reset()
    monkeypatch.setattr(config.Settings, "resolved_data_dir", original)

    unmarked = tmp_path / "unmarked"
    unmarked.mkdir()
    _point_at(monkeypatch, unmarked)
    with pytest.raises(preview.PreviewError, match="not a BeanLog preview directory"):
        preview.seed()
    with pytest.raises(preview.PreviewError, match="not a BeanLog preview directory"):
        preview.reset()
    (unmarked / "personal.txt").write_text("keep me")
    with pytest.raises(preview.PreviewError, match="not empty"):
        preview.init()
    assert (unmarked / "personal.txt").exists()


def test_seed_once_then_reset(tmp_path, monkeypatch):
    target = tmp_path / "preview"
    target.mkdir()
    _point_at(monkeypatch, target)
    assert "Initialised" in preview.init()
    with pytest.raises(preview.PreviewError, match="does not exist"):
        preview.seed()
    _migrate()
    assert "Seeded" in preview.seed()
    assert "nothing was added" in preview.seed()  # deterministic, no duplicates

    from fastapi.testclient import TestClient
    from app.main import app

    with _preview_client(target) as api:
        summary = api.get("/api/v1/inventory/summary").json()
        assert summary["active_bag_count"] >= 8 and summary["resting_bag_count"] >= 3
        assert summary["low_stock_bag_count"] >= 1 and summary["unknown_freshness_count"] >= 1
        assert api.get("/api/v1/bags", params={"status": "finished"}).json()["total"] == 3
        assert api.get("/api/v1/bags", params={"status": "cancelled"}).json()["total"] == 1
        assert api.get("/api/v1/coffees", params={"wishlisted": "true", "status": "all"}).json()["total"] == 2
        roasters = api.get("/api/v1/roasters", params={"limit": 200}).json()["items"]
        assert all("demo data" in r["notes"] for r in roasters)
        photos = [c for c in api.get("/api/v1/coffees", params={"status": "all", "limit": 200}).json()["items"] if c["photo_count"]]
        assert photos and all(
            p["caption"].startswith("Synthetic demo artwork")
            for c in photos for p in api.get(f"/api/v1/coffees/{c['id']}/photos").json()["items"]
        )
        # Brewing demo: every completed brew deducted exactly its dose through the ledger.
        assert len(api.get("/api/v1/equipment").json()) == 5
        brews = api.get("/api/v1/brews", params={"status": "all", "limit": 100}).json()["items"]
        completed = [b for b in brews if b["status"] == "completed"]
        assert len(completed) == 5 and sum(b["status"] == "draft" for b in brews) == 1
        assert all(b["review"] for b in completed)
        for b in completed:
            events = api.get(f"/api/v1/bags/{b['bag']['id']}/events", params={"limit": 200}).json()["items"]
            owned = [e for e in events if e["brew_session_id"] == b["id"]]
            assert [e["id"] for e in owned] == [b["consumption_event_id"]] and owned[0]["delta_mg"] == -b["dose_mg"]
        overview = api.get("/api/v1/brewing/overview").json()
        assert len(overview["preferred"]) == 1 and len(overview["active_experiments"]) == 1
        # Sensory demo: brew reviews appear in the journal once, read in place.
        summary = api.get("/api/v1/journal/summary").json()
        assert summary["brew_reviews"] == 5 and summary["tastings"] == 6 + 5 and summary["unidentified"] >= 2
        assert api.get("/api/v1/cupping").json()["total"] == 2 and api.get("/api/v1/visits").json()["total"] == 2
        blind = next(c for c in api.get("/api/v1/cupping").json()["items"] if c["blind"])
        assert all(t["identity_hidden"] and t["coffee"] is None for t in api.get(f"/api/v1/cupping/{blind['id']}").json()["samples"])
        visit = api.get("/api/v1/visits", params={"q": "Harbor"}).json()["items"][0]
        photos = api.get(f"/api/v1/visits/{visit['id']}").json()["photos"]
        assert len(photos) == 2 and all(p["caption"].startswith("Synthetic demo artwork") for p in photos)
    reset_db_state()
    assert "beanlog.db" in preview.reset()
    assert not (target / "beanlog.db").exists() and not (target / "photos").exists()
    assert (target / preview.MARKER).exists()


def test_seed_refuses_database_with_other_records(tmp_path, monkeypatch):
    target = tmp_path / "preview"
    target.mkdir()
    _point_at(monkeypatch, target)
    preview.init()
    _migrate()
    from fastapi.testclient import TestClient
    from app.main import app

    from tests.auth_helpers import authed_client

    with authed_client() as api:
        assert api.post("/api/v1/roasters", json={"name": "My real roaster"}).status_code == 201
    reset_db_state()
    with pytest.raises(preview.PreviewError, match="non-demo"):
        preview.seed()


def test_interrupted_seed_is_not_reported_as_complete(tmp_path, monkeypatch):
    target = tmp_path / "preview"
    target.mkdir()
    _point_at(monkeypatch, target)
    preview.init()
    _migrate()
    monkeypatch.setattr(preview, "COFFEES", [{"key": "broken", "roaster": "harbor", "name": ""}])  # API rejects it
    with pytest.raises(preview.PreviewError, match="failed"):
        preview.seed()
    reset_db_state()
    with pytest.raises(preview.PreviewError, match="did not finish"):
        preview.seed()
    reset_db_state()
    preview.reset()
    assert "seed-complete" not in (target / preview.MARKER).read_text()


def test_seed_adds_brewing_demo_to_an_older_preview(tmp_path, monkeypatch):
    """A preview seeded before Phase 4 gets the brewing demo without losing its data."""
    target = tmp_path / "preview"
    target.mkdir()
    _point_at(monkeypatch, target)
    preview.init()
    _migrate()
    real = preview._seed_brewing
    monkeypatch.setattr(preview, "_seed_brewing", lambda api, data_dir: "skipped")
    preview.seed()
    reset_db_state()
    monkeypatch.setattr(preview, "_seed_brewing", real)
    from fastapi.testclient import TestClient
    from app.main import app

    with _preview_client(target) as api:
        before = api.get("/api/v1/coffees", params={"status": "all", "limit": 200}).json()["total"]
    reset_db_state()
    assert "Brewing Lab demo" in preview.seed()
    reset_db_state()
    assert "nothing was added" in preview.seed()
    with _preview_client(target) as api:
        assert api.get("/api/v1/coffees", params={"status": "all", "limit": 200}).json()["total"] == before
        assert api.get("/api/v1/brews", params={"limit": 100}).json()["total"] == 5


def test_seed_adds_sensory_demo_to_a_phase4_preview(tmp_path, monkeypatch):
    """A preview seeded before Phase 5 gets only the sensory demo: nothing reset, no brew copied."""
    target = tmp_path / "preview"
    target.mkdir()
    _point_at(monkeypatch, target)
    preview.init()
    _migrate()
    real = preview._seed_sensory
    monkeypatch.setattr(preview, "_seed_sensory", lambda api, data_dir: "skipped")
    preview.seed()
    marker = (target / preview.MARKER).read_text()
    assert "brewing-seed-complete" in marker and "sensory-seed-complete" not in marker
    reset_db_state()
    monkeypatch.setattr(preview, "_seed_sensory", real)
    from fastapi.testclient import TestClient
    from app.main import app

    with _preview_client(target) as api:
        brews_before = api.get("/api/v1/brews", params={"status": "all", "limit": 100}).json()["total"]
        stock_before = api.get("/api/v1/inventory/summary").json()
    reset_db_state()
    assert "Sensory demo" in preview.seed()
    reset_db_state()
    assert "nothing was added" in preview.seed()
    with _preview_client(target) as api:
        assert api.get("/api/v1/brews", params={"status": "all", "limit": 100}).json()["total"] == brews_before
        assert api.get("/api/v1/inventory/summary").json() == stock_before  # tastings never touch stock
        assert api.get("/api/v1/journal", params={"origin": "brew"}).json()["total"] == 5
