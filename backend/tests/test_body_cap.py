"""Every /api JSON request has a size cap that applies before the body is read or parsed."""
import json

from fastapi.testclient import TestClient

from app.main import app


def _client():
    # The size cap answers before any database access; a request that passes it may fail later
    # (this test database is not migrated), which is not what is being checked.
    return TestClient(app, base_url="http://localhost", raise_server_exceptions=False)


def _post(client, path, size, **headers):
    body = json.dumps({"pad": "x" * size})
    return client.post(path, content=body, headers={"content-type": "application/json", "x-beanlog-csrf": "1", **headers})


def test_login_body_is_capped_before_authentication():
    with _client() as c:
        r = _post(c, "/api/v1/auth/login", 20 * 1024)
        assert r.status_code == 413 and r.json()["code"] == "request_too_large"


def test_a_small_login_body_still_reaches_the_route():
    with _client() as c:
        r = c.post("/api/v1/auth/login", json={"email": "nobody@example.test", "password": "x" * 12},
                   headers={"x-beanlog-csrf": "1"})
        assert r.status_code != 413, r.text   # not refused for size


def test_other_json_routes_have_a_default_cap_and_declared_length_is_enforced():
    with _client() as c:
        assert _post(c, "/api/v1/coffees", 300 * 1024).status_code == 413
        assert _post(c, "/api/v1/auth/register", 20 * 1024).status_code == 413


def test_photo_uploads_are_not_subject_to_the_json_cap():
    with _client() as c:
        r = c.post("/api/v1/coffees/1/photos", files={"file": ("a.png", b"x" * (300 * 1024), "image/png")},
                   headers={"x-beanlog-csrf": "1"})
        assert r.status_code != 413 or r.json().get("code") != "request_too_large"
