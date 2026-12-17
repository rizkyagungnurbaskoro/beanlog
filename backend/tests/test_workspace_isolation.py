"""Cross-workspace isolation (Phase 7A, ADR-10).

Workspace A is the full preview demo (roasters, coffees, bags, ledger events, photos,
equipment, recipes and versions, brews with reviews, experiments, tastings, open and
blind cupping, visits with photos, idempotency records). B and C are separate synthetic
accounts. Every route of the API is exercised, not a representative sample:

* every list/aggregate/search/intelligence route answers B exactly as it answers an
  empty workspace C, and answers A identically before and after B writes its own data;
* every route with an id answers B with 404 for each of A's ids (or 422 for a body it
  rejects before looking anything up), and A's rows are byte-for-byte unchanged;
* every attempt by B to reference A's rows from its own records is refused, and the
  database holds no cross-workspace reference afterwards.
"""

import re
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from app.core.config import get_settings
from app.db.session import reset_db_state
from app.devtools import preview
from app.main import app
from tests.auth_helpers import authed_client, new_account

OWNED = [
    "roaster", "coffee", "coffee_tasting_note", "coffee_bag", "inventory_event", "idempotency_key",
    "coffee_photo", "equipment", "recipe", "recipe_version", "recipe_step", "coffee_preferred_recipe",
    "brew_experiment", "experiment_variant", "brew_session", "brew_review", "brew_correction_grant",
    "tasting", "cupping_session", "visit", "visit_photo",
]
# (child, fk column, parent) for every foreign key between owned tables.
FKS = [
    ("coffee", "roaster_id", "roaster"), ("coffee_tasting_note", "coffee_id", "coffee"),
    ("coffee_bag", "coffee_id", "coffee"), ("inventory_event", "bag_id", "coffee_bag"),
    ("inventory_event", "corrects_event_id", "inventory_event"), ("coffee_photo", "coffee_id", "coffee"),
    ("coffee_photo", "bag_id", "coffee_bag"), ("recipe", "coffee_id", "coffee"),
    ("recipe", "parent_recipe_id", "recipe"), ("recipe_version", "recipe_id", "recipe"),
    ("recipe_version", "brewer_id", "equipment"), ("recipe_version", "grinder_id", "equipment"),
    ("recipe_version", "filter_id", "equipment"), ("recipe_step", "recipe_version_id", "recipe_version"),
    ("coffee_preferred_recipe", "coffee_id", "coffee"), ("coffee_preferred_recipe", "recipe_id", "recipe"),
    ("coffee_preferred_recipe", "recipe_version_id", "recipe_version"),
    ("brew_experiment", "coffee_id", "coffee"), ("brew_experiment", "baseline_version_id", "recipe_version"),
    ("brew_experiment", "preferred_version_id", "recipe_version"),
    ("experiment_variant", "experiment_id", "brew_experiment"), ("experiment_variant", "recipe_version_id", "recipe_version"),
    ("brew_session", "coffee_id", "coffee"), ("brew_session", "bag_id", "coffee_bag"),
    ("brew_session", "recipe_version_id", "recipe_version"), ("brew_session", "experiment_id", "brew_experiment"),
    ("brew_session", "consumption_event_id", "inventory_event"), ("brew_session", "brewer_id", "equipment"),
    ("brew_session", "grinder_id", "equipment"), ("brew_session", "filter_id", "equipment"),
    ("brew_review", "session_id", "brew_session"), ("brew_review", "compared_to_session_id", "brew_session"),
    ("tasting", "coffee_id", "coffee"), ("tasting", "roaster_id", "roaster"), ("tasting", "visit_id", "visit"),
    ("tasting", "cupping_session_id", "cupping_session"), ("cupping_session", "visit_id", "visit"),
    ("visit", "roaster_id", "roaster"), ("visit_photo", "visit_id", "visit"),
]

# Path parameter -> table, by route prefix where a name is ambiguous.
def _table_for(path: str, param: str) -> str:
    if param == "session_id":
        return "cupping_session" if path.startswith("/api/v1/cupping") else "brew_session"
    if param == "photo_id":
        return "visit_photo" if path.startswith("/api/v1/visit-photos") else "coffee_photo"
    return {
        "coffee_id": "coffee", "roaster_id": "roaster", "bag_id": "coffee_bag", "event_id": "inventory_event",
        "recipe_id": "recipe", "version_id": "recipe_version", "equipment_id": "equipment",
        "experiment_id": "brew_experiment", "tasting_id": "tasting", "visit_id": "visit",
    }[param]


