"""Sync security: workspace isolation, sessions, blind cupping, hostile input (Phase 7C, 11/12/18)."""

import json

from fastapi.testclient import TestClient

from app.main import app
from tests.auth_helpers import PASSWORD, authed_client, new_account
from tests.helpers import make_coffee, make_roaster
from tests.inv_helpers import post
from tests.test_photos import png
from tests.sync_helpers import DEVICE, S, brew_payload, drain, find, one, op, register_coffee, submit, uid

SECRETS = ("password", "pbkdf2", "argon2", "refresh_token", "access_token", "session_id", "token_hash", "workspace_id\":1")


def mobile(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/v1/auth/login", headers={"X-BeanLog-CSRF": "1"}, json={"email": email, "password": PASSWORD, "client": "mobile",
                                           "device_label": "Synthetic iPhone"})
    assert r.status_code == 200, r.text
    c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    c.refresh_token = r.json()["refresh_token"]  # type: ignore[attr-defined]
    return c


def test_s11_cross_workspace_cursor_uuid_and_op_ids_are_isolated(migrated_db):
    with authed_client() as a:
        coffee, bag = register_coffee(a, name="A secret coffee")
        brew = one(a, "complete_brew", brew_payload(coffee, bag))["entity"]["id"]
        shared_op = op("set_recipe_favorite", {"template_id": "hoffmann", "favorite": True})
        assert submit(a, shared_op)["results"][0]["outcome"] == "applied"
        _, cursor_a, _ = drain(a)
        photo_free = a.get(f"{S}/changes").text
    with authed_client() as b:
        assert b.get(f"{S}/changes", params={"cursor": cursor_a}).json()["code"] == "cursor_invalid"
        changes, _, _ = drain(b)
        assert changes == []
        assert one(b, "register_bag", {"coffee_id": coffee, "bag": {"id": uid(), "purchased_weight_mg": 1000}})["outcome"] == "retry"
        assert one(b, "update_coffee", {"coffee_id": coffee, "base": {"name": "y"}, "changes": {"name": "x"}})["outcome"] == "retry"
        assert one(b, "review_brew", {"brew_id": brew, "review": {"enjoyment": 1}})["outcome"] == "retry"
        own, own_bag = register_coffee(b)
        r = one(b, "complete_brew", brew_payload(own, bag))  # A's bag under B's coffee
        assert r["outcome"] == "retry" and r["error"]["code"] == "missing_dependency"
        # Reusing A's public id for B's own new entity is refused, never merged.
        r = one(b, "register_coffee", {"coffee_id": coffee, "name": "Collide"})
        assert r["outcome"] == "rejected" and r["error"]["code"] == "id_unavailable"
        # The same op id in another workspace is a different operation.
        again = submit(b, shared_op)["results"][0]
        assert again["outcome"] == "applied" and again["replayed"] is False
        assert b.get(f"/api/v1/brew-observations/{brew}").status_code == 404
        assert b.post(f"/api/v1/brew-observations/{brew}/resolve", json={"action": "deduct"},
                      headers={"Idempotency-Key": "k-00000001"}).status_code == 404
        assert "A secret coffee" not in b.get(f"{S}/changes").text
        _ = own_bag, photo_free


def test_s12_revoked_and_switched_sessions_are_blocked(migrated_db):
    email = new_account()
    m = mobile(email)
    assert m.get(f"{S}/meta").status_code == 200
    assert m.post("/api/v1/auth/logout", json={"refresh_token": m.refresh_token}).status_code == 204
    assert m.get(f"{S}/changes").status_code == 401
    assert m.post(f"{S}/operations", json={"device_id": DEVICE, "operations": [op("x", {})]}).status_code == 401
    m2 = mobile(email)
    with authed_client(email) as web:
        assert web.post("/api/v1/auth/logout-all").status_code == 204
    assert m2.get(f"{S}/meta").status_code == 401
    other = mobile(new_account())
    first = mobile(email)
    _, cursor, _ = drain(first)
    assert other.get(f"{S}/changes", params={"cursor": cursor}).json()["code"] == "cursor_invalid"
    assert TestClient(app).get(f"{S}/changes").status_code == 401


