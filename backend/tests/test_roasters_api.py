from datetime import timedelta

import pytest

from tests import dbraw

from tests.helpers import codes, fields_of, make_coffee, make_roaster

R = "/api/v1/roasters"


def test_create_minimal_and_full(api, clock):
    r = api.post(R, json={"name": "  Onyx   Coffee "})
    assert r.status_code == 201
    body = r.json()
    assert body["name"] == "Onyx Coffee"
    assert body["is_favorite"] is False and body["is_archived"] is False
    assert body["archived_at"] is None and body["warnings"] == []
    assert body["created_at"] == body["updated_at"] == "2025-06-15T12:00:00Z"
    full = make_roaster(
        api, "Full", country="US", city="Arkansas", website="https://x.com", notes="n", is_favorite=True
    )
    assert full["is_favorite"] is True and full["website"] == "https://x.com"


def test_get_and_list_shape(api):
    r = make_roaster(api)
    got = api.get(f"{R}/{r['id']}")
    assert got.status_code == 200
    assert "warnings" not in got.json()
    page = api.get(R).json()
    assert set(page) == {"items", "total", "limit", "offset"}
    assert page["total"] == 1 and page["limit"] == 50 and page["offset"] == 0


def test_delete_roaster(api):
    r = make_roaster(api)
    d = api.delete(f"{R}/{r['id']}")
    assert d.status_code == 204 and d.content == b""
    assert api.get(f"{R}/{r['id']}").status_code == 404


def test_delete_blocked_by_coffee(api):
    r = make_roaster(api)
    make_coffee(api, roaster_id=r["id"])
    d = api.delete(f"{R}/{r['id']}")
    assert d.status_code == 409 and d.json()["code"] == "roaster_has_coffees"
    assert api.get(f"{R}/{r['id']}").status_code == 200


def test_delete_blocked_by_archived_coffee_only(api):
    r = make_roaster(api)
    c = make_coffee(api, roaster_id=r["id"])
    api.post(f"/api/v1/coffees/{c['id']}/archive")
    assert api.delete(f"{R}/{r['id']}").status_code == 409


def test_delete_succeeds_after_coffee_removed(api):
    r = make_roaster(api)
    c = make_coffee(api, roaster_id=r["id"])
    api.delete(f"/api/v1/coffees/{c['id']}")
    assert api.delete(f"{R}/{r['id']}").status_code == 204


def test_archive_restore_idempotent_with_timestamps(api, clock):
    r = make_roaster(api)
    rid = r["id"]
    clock.tick(hours=1)
    a1 = api.post(f"{R}/{rid}/archive").json()
    assert a1["is_archived"] is True
    assert a1["archived_at"] == a1["updated_at"] == "2025-06-15T13:00:00Z"
    clock.tick(hours=1)
    a2 = api.post(f"{R}/{rid}/archive")
    assert a2.status_code == 200
    assert a2.json()["archived_at"] == "2025-06-15T13:00:00Z"  # unchanged
    assert a2.json()["updated_at"] == "2025-06-15T13:00:00Z"
    clock.tick(hours=1)
    r1 = api.post(f"{R}/{rid}/restore").json()
    assert r1["is_archived"] is False and r1["archived_at"] is None
    assert r1["updated_at"] == "2025-06-15T15:00:00Z"
    clock.tick(hours=1)
    r2 = api.post(f"{R}/{rid}/restore").json()
    assert r2["updated_at"] == "2025-06-15T15:00:00Z"  # idempotent restore


def test_favorite_toggle(api):
    r = make_roaster(api)
    p = api.patch(f"{R}/{r['id']}", json={"is_favorite": True})
    assert p.json()["is_favorite"] is True
    assert [i["id"] for i in api.get(R, params={"is_favorite": True}).json()["items"]] == [r["id"]]
    assert api.get(R, params={"is_favorite": False}).json()["total"] == 0