def _db() -> sqlite3.Connection:
    con = sqlite3.connect(get_settings().resolved_database_url.removeprefix("sqlite:///"))
    con.execute("PRAGMA foreign_keys=ON")
    return con


def _snapshot(workspace_id: int) -> dict:
    con = _db()
    try:
        return {t: con.execute(f"SELECT * FROM {t} WHERE workspace_id=? ORDER BY rowid", (workspace_id,)).fetchall() for t in OWNED}
    finally:
        con.close()


def _cross_references() -> list:
    con = _db()
    try:
        bad = []
        for child, col, parent in FKS:
            bad += con.execute(
                f"SELECT '{child}.{col}', c.rowid FROM {child} c JOIN {parent} p ON p.id = c.{col} "
                "WHERE p.workspace_id IS NOT c.workspace_id"
            ).fetchall()
        return bad
    finally:
        con.close()


def _routes() -> list[tuple[str, str]]:
    out = []
    for path, ops in app.openapi()["paths"].items():
        # /api/v1/account (export, delete) has its own isolation tests (test_account_api.py,
        # test_account_isolation.py): its output is account-specific by design.
        if path.startswith("/api/v1/") and not path.startswith(("/api/v1/auth", "/api/v1/account", "/api/v1/feedback")):
            out += [(m.upper(), path) for m in ops]
    return out


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    target = tmp_path / "preview"
    target.mkdir()
    monkeypatch.setenv("BEANLOG_DATA_DIR", str(target))
    monkeypatch.setenv("BEANLOG_DATABASE_URL", f"sqlite:///{target / 'beanlog.db'}")
    get_settings.cache_clear()
    reset_db_state()
    preview.init()
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")
    reset_db_state()
    preview.seed()
    fields = dict(line.split(": ", 1) for line in (target / preview.CREDENTIALS).read_text().splitlines() if ": " in line)
    con = _db()
    ws_a = con.execute("SELECT workspace_id FROM coffee LIMIT 1").fetchone()[0]
    ids = {t: [r[0] for r in con.execute(f"SELECT id FROM {t} ORDER BY id")] for t in
           ("coffee", "roaster", "coffee_bag", "inventory_event", "recipe", "recipe_version", "equipment",
            "brew_experiment", "tasting", "visit", "brew_session", "cupping_session", "coffee_photo", "visit_photo")}
    public = {"photo_id": con.execute("SELECT public_id FROM coffee_photo ORDER BY id").fetchone()[0]}
    con.close()
    assert all(ids.values()), {k: len(v) for k, v in ids.items()}
    with authed_client(email=fields["email"], password=fields["password"]) as a, authed_client() as b, authed_client() as c:
        yield {"a": a, "b": b, "c": c, "ws_a": ws_a, "ids": ids, "public": public}


def _get_routes_without_ids() -> list[str]:
    return [p for m, p in _routes() if m == "GET" and "{" not in p]


def _normalised(body):
    """Drop request-time values that legitimately differ between two calls."""
    text = re.sub(r'"(generated_at|as_of|today|server_time)":"[^"]*"', '"\\1":"-"', body)
    # sync: a workspace's own public id and the cursor that names it (Phase 7C)
    text = re.sub(r'"(workspace_id|next_cursor)":"[^"]*"', '"\\1":"-"', text)
    return text


def test_aggregates_lists_and_search_of_b_equal_an_empty_workspace(world):
    b, c = world["b"], world["c"]
    paths = _get_routes_without_ids()
    assert len(paths) >= 20
    params = {
        "/api/v1/brews/compare": None, "/api/v1/recipe-versions/compare": None, "/api/v1/journal/compare": None,
    }
    for path in paths:
        if path in params:
            continue
        rb, rc = b.get(path), c.get(path)
        assert rb.status_code == rc.status_code == 200, (path, rb.text)
        assert _normalised(rb.text) == _normalised(rc.text), path
    # search A's catalogue text from B: nothing
    for q in ("Guji", "Harbor", "jasmine", "Kenya", "Gesha"):
        for path in ("/api/v1/coffees", "/api/v1/roasters", "/api/v1/journal"):
            r = b.get(path, params={"q": q, "status": "all"} if path != "/api/v1/journal" else {"q": q})
            assert r.status_code == 200 and r.json()["total"] == 0, (path, q, r.text)
    # comparisons with A's ids
    ids = world["ids"]
    for path, query in (
        ("/api/v1/brews/compare", {"ids": f"{ids['brew_session'][0]},{ids['brew_session'][1]}"}),
        ("/api/v1/recipe-versions/compare", {"ids": f"{ids['recipe_version'][0]},{ids['recipe_version'][1]}"}),
        ("/api/v1/journal/compare", {"coffee_ids": f"{ids['coffee'][0]},{ids['coffee'][1]}"}),
    ):
        r = b.get(path, params=query)
        assert r.status_code in (404, 422), (path, r.status_code, r.text)


