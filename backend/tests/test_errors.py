import pytest

from app.library import service
from tests.helpers import SENTINEL, make_coffee, make_roaster

C = "/api/v1/coffees"
R = "/api/v1/roasters"

FORBIDDEN = ("Traceback", "sqlite", "SELECT ", "INSERT ", "UPDATE ", ".py", "sqlalchemy", "/Users/")


def assert_clean(resp):
    for bad in FORBIDDEN:
        assert bad not in resp.text, bad


def test_validation_error_shape(api):
    r = api.post(C, json={"name": "", "enjoyment_rating": 11, "altitude_min_m": "x"})
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "validation_error" and body["detail"] == "Validation failed"
    assert {e["field"] for e in body["errors"]} == {"name", "enjoyment_rating", "altitude_min_m"}
    for e in body["errors"]:
        assert set(e) == {"in", "field", "code", "message"}
        assert e["in"] == "body" and e["code"] and e["message"]


def test_error_field_paths_for_query_path_and_list_items(api):
    q = api.get(C, params={"limit": 0}).json()["errors"][0]
    assert (q["in"], q["field"]) == ("query", "limit")
    p = api.get(f"{C}/0").json()["errors"][0]
    assert (p["in"], p["field"]) == ("path", "coffee_id")
    n = api.post(C, json={"name": "x", "tasting_notes": ["ok", 5]}).json()["errors"][0]
    assert n["in"] == "body" and n["field"].startswith("tasting_notes")


def test_malformed_json_is_normalized(api):
    r = api.post(C, content="{not json", headers={"content-type": "application/json"})
    assert r.status_code == 422 and r.json()["code"] == "validation_error"
    assert_clean(r)


@pytest.mark.parametrize(
    "path,body",
    [
        (C, {"name": SENTINEL, "enjoyment_rating": SENTINEL}),
        (C, {"name": "x", "altitude_min_m": SENTINEL, "harvest_year": [SENTINEL]}),
        (C, {"name": "x", "unknown_field": SENTINEL}),
        (C, {"name": "x", "country": "c" * 300 + SENTINEL}),
        (C, {"name": "x", "tasting_notes": [SENTINEL * 10]}),
        (C, {"name": "x", "repurchase": SENTINEL}),
        (C, {"name": "x", "is_favorite": SENTINEL}),
        (R, {"name": "x", "website": f"ftp://{SENTINEL}"}),
        (R, {"name": "x", "notes": "n" * 6000 + SENTINEL}),
        (R, {"unknown_field": {"a": SENTINEL}}),
        (R, {"name": SENTINEL, "unknown": {"a": SENTINEL}}),
    ],
)
def test_submitted_values_never_echoed(api, path, body):
    r = api.post(path, json=body)
    assert r.status_code == 422
    assert SENTINEL not in r.text
    assert_clean(r)


def test_sentinel_not_echoed_in_query_path_and_patch(api):
    c = make_coffee(api)
    for resp in (
        api.get(C, params={"sort": SENTINEL}),
        api.get(C, params={"status": SENTINEL, "min_rating": SENTINEL}),
        api.get(C, params={"q": SENTINEL * 20}),
        api.get(f"{C}/{SENTINEL}"),
        api.patch(f"{C}/{c['id']}", json={"enjoyment_rating": SENTINEL}),
        api.patch(f"{C}/{c['id']}", json={"unknown_field": SENTINEL}),
        api.patch(f"{R}/1", json={"name": None, "city": SENTINEL, "bogus": SENTINEL}),
    ):
        assert resp.status_code == 422
        assert SENTINEL not in resp.text


def test_unknown_field_name_is_reported_but_value_is_not(api):
    """A short ASCII-identifier key name is reported as `field` (extra_forbidden); its value never is."""
    r = api.post(C, json={"name": "x", "weird_key": SENTINEL})
    err = r.json()["errors"][0]
    assert (err["field"], err["code"]) == ("weird_key", "extra_forbidden")
    assert SENTINEL not in r.text
    r = api.post(C, json={"name": "x", SENTINEL: "v"})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == SENTINEL  # safe key name


