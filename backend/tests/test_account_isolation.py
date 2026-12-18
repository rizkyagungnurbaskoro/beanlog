"""Cross-account isolation matrix over the account features and the main record types (Phase 8A).

Backend-agnostic: runs on SQLite and on PostgreSQL (RLS). Account A is fully populated; account B
tries to read, change and delete each of A's records by id, list them, sync them and export them.
A must be byte-for-byte unchanged afterwards. Synthetic data only.
"""

import json

import pytest

from tests.account_helpers import populate
from tests.auth_helpers import authed_client
from tests.sync_helpers import S, drain, op, submit

A = "/api/v1/account"


BY_ID_PATHS = {
    "coffee": lambda p: f"/api/v1/coffees/{p.coffee['id']}",
    "roaster": lambda p: f"/api/v1/roasters/{p.roaster['id']}",
    "bag": lambda p: f"/api/v1/bags/{p.bag['id']}",
    "bag events": lambda p: f"/api/v1/bags/{p.bag['id']}/events",
    "photo": lambda p: f"/api/v1/photos/{p.photo['id']}",
    "photo file": lambda p: p.photo["file_url"],
    "brew": lambda p: f"/api/v1/brews/{p.brew_id}",
    "review (rating)": lambda p: f"/api/v1/brews/{p.brew_id}/review",
    "equipment": lambda p: f"/api/v1/equipment/{p.equipment['id']}",
    "recipe": lambda p: f"/api/v1/recipes/{p.recipe['id']}",
}


@pytest.fixture
def pair(migrated_db):
    with authed_client() as a, authed_client() as b:
        pa, pb = populate(a, "aaa", seed=1), populate(b, "bbb", seed=2)
        yield a, b, pa, pb


def _snapshot(client) -> str:
    """Everything A can see about itself, normalised."""
    response = client.get(f"{A}/export")
    assert response.status_code == 200
    doc = response.json()
    doc.pop("exported_at")
    return json.dumps(doc, sort_keys=True)


@pytest.mark.parametrize("name", BY_ID_PATHS)
def test_b_gets_404_for_every_record_of_a_and_a_is_unchanged(pair, name):
    # Each record gets three HTTP snapshots within the real account budget.
    a, b, pa, _ = pair
    before = _snapshot(a)
    path = BY_ID_PATHS[name](pa)
    statuses = {}
    for methods in (("get", "patch"), ("put", "delete")):
        for method in methods:
            statuses[method] = b.request(method.upper(), path, json={} if method != "get" else None).status_code
        assert _snapshot(a) == before, name
    assert 404 in statuses.values(), (name, statuses)
    assert set(statuses.values()) <= {404, 405, 422}, (name, statuses)  # no existence signal


def test_lists_and_search_never_show_the_other_account(pair):
    a, b, pa, pb = pair
    for path in ("/api/v1/coffees", "/api/v1/roasters", "/api/v1/equipment", "/api/v1/recipes", "/api/v1/brews",
                 "/api/v1/bags", "/api/v1/coffees?q=Marker-aaa"):
        text = b.get(path).text
        assert "Marker-aaa" not in text, path
        assert "Marker-bbb" in text or path.endswith("q=Marker-aaa") or path == "/api/v1/bags", path
    assert b.get("/api/v1/coffees?q=Marker-aaa").json()["total"] == 0
    assert a.get("/api/v1/coffees?q=Marker-bbb").json()["total"] == 0


def test_b_cannot_attach_its_records_to_a(pair):
    a, b, pa, pb = pair
    before = _snapshot(a)
    assert b.post(f"/api/v1/coffees/{pa.coffee['id']}/bags", json={"purchased_weight_mg": 1000},
                  headers={"Idempotency-Key": "iso-key-0001"}).status_code == 404
    assert b.post("/api/v1/brews", json={"bag_id": pa.bag["id"], "method": "pour_over"},
                  headers={"Idempotency-Key": "iso-key-0002"}).status_code in (404, 422)
    assert b.post(f"/api/v1/coffees/{pa.coffee['id']}/photos", content=b"x", headers={"Content-Type": "image/png"}
                  ).status_code in (404, 422)
    assert _snapshot(a) == before


def test_sync_cursors_operation_ids_and_deleted_records_are_per_account(pair):
    a, b, pa, pb = pair
    changes_a, cursor_a, _ = drain(a)
    assert b.get(f"{S}/changes", params={"cursor": cursor_a}).json()["code"] == "cursor_invalid"
    changes_b, cursor_b, _ = drain(b)
    assert "Marker-aaa" not in json.dumps(changes_b) and pa.sync_coffee not in json.dumps(changes_b)
    # the same operation id in the other account is a different, independent operation
    again = submit(b, op("set_recipe_favorite", {"template_id": "hoffmann", "favorite": True}, op_id=pa.sync_op_id))
    assert again["results"][0]["outcome"] == "applied" and again["results"][0]["replayed"] is False
    # a record deleted by A never shows up in B's feed
    gone = a.post("/api/v1/coffees", json={"name": "Marker-aaa Gone"}).json()
    assert a.delete(f"/api/v1/coffees/{gone['id']}").status_code == 204
    after_b, _, _ = drain(b, cursor_b)
    assert "Gone" not in json.dumps(after_b)
    assert [c for c in after_b if c["type"] == "coffee"] == []


def test_exports_are_disjoint_and_contain_no_foreign_identifiers(pair):
    a, b, pa, pb = pair
    ea, eb = a.get(f"{A}/export").text, b.get(f"{A}/export").text
    key_a = a.get(f"{A}/export").json()["photos"][0]["storage_key"]
    key_b = b.get(f"{A}/export").json()["photos"][0]["storage_key"]
    assert "Marker-bbb" not in ea and "Marker-aaa" not in eb
    for token in (pb.sync_op_id, pb.sync_coffee, b.account_email, key_b):
        assert token not in ea
    for token in (pa.sync_op_id, pa.sync_coffee, a.account_email, key_a):
        assert token not in eb


def test_deleting_one_account_leaves_the_other_fully_intact(pair):
    a, b, pa, pb = pair
    before_b, changes_b = _snapshot(b), drain(b)[0]
    assert a.request("DELETE", A, json={"password": "correct horse battery staple"}).status_code == 204
    assert _snapshot(b) == before_b
    assert drain(b)[0] == changes_b
    assert b.get(pb.photo["file_url"]).status_code == 200
    assert b.get(f"/api/v1/bags/{pb.bag['id']}").json()["remaining_weight_mg"] == 230_000
