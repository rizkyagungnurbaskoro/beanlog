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

    with TestClient(app) as api:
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

    with TestClient(app) as api:
        api.post("/api/v1/roasters", json={"name": "My real roaster"})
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
