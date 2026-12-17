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


# --- bypasses: the cap does not depend on the Content-Type, the method or a Content-Length header ---------

BIG = b"x" * (300 * 1024)
H = {"x-beanlog-csrf": "1"}


def test_cap_applies_without_a_content_type_and_with_other_types():
    with _client() as c:
        for headers in ({}, {"content-type": "text/plain"}, {"content-type": "application/octet-stream"},
                        {"content-type": "multipart/form-data; boundary=x"}):
            r = c.post("/api/v1/coffees", content=BIG, headers={**H, **headers})
            assert r.status_code == 413 and r.json()["code"] == "request_too_large", headers
        assert c.put("/api/v1/brews/1/review", content=BIG, headers=H).status_code == 413
        assert c.patch("/api/v1/coffees/1", content=BIG, headers=H).status_code == 413


def test_cap_applies_to_delete_with_a_body():
    with _client() as c:
        r = c.request("DELETE", "/api/v1/account", content=b"x" * (20 * 1024), headers=H)
        assert r.status_code == 413
        r = c.request("DELETE", "/api/v1/coffees/1", content=BIG, headers=H)
        assert r.status_code == 413


def test_streamed_body_without_content_length_is_cut_off_at_the_cap():
    def chunks():
        for _ in range(100):
            yield b"y" * 4096   # 400 KB, no Content-Length (chunked)

    with _client() as c:
        r = c.post("/api/v1/coffees", content=chunks(), headers=H)
        assert r.status_code == 413


def test_declared_length_is_refused_before_reading():
    with _client() as c:
        r = c.post("/api/v1/coffees", content=b"{}", headers={**H, "content-length": str(10 * 1024 * 1024)})
        assert r.status_code in (413, 400)  # the server refuses a lying length either way; never a 2xx/5xx


def test_the_raw_image_routes_keep_their_own_cap():
    with _client() as c:
        for path in ("/api/v1/coffees/1/photos", "/api/v1/visits/1/photos", "/api/v1/feedback/0123456789abcdef/screenshot"):
            r = c.post(path, content=BIG, headers={**H, "content-type": "image/png"})
            assert not (r.status_code == 413 and r.json().get("code") == "request_too_large"), path
