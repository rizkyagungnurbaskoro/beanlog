"""SPA serving: shell only for client routes; API and assets never fall through."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.errors import register_exception_handlers
from app.core.frontend import install_frontend


@pytest.fixture
def spa(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>SHELL</html>")
    (dist / "assets" / "app-abc123.js").write_text("console.log(1)")
    (dist / "favicon.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("outside")
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/api/v1")
    def welcome():
        return {"message": "ok"}

    @app.get("/health")
    def health():
        return {"status": "ok"}

    install_frontend(app, dist)
    return TestClient(app)


def test_root_and_deep_links_return_shell_without_caching(spa):
    for path in ("/", "/coffees", "/coffees/12/edit", "/brew/lab/"):
        r = spa.get(path)
        assert r.status_code == 200 and "SHELL" in r.text
        assert r.headers["cache-control"] == "no-cache"


def test_api_routes_win_over_the_shell(spa):
    assert spa.get("/api/v1").json() == {"message": "ok"}
    assert spa.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("path", ["/api/v1/nope", "/api", "/health/other", "/docs/x", "/openapi.json/x"])
def test_unknown_reserved_paths_are_json_404(spa, path):
    r = spa.get(path)
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")
    assert r.json()["code"] == "not_found"
    assert "SHELL" not in r.text


def test_hashed_assets_are_immutable(spa):
    r = spa.get("/assets/app-abc123.js")
    assert r.status_code == 200
    assert "immutable" in r.headers["cache-control"]
    assert r.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("path", ["/assets/missing.js", "/assets/other", "/missing.png", "/a/b/x.map"])
def test_missing_assets_are_404_not_the_shell(spa, path):
    r = spa.get(path)
    assert r.status_code == 404
    assert "SHELL" not in r.text


def test_root_files_get_short_cache(spa):
    r = spa.get("/favicon.svg")
    assert r.status_code == 200 and "max-age=3600" in r.headers["cache-control"]


def test_path_traversal_cannot_leave_dist(spa):
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt"):
        r = spa.get(path)
        assert "outside" not in r.text


def test_head_works_and_post_is_not_the_shell(spa):
    assert spa.head("/coffees").status_code == 200
    r = spa.post("/coffees")
    assert r.status_code == 405 and "SHELL" not in r.text


def test_requires_index_html(tmp_path):
    with pytest.raises(RuntimeError):
        install_frontend(FastAPI(), tmp_path)


def test_nul_byte_path_is_a_miss_not_a_server_error(spa):
    r = spa.get("/%00")
    assert r.status_code in (200, 404) and r.status_code != 500
    r = spa.get("/assets/%00.js")
    assert r.status_code == 404