def test_404_409_422_bodies_are_clean(api):
    r = make_roaster(api)
    make_coffee(api, roaster_id=r["id"])
    arch = make_roaster(api, "Arch")
    api.post(f"{R}/{arch['id']}/archive")
    responses = [
        (api.get(f"{C}/999"), 404, "not_found"),
        (api.get(f"{R}/999"), 404, "not_found"),
        (api.delete(f"{R}/{r['id']}"), 409, "roaster_has_coffees"),
        (api.post(C, json={"name": "x", "roaster_id": arch["id"]}), 409, "roaster_archived"),
        (api.post(C, json={"name": "x", "roaster_id": 999}), 422, "validation_error"),
        (api.post(C, json={}), 422, "validation_error"),
    ]
    for resp, status, code in responses:
        assert resp.status_code == status and resp.json()["code"] == code
        assert set(resp.json()) <= {"detail", "code", "errors"}
        assert_clean(resp)


def test_unexpected_error_is_500_not_validation_error(api_no_raise, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("kaboom SENTINEL-INTERNAL")

    monkeypatch.setattr(service, "list_coffees", boom)
    monkeypatch.setattr(service, "create_roaster", boom)
    for resp in (
        api_no_raise.get(C),
        api_no_raise.post(R, json={"name": "x"}),
    ):
        assert resp.status_code == 500
        assert "validation_error" not in resp.text
        assert "kaboom" not in resp.text and "SENTINEL-INTERNAL" not in resp.text
        assert "Traceback" not in resp.text


def test_pool_exhaustion_is_503_busy(api_no_raise, monkeypatch):
    """QueuePool timeout is not a DBAPIError; it is temporary, so 503 + Retry-After."""
    from sqlalchemy.exc import TimeoutError as PoolTimeoutError

    def exhausted(*_a, **_k):
        raise PoolTimeoutError("QueuePool limit of size 5 overflow 5 reached")

    monkeypatch.setattr(service, "list_coffees", exhausted)
    resp = api_no_raise.get(C)
    assert resp.status_code == 503 and resp.json()["code"] == "database_busy"
    assert resp.headers["Retry-After"] and "QueuePool" not in resp.text


def test_unexpected_error_propagates_with_default_client(api, monkeypatch):
    """With raise_server_exceptions on, the RuntimeError reaches the test (not swallowed as a 4xx)."""
    monkeypatch.setattr(service, "list_coffees", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(RuntimeError):
        api.get(C)


def test_existing_endpoints_still_work_with_handlers_installed(api):
    assert api.get("/health").json() == {"status": "ok", "service": "beanlog"}
    assert api.get("/health/ready").json() == {"status": "ok", "database": "ok"}
    assert api.get("/api/v1").json() == {"message": "Welcome to BeanLog!"}
    assert api.get("/docs").status_code == 200
    assert api.get("/openapi.json").status_code == 200
    assert api.get("/nope").status_code == 404


UNSAFE_KEYS = [
    "x" * 65,
    "k" * 5000,
    "bad\nkey",
    "bad\x00key",
    "\x1b[31mred",
    "<script>alert(1)</script>",
    "x'; DROP TABLE roaster; --",
    "a.b",
    "a[0]",
    "path/../../etc/passwd",
    "ключ",
    "é",
    "",
    " ",
    "tab\tkey",
    "password=hunter2",
]


@pytest.mark.parametrize("path", ["/api/v1/roasters", "/api/v1/coffees"])
@pytest.mark.parametrize("key", UNSAFE_KEYS, ids=lambda s: repr(s[:20]))
def test_unsafe_unknown_field_names_use_generic_marker(api, path, key):
    r = api.post(path, json={"name": "x", key: SENTINEL})
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "validation_error"
    err = body["errors"][0]
    assert err["field"] == "(unknown field)"
    assert err["code"] == "extra_forbidden"
    # neither the raw key nor its value, nor anything from the key, appears anywhere
    assert SENTINEL not in r.text
    for fragment in (key, "DROP TABLE", "hunter2", "etc/passwd", "script"):
        if fragment.strip():
            assert fragment not in r.text, fragment


@pytest.mark.parametrize("name", ["weird_key", "a-b_C9", "x" * 64])
def test_ordinary_unknown_field_names_stay_identifiable(api, name):
    r = api.post("/api/v1/coffees", json={"name": "x", name: 1})
    assert r.json()["errors"][0]["field"] == name


def test_unsafe_unknown_field_on_patch_and_with_other_errors(api):
    rid = make_roaster(api)["id"]
    r = api.patch(f"/api/v1/roasters/{rid}", json={"bad\nkey": 1, "name": None})
    assert r.status_code == 422
    fields = sorted(e["field"] for e in r.json()["errors"])
    assert fields == ["(unknown field)", "name"]
    assert "bad" not in r.text