def test_duplicate_name_warning_non_blocking_case_insensitive(api):
    first = make_roaster(api, "Onyx")
    second = api.post(R, json={"name": "ONYX"})
    assert second.status_code == 201
    w = second.json()["warnings"]
    assert [x["code"] for x in w] == ["possible_duplicate"]
    assert w[0]["existing_id"] == first["id"]
    assert api.get(R).json()["total"] == 2


def test_duplicate_warning_on_rename_only(api):
    a = make_roaster(api, "Alpha")
    b = make_roaster(api, "Beta")
    hit = api.patch(f"{R}/{b['id']}", json={"name": "alpha"}).json()
    assert hit["warnings"][0]["existing_id"] == a["id"]
    other = api.patch(f"{R}/{b['id']}", json={"city": "X"}).json()
    assert other["warnings"] == []  # name untouched -> no warning
    self_rename = api.patch(f"{R}/{a['id']}", json={"name": "ALPHA"}).json()
    assert self_rename["warnings"][0]["existing_id"] == b["id"]  # b is now 'alpha'


def test_duplicate_warning_ascii_only_documented(api):
    make_roaster(api, "Éclair")
    r = api.post(R, json={"name": "éclair"})
    if dbraw.is_pg():  # PostgreSQL lower() folds Unicode (UTF-8 ctype is required)
        assert [w["code"] for w in r.json()["warnings"]] == ["possible_duplicate"]
    else:
        assert r.json()["warnings"] == []  # SQLite lower() is ASCII-only


# --- list filters / sort / paging --------------------------------------------


@pytest.fixture
def seeded(api, clock):
    ids = {}
    for name, kw in [
        ("bravo", {"country": "Kenya", "city": "Nairobi"}),
        ("Alpha", {"country": "kenya", "is_favorite": True}),
        ("charlie", {"country": "Brazil", "notes": "50% organic_beans"}),
    ]:
        clock.tick(minutes=1)
        ids[name] = make_roaster(api, name, **kw)["id"]
    api.post(f"{R}/{ids['charlie']}/archive")
    return ids


def names(resp):
    return [i["name"] for i in resp.json()["items"]]


def test_status_filter(api, seeded):
    assert names(api.get(R)) == ["Alpha", "bravo"]
    assert names(api.get(R, params={"status": "archived"})) == ["charlie"]
    assert names(api.get(R, params={"status": "all"})) == ["Alpha", "bravo", "charlie"]
    assert api.get(R, params={"status": "bogus"}).status_code == 422


def test_country_filter_case_insensitive(api, seeded):
    assert names(api.get(R, params={"country": "KENYA"})) == ["Alpha", "bravo"]


def test_q_search_tokens_and_escape(api, seeded):
    assert names(api.get(R, params={"q": "nairobi kenya"})) == ["bravo"]  # AND across fields
    assert names(api.get(R, params={"q": "nairobi brazil"})) == []
    assert names(api.get(R, params={"q": "50%", "status": "all"})) == ["charlie"]
    assert names(api.get(R, params={"q": "%", "status": "all"})) == ["charlie"]
    assert names(api.get(R, params={"q": "_", "status": "all"})) == ["charlie"]
    assert names(api.get(R, params={"q": "z_z", "status": "all"})) == []


def test_sort_name_case_insensitive_and_directions(api, seeded):
    assert names(api.get(R, params={"sort": "name"})) == ["Alpha", "bravo"]
    assert names(api.get(R, params={"sort": "-name", "status": "all"})) == ["charlie", "bravo", "Alpha"]
    assert names(api.get(R, params={"sort": "created_at", "status": "all"})) == ["bravo", "Alpha", "charlie"]
    assert names(api.get(R, params={"sort": "-created_at", "status": "all"})) == ["charlie", "Alpha", "bravo"]
    assert api.get(R, params={"sort": "country"}).status_code == 422


def test_sort_ties_broken_by_id(api, clock):
    ids = [make_roaster(api, n)["id"] for n in ("Same", "same", "SAME")]  # same created_at too
    for sort in ("name", "-name", "created_at", "-created_at", "updated_at", "-updated_at"):
        got = [i["id"] for i in api.get(R, params={"sort": sort}).json()["items"]]
        assert got == ids, sort