def test_bearer_operations_need_no_csrf_but_cookies_do(migrated_db):
    email = new_account()
    m = mobile(email)
    coffee = uid()
    assert submit(m, op("register_coffee", {"coffee_id": coffee, "name": "Bearer"}))["results"][0]["outcome"] == "applied"
    with authed_client(email) as web:
        r = web.post(f"{S}/operations", headers={"X-BeanLog-CSRF": ""},
                     json={"device_id": DEVICE, "operations": [op("register_coffee", {"coffee_id": uid(), "name": "x"})]})
        assert r.status_code == 403


def test_s18_blind_cupping_identity_never_enters_the_feed(api):
    roaster = make_roaster(api, "Hidden Roaster")
    coffee = make_coffee(api, "Secret Gesha", roaster_id=roaster["id"])
    _, cursor, _ = drain(api)
    s = api.post("/api/v1/cupping", json={"title": "Blind table", "blind": True}).json()
    sample = api.post(f"/api/v1/cupping/{s['id']}/samples", json={"coffee_id": coffee["id"]})
    assert sample.status_code == 201, sample.text
    changes, cursor, _ = drain(api, cursor)
    assert changes == []  # adding a blind sample does not even touch the coffee's revision
    full = api.get(f"{S}/changes").text
    assert "cupping" not in full and "sample" not in full and "tasting\"" not in full


def test_responses_never_expose_auth_internals(api):
    coffee, bag = register_coffee(api)
    texts = [api.get(f"{S}/meta").text, api.get(f"{S}/changes").text,
             json.dumps(submit(api, op("complete_brew", brew_payload(coffee, bag)))),
             api.get("/api/v1/brew-observations").text]
    for t in texts:
        for s in SECRETS:
            assert s not in t, (s, t[:200])


def test_malicious_payloads_are_bounded(api):
    huge = "x" * 5000
    res = submit(api,
                 op("register_coffee", {"coffee_id": uid(), "name": huge}),
                 op("register_coffee", {"coffee_id": "../../etc/passwd", "name": "x"}),
                 op("register_coffee", {"coffee_id": uid(), "name": "x", "extra": 1}),
                 op("complete_brew", {"brew_id": uid(), "coffee_id": uid(), "brewed_at": "nope", "dose_mg": -5}),
                 {"op_id": "NOT-A-UUID", "type": "register_coffee", "payload": {}},
                 {"op_id": "00000000-0000-0000-0000-000000000000", "type": "x", "payload": {}})["results"]
    assert [r["outcome"] for r in res] == ["rejected"] * 6
    assert res[4]["error"]["code"] == "op_id_invalid" and res[5]["error"]["code"] == "op_id_invalid"
    assert huge not in json.dumps(res)
    dup = op("register_coffee", {"coffee_id": uid(), "name": "Twice"})
    assert [r["outcome"] for r in submit(api, dup, dup)["results"]] == ["applied", "rejected"]
    big = api.post(f"{S}/operations", content=b"[" + b" " * (2 * 1024 * 1024) + b"]",
                   headers={"Content-Type": "application/json"})
    assert big.status_code == 413
    assert api.post(f"{S}/operations", json={"device_id": "x", "operations": [dup]}).status_code == 422
    nul = api.post(f"{S}/operations", json={"device_id": DEVICE, "operations": [
        op("register_coffee", {"coffee_id": uid(), "name": "Caf\u00e9 \u0000"})]})
    assert nul.status_code == 422  # PostgreSQL text cannot hold NUL: refused up front, never a 500
    r = one(api, "register_coffee", {"coffee_id": uid(), "name": "Caf\u00e9 \u202e test"})
    assert r["outcome"] == "applied"


def test_photo_reference_isolation(migrated_db):
    with authed_client() as a:
        coffee = make_coffee(a, name="With Photo")
        up = a.post(f"/api/v1/coffees/{coffee['id']}/photos", content=png(), headers={"Content-Type": "image/png"})
        assert up.status_code == 201, up.text
        changes, _, _ = drain(a)
        photo = find(changes, "coffee", name="With Photo")["photos"][0]
        assert a.get(photo["file_url"]).status_code == 200
    with authed_client() as b:
        assert b.get(photo["file_url"]).status_code == 404