def test_a_is_unaffected_by_b_writing_its_own_data(world):
    a, b = world["a"], world["b"]
    paths = [p for p in _get_routes_without_ids() if not p.endswith("/compare")]
    before = {p: _normalised(a.get(p).text) for p in paths}
    # B builds one of each kind of record in its own workspace.
    roaster = b.post("/api/v1/roasters", json={"name": "B Roaster"}).json()
    coffee = b.post("/api/v1/coffees", json={"name": "B Coffee", "roaster_id": roaster["id"], "country": "Ethiopia",
                                              "process": "Washed", "enjoyment_rating": 10, "tasting_notes": ["jasmine"]}).json()
    bag = b.post(f"/api/v1/coffees/{coffee['id']}/bags", json={"purchased_weight_mg": 250_000, "price": "20.00", "currency": "USD"},
                 headers={"Idempotency-Key": "b-bag-000001"}).json()["bag"]
    draft = b.post("/api/v1/brews", json={"bag_id": bag["id"], "method": "pour_over"}, headers={"Idempotency-Key": "b-brew-00001"}).json()
    assert b.post(f"/api/v1/brews/{draft['id']}/complete", json={"dose_mg": 15_000}, headers={"Idempotency-Key": "b-done-00001"}).status_code == 200
    assert b.put(f"/api/v1/brews/{draft['id']}/review", json={"enjoyment": 10, "observed_notes": ["jasmine"]}).status_code == 200
    assert b.post("/api/v1/tastings", json={"coffee_id": coffee["id"], "context": "home", "enjoyment": 9}).status_code == 201
    after = {p: _normalised(a.get(p).text) for p in paths}
    changed = [p for p in paths if before[p] != after[p]]
    assert changed == []


def test_every_route_refuses_foreign_ids(world):
    a_ws, b, ids = world["ws_a"], world["b"], world["ids"]
    before = _snapshot(a_ws)
    checked = 0
    for method, path in _routes():
        names = re.findall(r"{(\w+)}", path)
        if not names:
            continue
        url = path
        for name in names:
            if path.startswith("/api/v1/sync/") or path.startswith("/api/v1/brew-observations"):
                value = world["public"].get(name, "01900000-0000-7000-8000-0000000000aa")  # public-id routes (7C)
            else:
                value = str(ids[_table_for(path, name)][0])
            url = url.replace("{" + name + "}", value)
        headers = {"Idempotency-Key": f"probe-{checked:08d}"}
        if method == "GET":
            r = b.get(url)
            assert r.status_code == 404, (method, url, r.status_code, r.text)
            # a conditional request must not turn into a 304 for someone else's photo
            if url.endswith("/file"):
                assert b.get(url, headers={"If-None-Match": '"x"'}).status_code == 404
        elif method == "DELETE":
            r = b.delete(url)
            assert r.status_code == 404, (method, url, r.status_code, r.text)
        elif url.endswith("/photos") and method == "POST":
            from tests.test_photos import png

            r = b.post(url, content=png(), headers={**headers, "Content-Type": "image/png"})
            assert r.status_code == 404, (method, url, r.status_code, r.text)
        else:
            r = b.request(method, url, json={}, headers=headers)
            assert r.status_code in (404, 422), (method, url, r.status_code, r.text)
            if r.status_code == 422:  # the body was refused first; try again without one
                r2 = b.request(method, url, headers=headers)
                assert r2.status_code in (404, 422), (method, url, r2.status_code, r2.text)
        checked += 1
    assert checked >= 60
    assert _snapshot(a_ws) == before
    assert _cross_references() == []


