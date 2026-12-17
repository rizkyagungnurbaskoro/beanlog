"""Production HTTP and startup hardening (Phase 8A, S-5; DB-5): docs off, security headers, HSTS only on
https, no CORS, Origin pinning, sanitised 500s, forwarded-ips gate, privileged environment scrub."""

import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import hardening
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.frontend import install_frontend
from app.core.hardening import SecurityHeadersMiddleware, startup_problems
from app.main import create_app
from app.ops import preflight
from tests.auth_helpers import CSRF, PASSWORD, new_account

CSRF_H = CSRF


@pytest.fixture
def prod_env(monkeypatch, tmp_path):
    """Production-style environment without a database (create_app and the middleware only)."""
    monkeypatch.setenv("BEANLOG_ENV", "production")
    monkeypatch.setenv("BEANLOG_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("BEANLOG_PUBLIC_BASE_URL", raising=False)
    monkeypatch.delenv("BEANLOG_FORWARDED_ALLOW_IPS", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _settings(**env) -> Settings:
    return Settings(**{"env": "production", **env})


def test_docs_and_schema_are_off_in_production_and_on_elsewhere(prod_env):
    prod = TestClient(create_app(_settings()))
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert prod.get(path).status_code == 404, path
    dev = TestClient(create_app(Settings(env="development")))
    assert dev.get("/openapi.json").status_code == 200 and dev.get("/docs").status_code == 200


def test_security_headers_on_every_response(prod_env):
    client = TestClient(create_app(_settings()))
    for path in ("/health", "/api/v1", "/api/v1/roasters", "/nowhere"):
        r = client.get(path)
        assert r.headers["x-content-type-options"] == "nosniff", path
        assert r.headers["x-frame-options"] == "DENY", path
        assert r.headers["referrer-policy"] == "no-referrer", path
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"], path
        assert "strict-transport-security" not in r.headers, path   # plain HTTP: no HSTS


def test_hsts_only_when_the_public_url_is_https(prod_env):
    https = TestClient(create_app(_settings(public_base_url="https://beta.example.test")))
    assert https.get("/health").headers["strict-transport-security"].startswith("max-age=")
    http = TestClient(create_app(_settings(public_base_url="http://100.64.0.1:8000")))
    assert "strict-transport-security" not in http.get("/health").headers


def test_html_pages_get_the_spa_csp_and_nothing_else_loosens_it(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>SHELL</html>")
    app = FastAPI()
    register_exception_handlers(app)
    install_frontend(app, dist)
    app.add_middleware(SecurityHeadersMiddleware)
    r = TestClient(app).get("/coffees")
    csp = r.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "object-src 'none'" in csp and "frame-ancestors 'none'" in csp
    assert "unsafe-eval" not in csp and "script-src 'self' 'unsafe" not in csp
    assert r.headers["x-frame-options"] == "DENY"


def test_a_route_that_sets_its_own_csp_keeps_it(prod_env):
    app = FastAPI()

    @app.get("/file")
    def file():
        from fastapi.responses import Response

        return Response("x", headers={"Content-Security-Policy": "default-src 'none'; sandbox"})

    app.add_middleware(SecurityHeadersMiddleware)
    assert TestClient(app).get("/file").headers["content-security-policy"] == "default-src 'none'; sandbox"


def test_there_is_no_cors(migrated_db):
    from app.main import app

    with TestClient(app) as c:
        pre = c.options("/api/v1/auth/login", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
        assert not any(h.startswith("access-control-") for h in pre.headers)
        got = c.get("/api/v1/auth/config", headers={"Origin": "https://evil.example"})
        assert not any(h.startswith("access-control-") for h in got.headers)


def test_browser_origin_is_pinned_when_the_public_url_is_configured(migrated_db, monkeypatch):
    from app.main import app

    monkeypatch.setenv("BEANLOG_PUBLIC_BASE_URL", "https://beta.example.test")
    get_settings.cache_clear()
    email = new_account()
    body = {"email": email, "password": PASSWORD}
    with TestClient(app, headers=CSRF_H) as c:
        evil = c.post("/api/v1/auth/login", json=body, headers={"Origin": "https://evil.example"})
        assert evil.status_code == 403 and evil.json()["code"] == "cross_origin_request"
        ok = c.post("/api/v1/auth/login", json=body, headers={"Origin": "https://beta.example.test"})
        assert ok.status_code == 200
        native = TestClient(app, headers=CSRF_H).post("/api/v1/auth/login", json=body)   # no Origin header
        assert native.status_code == 200


def test_unhandled_errors_answer_a_fixed_body_and_log_the_details(prod_env, caplog):
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/boom")
    def boom():
        raise RuntimeError("secret internals: /etc/passwd password=hunter2")

    with caplog.at_level(logging.ERROR):
        r = TestClient(app, raise_server_exceptions=False).get("/boom?token=abc")
    assert r.status_code == 500
    assert r.json() == {"detail": "Internal server error.", "code": "internal_error"}
    assert "hunter2" not in r.text and "Traceback" not in r.text and "RuntimeError" not in r.text
    assert "RuntimeError" in caplog.text and "token=abc" not in caplog.text   # no query string in the log


# --- startup gate ---------------------------------------------------------------------------


def test_missing_forwarded_ips_warns_on_a_loopback_alpha_and_refuses_a_public_deployment():
    alpha = startup_problems(_settings())
    assert alpha.errors == [] and any("FORWARDED_ALLOW_IPS" in w for w in alpha.warnings)
    public = startup_problems(_settings(public_base_url="https://beta.example.test"))
    assert any("FORWARDED_ALLOW_IPS" in e for e in public.errors)
    fine = startup_problems(_settings(public_base_url="https://beta.example.test", forwarded_allow_ips="172.18.0.1",
                                       allowed_hosts="beta.example.test"))
    assert fine.errors == [] and fine.warnings == []
    assert startup_problems(Settings(env="development")).errors == []


def test_insecure_cookies_are_an_error_on_a_public_deployment():
    problems = startup_problems(_settings(public_base_url="https://b.example.test", forwarded_allow_ips="1.2.3.4",
                                          cookie_secure=False))
    assert any("Secure" in e for e in problems.errors)


def test_preflight_prints_the_warning_and_refuses_public_without_the_ips(tmp_path, monkeypatch, capsys):
    data = tmp_path / "vol"
    data.mkdir()
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(f"1 0 0:1 / {data.resolve()} rw - ext4 /dev/x rw\n")
    monkeypatch.setenv("BEANLOG_ENV", "production")
    monkeypatch.setenv("BEANLOG_DATA_DIR", str(data))
    monkeypatch.setenv("BEANLOG_DATABASE_URL", f"sqlite:///{data / 'beanlog.db'}")
    monkeypatch.delenv("BEANLOG_FORWARDED_ALLOW_IPS", raising=False)
    monkeypatch.setattr(preflight.os, "geteuid", lambda: 10001)
    monkeypatch.setenv("BEANLOG_PUBLIC_BASE_URL", "https://beta.example.test")
    get_settings.cache_clear()
    with pytest.raises(preflight.PreflightError, match="FORWARDED_ALLOW_IPS"):
        preflight.run({}, str(mountinfo))
    monkeypatch.delenv("BEANLOG_PUBLIC_BASE_URL")
    get_settings.cache_clear()
    with pytest.raises(preflight.PreflightError) as exc:   # warned, then stopped later for the missing schema
        preflight.run({}, str(mountinfo))
    assert "FORWARDED_ALLOW_IPS" not in str(exc.value)
    assert "warning" in capsys.readouterr().err


@pytest.mark.parametrize("configured, browser", [
    ("https://Beta.Example.test:443", "https://beta.example.test"),
    ("https://beta.example.test/", "https://beta.example.test"),
    ("http://beta.example.test:80", "http://beta.example.test"),
    ("https://beta.example.test:8443", "https://beta.example.test:8443"),
    ("https://b\u00fccher.example", "https://xn--bcher-kva.example"),
])
def test_public_base_url_is_normalised_to_the_form_browsers_send(configured, browser):
    from app.core.http import _origin_ok

    s = _settings(public_base_url=configured)
    assert s.public_base_url == browser and s.public_https == browser.startswith("https")
    assert _origin_ok(browser, s.public_base_url)
    assert _origin_ok(browser.upper().replace("HTTPS", "https").replace("HTTP", "http"), s.public_base_url)
    assert not _origin_ok("https://evil.example", s.public_base_url)


def test_public_base_url_must_be_an_origin():
    assert _settings(public_base_url="https://Beta.Example.test/").public_base_url == "https://beta.example.test"
    for bad in ("beta.example.test", "ftp://x.test", "https://x.test/app", "https://u:p@x.test", "https://x.test?q=1"):
        with pytest.raises(ValueError):
            _settings(public_base_url=bad)


# --- privileged environment (DB-5) --------------------------------------------------------------


def test_scrub_removes_only_the_privileged_variables():
    env = {"BEANLOG_MIGRATION_DATABASE_URL": "x", "BEANLOG_ADMIN_DATABASE_URL": "y", "BEANLOG_DATABASE_URL": "z", "PATH": "/bin"}
    assert sorted(hardening.scrub_privileged_environment(env)) == ["BEANLOG_ADMIN_DATABASE_URL", "BEANLOG_MIGRATION_DATABASE_URL"]
    assert env == {"BEANLOG_DATABASE_URL": "z", "PATH": "/bin"}


def test_the_serving_process_drops_privileged_variables_at_start(prod_env, monkeypatch, caplog):
    import os

    for name in hardening.PRIVILEGED_ENV:  # set through monkeypatch so the pop below is undone after the test
        monkeypatch.setenv(name, "postgresql+psycopg://maint@127.0.0.1/db" if name.endswith("_URL") else "/run/secrets/x")
    with caplog.at_level(logging.INFO):
        with TestClient(create_app(_settings())) as c:
            assert c.get("/health").status_code == 200
    assert not any(name in os.environ for name in hardening.PRIVILEGED_ENV)
    assert f"dropped {len(hardening.PRIVILEGED_ENV)} privileged" in caplog.text and "maint@" not in caplog.text


def test_runtime_env_helper_prints_unset_lines(capsys):
    import runpy

    runpy.run_module("app.ops.runtime_env", run_name="__main__")
    out = capsys.readouterr().out.splitlines()
    assert "unset BEANLOG_MIGRATION_DATABASE_URL" in out and "unset BEANLOG_ADMIN_DATABASE_URL" in out