def test_review_of_brew_and_reject_desktop_draft(api):
    coffee, bag = register_coffee(api)
    brew = one(api, "complete_brew", brew_payload(coffee, bag))["entity"]["id"]
    r = one(api, "review_brew", {"brew_id": brew, "review": {"enjoyment": 9, "observed_notes": ["cocoa"]}})
    assert r["outcome"] == "applied"
    changes, _, _ = drain(api)
    assert find(changes, "brew", id=brew)["review"]["enjoyment"] == 9
    bag_int = api.get("/api/v1/bags").json()["items"][0]["id"]
    assert post(api, f"/api/v1/bags/{bag_int}/consumption", {"weight_mg": 1000}).status_code in (200, 201)


def _raw(api, path: str, text: str):
    return api.post(path, content=text.encode(), headers={"Content-Type": "application/json"})


def test_unstorable_text_is_refused_everywhere_never_a_500(api):
    """Lone surrogates cannot be encoded and NUL cannot be stored in PostgreSQL: every new
    text input refuses them up front (envelope, device label, operation type, import)."""
    coffee = uid()
    bad = '"Caf\\ud800"'
    ops = (f'{{"device_id": "{DEVICE}", "operations": [{{"op_id": "{uid()}", "type": "register_coffee",'
           f' "payload": {{"coffee_id": "{coffee}", "name": {bad}}}}}]}}')
    assert _raw(api, f"{S}/operations", ops).status_code == 422
    label = {"device_id": DEVICE, "device_label": "Phone\u0000", "operations": [op("register_coffee", {"coffee_id": uid(), "name": "x"})]}
    assert api.post(f"{S}/operations", json=label).status_code == 422
    typ = {"device_id": DEVICE, "operations": [{"op_id": uid(), "type": "x\u0000", "payload": {}}]}
    assert api.post(f"{S}/operations", json=typ).status_code == 422
    bean = {"id": uid(), "name": "Bean", "about": "a\u0000b"}
    big = {"id": uid(), "name": "Big", "about": "y" * 40_000}
    sur = f'{{"export": {{"beans": [{{"id": "{uid()}", "name": "S", "tip": {bad}}}]}}, "options": {{}}}}'
    for path in ("/api/v1/imports/brewbench/validate", "/api/v1/imports/brewbench"):
        r = api.post(path, json={"export": {"beans": [bean, big]}, "options": {}})
        assert r.status_code in (200, 422), r.text
        assert _raw(api, path, sur).status_code in (200, 422)
    report = api.post("/api/v1/imports/brewbench/validate", json={"export": {"beans": [bean, big]}, "options": {}}).json()
    assert [(e["source_id"], e["code"]) for e in report["errors"]] == [(big["id"], "unstorable_record")]
    sur_report = _raw(api, "/api/v1/imports/brewbench/validate", sur).json()
    assert [e["code"] for e in sur_report["errors"]] == ["unstorable_record"]
    # NUL inside a source value is kept JSON-escaped (storable on PostgreSQL); the big record is skipped.
    ok = api.post("/api/v1/imports/brewbench", json={"export": {"beans": [bean, big]}, "options": {"skip_invalid": True}})
    assert ok.status_code == 200 and ok.json()["status"] == "committed", ok.text


def test_body_limits_refuse_before_parsing(api, migrated_db):
    def chunks(n: int):
        for _ in range(n):
            yield b" " * 65_536

    over = api.post(f"{S}/operations", content=chunks(20), headers={"Content-Type": "application/json"})
    assert over.status_code == 413 and over.json()["code"] == "request_too_large"  # chunked: 413, not 400
    obs = api.post(f"/api/v1/brew-observations/{uid()}/resolve", content=b"{" + b" " * 70_000 + b"}",
                   headers={"Content-Type": "application/json", "Idempotency-Key": uid()})
    assert obs.status_code == 413
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as anon:
        r = anon.post("/api/v1/imports/brewbench/validate", content=b"{" + b" " * 4_000_000 + b"}",
                      headers={"Content-Type": "application/json", "X-BeanLog-CSRF": "1"})
        assert r.status_code == 401
