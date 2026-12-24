"""Brew reads tolerate an experiment disappearing during the batched read."""

import sqlite3
import time

import pytest
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from tests import dbraw
from tests.test_brewing import S, X, _experiment, complete, mk_draft, mk_recipe, setup_bag
from tests.test_query_counts import _add_history


@pytest.mark.sqlite_only("the race fixture temporarily disables SQLite foreign-key enforcement")
def test_brew_reads_when_experiment_was_just_deleted(api_no_raise):
    coffee, bag = setup_bag(api_no_raise)
    recipe = mk_recipe(api_no_raise, coffee["id"])
    experiment = _experiment(api_no_raise, coffee, recipe)
    response = api_no_raise.post(
        f"{X}/{experiment['id']}/variants",
        json={"label": "Finer", "changes": {"grind_setting": "21 clicks"}},
    )
    assert response.status_code == 201, response.text
    variant = response.json()["experiment"]["arms"][1]
    draft = mk_draft(
        api_no_raise,
        bag["id"],
        experiment_id=experiment["id"],
        recipe_version_id=variant["version"]["id"],
    )
    assert complete(api_no_raise, draft["id"]).status_code == 200

    before = api_no_raise.get(f"{S}/{draft['id']}")
    assert before.status_code == 200, before.text
    assert before.json()["experiment_title"] == "Sweeter cup"
    assert before.json()["arm_label"] == "Finer"

    # Model the interleaving where the brew rows were loaded before a concurrent
    # experiment delete committed. The application delete endpoint normally refuses
    # experiments with brews, so this fixture deliberately bypasses that policy.
    database = make_url(get_settings().resolved_database_url).database
    connection = sqlite3.connect(database)
    try:
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.execute("DELETE FROM experiment_variant WHERE experiment_id=?", (experiment["id"],))
        connection.execute("DELETE FROM brew_experiment WHERE id=?", (experiment["id"],))
        connection.commit()
    finally:
        connection.close()

    single = api_no_raise.get(f"{S}/{draft['id']}")
    listed = api_no_raise.get(f"{S}?experiment_id={experiment['id']}")

    assert single.status_code == 200, single.text
    assert single.json()["id"] == draft["id"]
    assert single.json()["experiment_id"] == experiment["id"]
    assert single.json()["experiment_title"] is None
    assert single.json()["arm_label"] is None
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 1
    assert listed.json()["items"] == [single.json()]


@pytest.mark.sqlite_only("the requested measurement uses SQLite on the local Mac")
def test_brew_read_timings_with_5000_brews(api):
    _add_history(0, 5_000)
    session_id = dbraw.read("SELECT id FROM brew_session ORDER BY brewed_at DESC, id DESC LIMIT 1")[0][0]

    started = time.perf_counter()
    single = api.get(f"{S}/{session_id}")
    single_ms = (time.perf_counter() - started) * 1000
    assert single.status_code == 200, single.text
    assert single.json()["id"] == session_id

    started = time.perf_counter()
    listed = api.get(f"{S}?limit=50")
    list_ms = (time.perf_counter() - started) * 1000
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 5_000
    assert len(listed.json()["items"]) == 50

    print(
        f"\nSQLite with 5000 brews: open one brew {single_ms:.1f} ms; "
        f"list sessions (50-item page) {list_ms:.1f} ms"
    )