def test_pagination(api):
    for i in range(5):
        make_roaster(api, f"r{i}")
    p = api.get(R, params={"limit": 2, "offset": 2}).json()
    assert [i["name"] for i in p["items"]] == ["r2", "r3"]
    assert p["total"] == 5 and p["limit"] == 2 and p["offset"] == 2
    far = api.get(R, params={"offset": 99}).json()
    assert far["items"] == [] and far["total"] == 5
    assert api.get(R, params={"limit": 200}).status_code == 200
    for bad in ({"limit": 201}, {"limit": 0}, {"offset": -1}):
        assert api.get(R, params=bad).status_code == 422


def test_q_limits(api):
    assert api.get(R, params={"q": "x" * 101}).status_code == 422
    assert api.get(R, params={"q": "x" * 100}).status_code == 200
    assert api.get(R, params={"q": " ".join("a" * 9)}).status_code == 422
    assert api.get(R, params={"q": " ".join("a" * 8)}).status_code == 200


# --- PATCH semantics ---------------------------------------------------------


def test_patch_omit_vs_null_vs_required_null(api, clock):
    r = make_roaster(api, country="US", city="X", website="https://a.com", notes="n")
    clock.tick(hours=1)
    p = api.patch(f"{R}/{r['id']}", json={"city": "Y"}).json()
    assert p["city"] == "Y" and p["country"] == "US" and p["notes"] == "n"
    assert p["updated_at"] == "2025-06-15T13:00:00Z"
    p = api.patch(f"{R}/{r['id']}", json={"country": None, "website": None, "notes": ""}).json()
    assert p["country"] is None and p["website"] is None and p["notes"] is None
    for field in ("name", "is_favorite"):
        bad = api.patch(f"{R}/{r['id']}", json={field: None})
        assert bad.status_code == 422 and fields_of(bad) == [field]
    assert api.get(f"{R}/{r['id']}").json()["name"] == "Onyx"


def test_noop_patch_keeps_updated_at(api, clock):
    r = make_roaster(api, country="US")
    clock.tick(hours=1)
    for body in ({}, {"country": "US"}, {"name": "Onyx"}, {"country": " US "}):
        p = api.patch(f"{R}/{r['id']}", json=body).json()
        assert p["updated_at"] == "2025-06-15T12:00:00Z", body


@pytest.mark.parametrize(
    "body",
    [
        {"id": 9}, {"created_at": "2025-01-01T00:00:00Z"}, {"updated_at": "2025-01-01T00:00:00Z"},
        {"archived_at": None}, {"is_archived": True}, {"warnings": []}, {"bogus": 1},
    ],
)  # fmt: skip
def test_readonly_and_unknown_fields_422(api, body):
    r = make_roaster(api)
    assert api.patch(f"{R}/{r['id']}", json=body).status_code == 422
    assert api.post(R, json={"name": "x", **body}).status_code == 422


def test_create_validation_failures(api):
    for body in ({}, {"name": "  "}, {"name": "x", "website": "ftp://a"}, {"name": "x", "is_favorite": "true"}):
        r = api.post(R, json=body)
        assert r.status_code == 422 and r.json()["code"] == "validation_error"


def test_404_shapes(api):
    for call in (
        lambda: api.get(f"{R}/999"),
        lambda: api.patch(f"{R}/999", json={"name": "x"}),
        lambda: api.delete(f"{R}/999"),
        lambda: api.post(f"{R}/999/archive"),
        lambda: api.post(f"{R}/999/restore"),
    ):
        r = call()
        assert r.status_code == 404
        assert r.json() == {"detail": "Roaster not found.", "code": "not_found"}


@pytest.mark.parametrize("bad", ["0", "-1", "abc", str(2**63)])
def test_bad_path_ids_422(api, bad):
    r = api.get(f"{R}/{bad}")
    assert r.status_code == 422
    assert r.json()["errors"][0]["in"] == "path"