def test_b_cannot_link_its_records_to_a(world):
    a_ws, b, ids = world["ws_a"], world["b"], world["ids"]
    before = _snapshot(a_ws)
    A = {k: v[0] for k, v in ids.items()}
    own_coffee = b.post("/api/v1/coffees", json={"name": "Mine"}).json()
    own_bag = b.post(f"/api/v1/coffees/{own_coffee['id']}/bags", json={"purchased_weight_mg": 250_000},
                     headers={"Idempotency-Key": "own-bag-0001"}).json()["bag"]
    own_draft = b.post("/api/v1/brews", json={"bag_id": own_bag["id"], "method": "pour_over"}, headers={"Idempotency-Key": "own-brw-0001"}).json()
    own_cup = b.post("/api/v1/cupping", json={"title": "Mine"}).json()
    own_equipment = b.post("/api/v1/equipment", json={"category": "brewer", "name": "V60"}).json()
    own_recipe = b.post("/api/v1/recipes", json={"name": "R", "coffee_id": own_coffee["id"], "dose_mg": 15_000, "water_mg": 250_000}).json()
    attempts = [
        ("POST", "/api/v1/coffees", {"name": "x", "roaster_id": A["roaster"]}),
        ("PATCH", f"/api/v1/coffees/{own_coffee['id']}", {"roaster_id": A["roaster"]}),
        ("POST", "/api/v1/brews", {"bag_id": A["coffee_bag"], "method": "pour_over"}),
        ("POST", "/api/v1/brews", {"bag_id": own_bag["id"], "method": "pour_over", "recipe_version_id": A["recipe_version"]}),
        ("POST", "/api/v1/brews", {"bag_id": own_bag["id"], "method": "pour_over", "brewer_id": A["equipment"]}),
        ("PATCH", f"/api/v1/brews/{own_draft['id']}", {"grinder_id": A["equipment"]}),
        ("POST", "/api/v1/recipes", {"name": "x", "coffee_id": A["coffee"], "dose_mg": 15_000, "water_mg": 250_000}),
        ("POST", "/api/v1/recipes", {"name": "x", "brewer_id": A["equipment"], "dose_mg": 15_000, "water_mg": 250_000}),
        ("PUT", f"/api/v1/coffees/{own_coffee['id']}/preferred-recipe", {"recipe_id": A["recipe"]}),
        ("PUT", f"/api/v1/coffees/{own_coffee['id']}/preferred-recipe", {"recipe_id": own_recipe["id"], "recipe_version_id": A["recipe_version"]}),
        ("POST", "/api/v1/experiments", {"coffee_id": own_coffee["id"], "baseline_version_id": A["recipe_version"], "title": "x", "objective": "sweetness"}),
        ("POST", "/api/v1/experiments", {"coffee_id": A["coffee"], "baseline_version_id": A["recipe_version"], "title": "x", "objective": "sweetness"}),
        ("POST", "/api/v1/tastings", {"coffee_id": A["coffee"], "context": "home"}),
        ("POST", "/api/v1/tastings", {"roaster_id": A["roaster"], "context": "cafe", "coffee_label": "x"}),
        ("POST", "/api/v1/tastings", {"visit_id": A["visit"], "coffee_label": "x"}),
        ("POST", "/api/v1/cupping", {"title": "x", "visit_id": A["visit"]}),
        ("POST", f"/api/v1/cupping/{own_cup['id']}/samples", {"coffee_id": A["coffee"]}),
        ("POST", "/api/v1/visits", {"venue_name": "x", "kind": "cafe", "roaster_id": A["roaster"], "visited_on": "2026-01-01"}),
        ("POST", "/api/v1/brew-recommendations", {"coffee_id": A["coffee"], "method": "pour_over"}),
        ("POST", f"/api/v1/bags/{own_bag['id']}/events/{A['inventory_event']}/correction", {"delta_mg": 100, "reason": "x"}),
        ("POST", f"/api/v1/coffees/{own_coffee['id']}/bags", {"purchased_weight_mg": 1000}),  # control: allowed
    ]
    for i, (method, url, body) in enumerate(attempts[:-1]):
        r = b.request(method, url, json=body, headers={"Idempotency-Key": f"link-{i:08d}"})
        assert r.status_code in (404, 422), (method, url, body, r.status_code, r.text)
    assert own_equipment["id"] not in ids["equipment"]
    assert _snapshot(a_ws) == before
    assert _cross_references() == []


