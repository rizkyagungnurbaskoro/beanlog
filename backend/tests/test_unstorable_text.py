"""Desktop API: text that cannot be stored is a 422, never a 500 (Phase 7D follow-up).

Before the fix, PostgreSQL answered NUL-containing text on desktop endpoints with a 500
(``psycopg.DataError``) and SQLite stored it. Runs on both backends.
"""

import json
import re

import pytest

from app.core.text_guard import EXEMPT, find_unstorable
from app.main import app
from tests.auth_helpers import authed_client
from tests.helpers import make_coffee, make_roaster

NUL = "a\u0000b"
LONE = "a\ud800b"


def _refused(r, source="body", field=None):
    assert r.status_code == 422, (r.request.method, r.request.url.path, r.status_code, r.text[:200])
    body = r.json()
    assert body["code"] == "validation_error"
    err = body["errors"][0]
    assert err["code"] == "unstorable_text" and err["in"] == source
    if field is not None:
        assert err["field"] == field
    assert "\u0000" not in r.text


def _send(api, method, path, obj):
    """Raw JSON with ASCII escapes, as a hostile client would send a lone surrogate."""
    return api.request(method, path, content=json.dumps(obj), headers={"Content-Type": "application/json"})


def _write_routes():
    for path, item in app.openapi()["paths"].items():
        if not path.startswith("/api/") or path.startswith(EXEMPT):
            continue
        for method in sorted({m.upper() for m in item} & {"POST", "PUT", "PATCH"}):
            yield method, re.sub(r"\{[^}]+\}", "1", path)


def test_every_desktop_write_route_refuses_nul_and_lone_surrogates(migrated_db):
    routes = list(_write_routes())
    assert len(routes) > 30  # the whole desktop surface, not a sample
    with authed_client() as api:
        for method, path in routes:
            for bad in (NUL, LONE):
                _refused(_send(api, method, path, {"name": bad, "nested": [{"note": "ok"}]}), field="name")
            _refused(_send(api, method, path, {"items": [{"note": NUL}]}), field="items[0].note")


@pytest.mark.parametrize("make", [
    lambda api, c: api.post("/api/v1/roasters", json={"name": NUL}),
    lambda api, c: api.post("/api/v1/coffees", json={"name": NUL}),
    lambda api, c: api.patch(f"/api/v1/coffees/{c['id']}", json={"personal_notes": NUL}),
    lambda api, c: api.patch(f"/api/v1/coffees/{c['id']}", json={"tasting_notes": ["peach", NUL]}),
    lambda api, c: api.post("/api/v1/equipment", json={"category": "grinder", "name": NUL}),
    lambda api, c: api.post("/api/v1/auth/login", json={"email": "x\u0000@example.test", "password": "p"}),
])
def test_realistic_payloads_are_refused_and_nothing_is_stored(migrated_db, make):
    with authed_client() as api:
        coffee = make_coffee(api, "Steady")
        before = api.get(f"/api/v1/coffees/{coffee['id']}").json()
        _refused(make(api, coffee))
        assert api.get(f"/api/v1/coffees/{coffee['id']}").json() == before
        assert all(r["name"] != NUL for r in api.get("/api/v1/roasters").json().get("items", []))


def test_nul_only_optional_text_is_refused_not_silently_nulled(migrated_db):
    """Invisible-only text becomes null by the library's rules, but NUL is refused everywhere
    (not every desktop field goes through those rules; one behaviour on both backends)."""
    with authed_client() as api:
        coffee = make_coffee(api, "Plain")
        _refused(api.patch(f"/api/v1/coffees/{coffee['id']}", json={"personal_notes": "\u0000"}), field="personal_notes")


def test_query_and_path_nul_are_refused(migrated_db):
    with authed_client() as api:
        make_roaster(api, "Onyx")
        _refused(api.get("/api/v1/coffees", params={"q": NUL}), source="query")
        _refused(api.get("/api/v1/roasters?q=a%00b"), source="query")
        _refused(api.get("/api/v1/coffees/a%00b"), source="path")


def test_valid_text_still_works(migrated_db):
    """Emoji (a surrogate *pair* in JSON), a literal backslash-u sequence and unicode pass."""
    with authed_client() as api:
        r = api.post("/api/v1/roasters", content='{"name": "Kopi \\ud83d\\ude00 \\\\u0000 caf\\u00e9"}',
                     headers={"Content-Type": "application/json"})
        assert r.status_code == 201, r.text
        assert r.json()["name"] == "Kopi \U0001F600 \\u0000 café"
        assert api.get("/api/v1/coffees", params={"q": "café"}).status_code == 200
        # Malformed JSON still reaches FastAPI's own parser (422 json_invalid, not ours).
        r = api.post("/api/v1/roasters", content=b'{"name": "\\u0000', headers={"Content-Type": "application/json"})
        assert r.status_code == 422 and r.json()["errors"][0]["code"] != "unstorable_text"


def test_sync_and_import_keep_their_per_operation_reporting(migrated_db):
    """The contract reports refused text per operation; the guard must not pre-empt it."""
    with authed_client() as api:
        r = api.post("/api/v1/sync/operations", json={
            "device_id": "6f1c0a52-0d4e-4b6b-9a51-1b2c3d4e5f60",
            "operations": [{"op_id": "a3eadee6-719c-432f-a211-ac333eb3c3bf", "type": "register_coffee",
                            "payload": {"coffee_id": "94d13aea-7175-47e1-b014-b78fe614c95b", "name": NUL}}]})
        assert r.status_code in (200, 422), r.text
        assert r.status_code != 500
        if r.status_code == 422:
            assert r.json()["errors"][0]["code"] != "unstorable_text"


def test_find_unstorable_masks_untrusted_keys():
    assert find_unstorable({"ok": "x", "list": ["a", {"k": NUL}]}) == "list[1].k"
    assert find_unstorable({"bad key\u0000": "x"}) is None  # unknown keys: extra_forbidden, not this guard
    assert find_unstorable({"bad key\u0000": NUL}) == "(unknown field)"
    assert find_unstorable({"emoji": "\U0001F600"}) is None
