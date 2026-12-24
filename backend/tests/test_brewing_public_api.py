"""Sync records brews through brewing's public API only."""

import ast
from pathlib import Path

import pytest

from app.brewing.sessions import record_completed_brew
from app.sync import observations
from tests.sync_helpers import brew_payload, one, register_coffee

SYNC = Path(__file__).resolve().parents[1] / "app" / "sync"


@pytest.fixture
def recorded(monkeypatch):
    """The sessions sync got back from ``record_completed_brew``, which still does the work."""
    sessions = []

    def spy(*args, **kwargs):
        session = record_completed_brew(*args, **kwargs)
        sessions.append((session.public_id, session.status, session.dose_mg, session.consumption_event_id))
        return session

    monkeypatch.setattr(observations, "record_completed_brew", spy)
    return sessions


def test_sync_brew_is_created_and_completed_through_the_public_function(api, recorded):
    coffee, bag = register_coffee(api)
    payload = brew_payload(coffee, bag)

    result = one(api, "complete_brew", payload)

    assert result["outcome"] == "applied", result
    [(public_id, status, dose_mg, event_id)] = recorded
    assert (public_id, status, dose_mg) == (payload["brew_id"], "completed", payload["dose_mg"])
    assert event_id is not None


def test_resolving_a_stock_conflict_deducts_through_the_public_function(api, recorded):
    coffee, bag = register_coffee(api, weight=20_000)
    payload = brew_payload(coffee, bag, dose=25_000)
    assert one(api, "complete_brew", payload)["outcome"] == "recorded_with_conflict"
    assert recorded == []

    result = one(api, "resolve_stock_conflict",
                 {"observation_id": payload["brew_id"], "action": "deduct", "bag_id": bag, "dose_mg": 18_000})

    assert result["outcome"] == "applied", result
    [(_, status, dose_mg, event_id)] = recorded
    assert (status, dose_mg) == ("completed", 18_000)
    assert event_id is not None


def test_sync_imports_no_private_name_from_brewing():
    private = [
        f"{path.name}: {alias.name}"
        for path in SYNC.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("app.brewing")
        for alias in node.names
        if alias.name.startswith("_")
    ]
    assert private == []