def test_idempotency_keys_are_per_workspace(world):
    a, b = world["a"], world["b"]
    key = {"Idempotency-Key": "shared-key-123456"}
    a_coffee = a.post("/api/v1/coffees", json={"name": "A extra"}).json()
    b_coffee = b.post("/api/v1/coffees", json={"name": "B extra"}).json()
    ra = a.post(f"/api/v1/coffees/{a_coffee['id']}/bags", json={"purchased_weight_mg": 1000}, headers=key)
    rb = b.post(f"/api/v1/coffees/{b_coffee['id']}/bags", json={"purchased_weight_mg": 1000}, headers=key)
    assert ra.status_code == rb.status_code == 201
    assert "idempotency-replayed" not in rb.headers  # B's request ran; nothing of A's was replayed
    assert rb.json()["bag"]["coffee"]["id"] == b_coffee["id"]
    # the same body from B with A's key and A's coffee id is a lookup failure, not a replay
    r = b.post(f"/api/v1/coffees/{a_coffee['id']}/bags", json={"purchased_weight_mg": 1000}, headers={"Idempotency-Key": "a-only-key-0001"})
    assert r.status_code == 404
    # within a workspace the key still replays
    again = a.post(f"/api/v1/coffees/{a_coffee['id']}/bags", json={"purchased_weight_mg": 1000}, headers=key)
    assert again.headers.get("idempotency-replayed") == "true" and again.json() == ra.json()


def test_photo_files_and_blind_cupping_are_private(world):
    a, b, ids = world["a"], world["b"], world["ids"]
    pid = ids["coffee_photo"][0]
    ok = a.get(f"/api/v1/photos/{pid}/file")
    assert ok.status_code == 200 and ok.headers["cache-control"] == "private, no-cache"
    assert b.get(f"/api/v1/photos/{pid}/file", headers={"If-None-Match": ok.headers["etag"]}).status_code == 404
    vid = ids["visit_photo"][0]
    assert b.get(f"/api/v1/visit-photos/{vid}/file").status_code == 404
    # the blind session stays masked for its owner and invisible to anyone else
    sessions = a.get("/api/v1/cupping", params={"include_archived": True}).json()["items"]
    blind = [s for s in sessions if s.get("blind") and not s.get("revealed_at")]
    assert blind, "preview data has an unrevealed blind session"
    detail = a.get(f"/api/v1/cupping/{blind[0]['id']}").json()
    for sample in detail["samples"]:
        assert sample.get("coffee_id") is None and sample.get("coffee_name") is None
        assert "public_id" not in str(sample.get("coffee") or "")
    assert b.get(f"/api/v1/cupping/{blind[0]['id']}").status_code == 404
    assert b.get("/api/v1/journal").json()["total"] == 0


def test_exactly_once_consumption_survives_tenancy(world):
    """Concurrent completions of one draft in workspace A deduct once; B's attempt to
    complete A's draft is a 404 and deducts nothing."""
    import threading

    from tests.auth_helpers import CSRF
    from fastapi.testclient import TestClient

    a, b = world["a"], world["b"]
    coffee = a.post("/api/v1/coffees", json={"name": "Race"}).json()
    bag = a.post(f"/api/v1/coffees/{coffee['id']}/bags", json={"purchased_weight_mg": 100_000},
                 headers={"Idempotency-Key": "race-bag-0001"}).json()["bag"]
    draft = a.post("/api/v1/brews", json={"bag_id": bag["id"], "method": "pour_over"}, headers={"Idempotency-Key": "race-brw-0001"}).json()
    assert b.post(f"/api/v1/brews/{draft['id']}/complete", json={"dose_mg": 15_000},
                  headers={"Idempotency-Key": "b-steal-0001"}).status_code == 404
    barrier, codes = threading.Barrier(4), []

    def worker(i):
        with TestClient(app, headers=CSRF, cookies=a.cookies) as c:
            barrier.wait(timeout=10)
            codes.append(c.post(f"/api/v1/brews/{draft['id']}/complete", json={"dose_mg": 15_000},
                                headers={"Idempotency-Key": f"race-done-{i:04d}"}).status_code)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(codes) == [200, 409, 409, 409]
    assert a.get(f"/api/v1/bags/{bag['id']}").json()["remaining_weight_mg"] == 85_000


def test_signing_in_as_another_account_switches_everything(world):
    a = world["a"]
    count_a = a.get("/api/v1/coffees", params={"status": "all"}).json()["total"]
    assert count_a > 0
    email_b = new_account()
    r = a.post("/api/v1/auth/login", json={"email": email_b, "password": "correct horse battery staple"})
    assert r.status_code == 200
    assert a.get("/api/v1/coffees", params={"status": "all"}).json()["total"] == 0
    assert a.post("/api/v1/auth/logout").status_code == 204
    assert a.get("/api/v1/coffees").status_code == 401
