"""Accounts, sessions, refresh rotation, throttling, CSRF and route protection (ADR-10)."""

import logging
import re
from datetime import timedelta

import pytest

from tests import dbraw
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import clock as clock_mod
from app.db.session import get_admin_session_factory
from app.identity import passwords, service, tokens
from app.identity.models import AuthEvent, AuthSession, UserAccount
from app.main import app
from tests.auth_helpers import CSRF, PASSWORD, authed_client, login, new_account

L = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
ME = "/api/v1/auth/session"


@pytest.fixture
def web(migrated_db):
    with TestClient(app, headers=CSRF) as c:
        yield c


@pytest.fixture
def now(monkeypatch):
    """Advanceable identity clock (only app.core.clock.utcnow is used by identity)."""
    from tests.auth_helpers import IdentityClock

    state = IdentityClock()
    state["t"] = clock_mod.utcnow()
    monkeypatch.setattr(clock_mod, "utcnow", lambda: state["t"])
    return state


def _db():
    return get_admin_session_factory()()


def _mobile_login(c, email, password=PASSWORD, label="iPhone"):
    r = c.post(L, json={"email": email, "password": password, "client": "mobile", "device_label": label})
    assert r.status_code == 200, r.text
    return r.json()


# --- passwords and accounts --------------------------------------------------------


def test_production_argon2id_parameters():
    from argon2 import Type

    h = passwords._hasher if passwords._hasher.memory_cost == 19 * 1024 else None
    # the conftest swaps in a cheap hasher; the module constants are the production ones
    import importlib

    fresh = importlib.reload(passwords)
    try:
        assert fresh._hasher.type is Type.ID
        assert (fresh._hasher.memory_cost, fresh._hasher.time_cost, fresh._hasher.parallelism) == (19 * 1024, 2, 1)
        assert fresh.hash_password("x" * 12).startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    finally:
        from argon2 import PasswordHasher

        fresh._hasher = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1, type=Type.ID)
        fresh._DUMMY_HASH = fresh._hasher.hash("dummy-for-tests")
    del h


@pytest.mark.parametrize("pw,code", [
    ("short", "password_too_short"), ("x" * 300, "password_too_long"), ("password1234", "password_too_common"),
    ("aaaaaaaaaaaaaaaa", "password_too_common"), ("            ", "password_blank"),
])
def test_password_policy(pw, code):
    assert passwords.policy_problem(pw) == code
    assert passwords.policy_problem("correct horse battery staple") is None
    assert passwords.policy_problem("someone@example.test", "someone@example.test") == "password_matches_email"


def test_email_normalisation_and_db_uniqueness(migrated_db):
    new_account("Owner@Example.Test")
    db = _db()
    try:
        user = db.scalar(select(UserAccount))
        assert user.email == "Owner@Example.Test" and user.email_normalized == "owner@example.test"
        assert user.password_hash.startswith("$argon2id$") and PASSWORD not in user.password_hash
        db.rollback()
        with pytest.raises(Exception) as exc:
            service.create_account(db, "  OWNER@example.test ", PASSWORD)
        assert getattr(exc.value, "code", "") == "account_unavailable"
    finally:
        db.close()
    con = dbraw.raw(role="owner")
    with pytest.raises(dbraw.IntegrityError):
        con.execute("INSERT INTO user_account (public_id,email,email_normalized,password_hash,password_changed_at,created_at,updated_at) "
                    "VALUES ('00000000-0000-7000-8000-0000000000a1','a','owner@example.test','$argon2id$x','2026-01-01','2026-01-01','2026-01-01')")
    with pytest.raises(dbraw.IntegrityError, match="password_hash_argon2id"):
        con.execute("INSERT INTO user_account (public_id,email,email_normalized,password_hash,password_changed_at,created_at,updated_at) "
                    "VALUES ('00000000-0000-7000-8000-0000000000a2','b','b@example.test','plaintext','2026-01-01','2026-01-01','2026-01-01')")
    con.close()


# --- login ------------------------------------------------------------------------


def test_login_sets_hardened_cookies_and_session(web):
    email = new_account()
    r = web.post(L, json={"email": email.upper(), "password": PASSWORD})
    assert r.status_code == 200
    body = r.json()
    assert "access_token" not in body and "refresh_token" not in body  # never in a browser body
    assert body["account"]["email"] == email and body["workspace"]["role"] == "owner"
    cookies = r.headers.get_list("set-cookie")
    at = next(c for c in cookies if c.startswith("beanlog_at="))
    rt = next(c for c in cookies if c.startswith("beanlog_rt="))
    for c in (at, rt):
        assert "HttpOnly" in c and "SameSite=strict" in c.replace("Strict", "strict")
    assert "Path=/api;" in at or at.endswith("Path=/api")
    assert "Path=/api/v1/auth" in rt
    assert "secure" not in at.lower()  # development; production default is Secure (below)
    assert r.headers["cache-control"] == "no-store"
    assert web.get(ME).json()["account"]["email"] == email


def test_secure_cookie_default_in_production(monkeypatch):
    from app.core.config import Settings

    assert Settings(env="production").secure_cookies is True
    assert Settings(env="development").secure_cookies is False
    assert Settings(env="production", cookie_secure=False).secure_cookies is False


def test_wrong_password_and_unknown_account_are_indistinguishable(web):
    email = new_account()
    wrong = web.post(L, json={"email": email, "password": "not the password at all"})
    unknown = web.post(L, json={"email": "nobody@example.test", "password": "not the password at all"})
    malformed = web.post(L, json={"email": "not-an-email", "password": "x"})
    for r in (wrong, unknown, malformed):
        assert r.status_code == 401 and r.json() == {"detail": "The email or password is incorrect.", "code": "invalid_credentials"}
    assert "set-cookie" not in wrong.headers


def test_disabled_account_cannot_sign_in_and_loses_sessions(web):
    email = new_account()
    login(web, email)
    db = _db()
    user = db.scalar(select(UserAccount))
    user.disabled_at = clock_mod.utcnow()
    db.commit()
    db.close()
    assert web.get(ME).status_code == 401
    assert web.post(L, json={"email": email, "password": PASSWORD}).json()["code"] == "invalid_credentials"


def test_login_rate_limit_per_account_with_retry_after(web):
    email = new_account()
    for _ in range(service.LOGIN_ACCOUNT_LIMIT):
        assert web.post(L, json={"email": email, "password": "wrong password!!"}).status_code == 401
    r = web.post(L, json={"email": email, "password": PASSWORD})  # even the right password waits
    assert r.status_code == 429 and r.json()["code"] == "too_many_attempts"
    assert 1 <= int(r.headers["retry-after"]) <= 15 * 60 + 1
    other = new_account()
    assert web.post(L, json={"email": other, "password": PASSWORD}).status_code == 200  # other accounts unaffected


def test_rate_limit_window_expires_and_is_persisted(web, now):
    email = new_account()
    for _ in range(service.LOGIN_ACCOUNT_LIMIT):
        web.post(L, json={"email": email, "password": "wrong password!!"})
    assert web.post(L, json={"email": email, "password": PASSWORD}).status_code == 429
    from app.db.session import reset_db_state

    reset_db_state()  # a "restart": counters live in the database, not in memory
    assert web.post(L, json={"email": email, "password": PASSWORD}).status_code == 429
    now["t"] += timedelta(minutes=16)
    assert web.post(L, json={"email": email, "password": PASSWORD}).status_code == 200


def test_login_rate_limit_per_client(web):
    for i in range(service.LOGIN_CLIENT_LIMIT):
        web.post(L, json={"email": f"spray{i}@example.test", "password": "whatever-password"})
    assert web.post(L, json={"email": "spray-final@example.test", "password": "x"}).status_code == 429


def test_secrets_never_logged(web, caplog):
    caplog.set_level(logging.DEBUG)
    email = new_account()
    data = _mobile_login(web, email)
    web.post(L, json={"email": email, "password": "wrong password!!"})
    web.post(REFRESH, json={"refresh_token": data["refresh_token"]})
    web.post(REFRESH, json={"refresh_token": data["refresh_token"]})
    text = "\n".join(r.getMessage() for r in caplog.records)
    for secret in (PASSWORD, "wrong password!!", data["access_token"], data["refresh_token"],
                   tokens.digest(data["access_token"]), email):
        assert secret not in text


def test_audit_trail_has_no_secrets(web):
    email = new_account()
    login(web, email)
    web.post(L, json={"email": email, "password": "wrong password!!"})
    db = _db()
    events = [e.event_type for e in db.scalars(select(AuthEvent).order_by(AuthEvent.id))]
    db.close()
    if dbraw.is_pg():
        assert events == ["account_created", "login_attempt_reserved", "login_succeeded",
                          "login_attempt_reserved", "login_failed"]
    else:
        assert events == ["account_created", "login_succeeded", "login_failed"]


# --- sessions, expiry, refresh --------------------------------------------------------


def test_access_expiry_then_refresh_rotates_cookies(web, now):
    login(web, new_account())
    now["t"] += timedelta(minutes=16)
    r = web.get(ME)
    assert r.status_code == 401 and r.json()["code"] == "access_expired"
    old_rt = web.cookies.get("beanlog_rt", path="/api/v1/auth")
    r = web.post(REFRESH)
    assert r.status_code == 200
    assert web.cookies.get("beanlog_rt", path="/api/v1/auth") != old_rt
    assert web.get(ME).status_code == 200


def test_refresh_token_reuse_revokes_the_session(web, now):
    email = new_account()
    t1 = _mobile_login(web, email)
    t2 = web.post(REFRESH, json={"refresh_token": t1["refresh_token"]}).json()
    now["t"] += timedelta(seconds=31)  # past the grace period
    r = web.post(REFRESH, json={"refresh_token": t1["refresh_token"]})
    assert r.status_code == 401 and r.json()["code"] == "session_invalid"
    # the whole session is gone: the legitimate successor and its access token too
    assert web.post(REFRESH, json={"refresh_token": t2["refresh_token"]}).status_code == 401
    bearer = {"Authorization": f"Bearer {t2['access_token']}"}
    assert web.get(ME, headers=bearer).status_code == 401
    db = _db()
    assert db.scalar(select(AuthSession.revoke_reason)) == "reuse_detected"
    db.close()


def test_refresh_grace_handles_lost_response_and_parallel_tabs(web, now):
    """Two refreshes with the same token inside the grace period both succeed (siblings);
    using either sibling retires the other; replaying after the grace period revokes."""
    t1 = _mobile_login(web, new_account())
    a = web.post(REFRESH, json={"refresh_token": t1["refresh_token"]}).json()
    now["t"] += timedelta(seconds=5)
    b = web.post(REFRESH, json={"refresh_token": t1["refresh_token"]}).json()  # lost response / other tab
    assert a["refresh_token"] != b["refresh_token"]
    # a's access token was superseded by b's: it reports access_expired (refresh), not "signed out"
    r = web.get(ME, headers={"Authorization": f"Bearer {a['access_token']}"})
    assert r.json()["code"] == "access_expired"
    c = web.post(REFRESH, json={"refresh_token": a["refresh_token"]})  # cookie jar held a's token
    assert c.status_code == 200
    now["t"] += timedelta(seconds=40)
    assert web.post(REFRESH, json={"refresh_token": b["refresh_token"]}).status_code == 401  # retired sibling → reuse
    assert web.get(ME, headers={"Authorization": f"Bearer {c.json()['access_token']}"}).status_code == 401


def test_refresh_idle_and_absolute_expiry(web, now):
    t1 = _mobile_login(web, new_account())
    now["t"] += timedelta(days=15)
    assert web.post(REFRESH, json={"refresh_token": t1["refresh_token"]}).status_code == 401
    t2 = _mobile_login(web, new_account())
    for _ in range(8):  # keep refreshing inside the idle window ...
        now["t"] += timedelta(days=10)
        r = web.post(REFRESH, json={"refresh_token": t2["refresh_token"]})
        assert r.status_code == 200
        t2 = r.json()
    now["t"] += timedelta(days=10)  # ... but the session ends after 90 days regardless (day 90)
    assert web.post(REFRESH, json={"refresh_token": t2["refresh_token"]}).status_code == 401


def test_logout_revokes_and_clears_even_with_expired_access(web, now):
    login(web, new_account())
    now["t"] += timedelta(minutes=20)
    r = web.post("/api/v1/auth/logout")
    assert r.status_code == 204
    assert any(c.startswith('beanlog_at=""') or "Max-Age=0" in c for c in r.headers.get_list("set-cookie"))
    db = _db()
    assert db.scalar(select(AuthSession.revoke_reason)) == "logout"
    db.close()
    assert web.post(REFRESH).status_code == 401


def test_logout_all_and_device_revocation(migrated_db):
    email = new_account()
    with authed_client(email) as one, authed_client(email) as two, authed_client(email) as three:
        devices = one.get("/api/v1/auth/sessions").json()
        assert len(devices) == 3 and sum(d["current"] for d in devices) == 1
        victim = next(d for d in two.get("/api/v1/auth/sessions").json() if d["current"])
        assert one.delete(f"/api/v1/auth/sessions/{victim['public_id']}").status_code == 204
        assert two.get(ME).status_code == 401 and one.get(ME).status_code == 200
        assert one.post("/api/v1/auth/logout-all").status_code == 204
        assert one.get(ME).status_code == 401 and three.get(ME).status_code == 401
    other = new_account()
    with authed_client(other) as c, authed_client() as d:
        mine = c.get("/api/v1/auth/sessions").json()[0]["public_id"]
        assert d.delete(f"/api/v1/auth/sessions/{mine}").status_code == 404  # not someone else's
        assert c.get(ME).status_code == 200
        # malformed ids are "not found" on both backends (PostgreSQL once answered 500)
        for bad in ("x" * 36, "zzzzzzzz-zzzz-zzzz-zzzz-zzzzzzzzzzzz"):
            assert c.delete(f"/api/v1/auth/sessions/{bad}").status_code == 404
        # the canonical form is matched whatever the case
        assert c.delete(f"/api/v1/auth/sessions/{mine.upper()}").status_code == 204
        assert c.get(ME).status_code == 401


def test_password_change_revokes_other_sessions(migrated_db):
    email = new_account()
    with authed_client(email) as here, authed_client(email) as there:
        bad = here.post("/api/v1/auth/password", json={"current_password": "wrong password!!", "new_password": "another long passphrase"})
        assert bad.status_code == 422
        r = here.post("/api/v1/auth/password", json={"current_password": PASSWORD, "new_password": "another long passphrase"})
        assert r.status_code == 204
        assert here.get(ME).status_code == 200 and there.get(ME).status_code == 401
        assert here.post(L, json={"email": email, "password": PASSWORD}).status_code == 401
        assert here.post(L, json={"email": email, "password": "another long passphrase"}).status_code == 200


def test_mobile_bearer_contract(web):
    data = _mobile_login(web, new_account())
    assert data["token_type"] == "Bearer"
    assert data["access_token"].startswith("blat_") and data["refresh_token"].startswith("blrt_")
    assert "set-cookie" not in web.post(L, json={"email": data["account"]["email"], "password": PASSWORD, "client": "mobile"}).headers
    bearer = {"Authorization": f"Bearer {data['access_token']}"}
    with TestClient(app) as bare:  # no cookies, no CSRF header: bearer requests need neither
        assert bare.get(ME, headers=bearer).json()["session"]["client"] == "mobile"
        assert bare.post("/api/v1/roasters", json={"name": "Phone"}, headers=bearer).status_code == 201
        assert bare.get(ME, headers={"Authorization": "Bearer " + data["refresh_token"]}).status_code == 401  # wrong kind
        assert bare.get(ME, headers={"Authorization": "Basic abc"}).status_code == 401
        assert bare.post("/api/v1/auth/logout", headers=bearer).status_code == 204
        assert bare.get(ME, headers=bearer).status_code == 401


# --- registration -------------------------------------------------------------------


def test_registration_closed_by_default(web):
    r = web.post("/api/v1/auth/register", json={"email": "new@example.test", "password": PASSWORD, "invite_code": "x"})
    assert r.status_code == 403 and r.json()["code"] == "registration_closed"
    assert web.get("/api/v1/auth/config").json()["registration"] == "closed"


def test_invite_registration_single_use(web, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setenv("BEANLOG_REGISTRATION", "invite")
    get_settings.cache_clear()
    db = _db()
    code = service.create_invite(db)
    db.close()
    bad = web.post("/api/v1/auth/register", json={"email": "n@example.test", "password": PASSWORD, "invite_code": "blinv_" + "x" * 43})
    assert bad.status_code == 403 and bad.json()["code"] == "invite_invalid"
    weak = web.post("/api/v1/auth/register", json={"email": "n@example.test", "password": "short", "invite_code": code})
    assert weak.status_code == 422
    ok = web.post("/api/v1/auth/register", json={"email": "n@example.test", "password": PASSWORD, "invite_code": code})
    assert ok.status_code == 201
    again = web.post("/api/v1/auth/register", json={"email": "m@example.test", "password": PASSWORD, "invite_code": code})
    assert again.status_code == 403
    db = _db()
    service_code = service.create_invite(db)
    db.close()
    dup = web.post("/api/v1/auth/register", json={"email": "N@example.test", "password": PASSWORD, "invite_code": service_code})
    assert dup.status_code == 409 and dup.json()["code"] == "account_unavailable"
    assert login(web, "n@example.test")["workspace"]["role"] == "owner"


# --- request protections ------------------------------------------------------------------


def test_csrf_header_required_for_cookie_requests(migrated_db):
    email = new_account()
    with TestClient(app) as c:
        assert c.post(L, json={"email": email, "password": PASSWORD}).json()["code"] == "csrf_header_missing"
        assert c.post(L, json={"email": email, "password": PASSWORD}, headers=CSRF).status_code == 200
        r = c.post("/api/v1/roasters", json={"name": "Forged"})
        assert r.status_code == 403 and r.json()["code"] == "csrf_header_missing"
        assert c.get("/api/v1/roasters").status_code == 200  # safe methods unaffected
        for site in ("cross-site", "same-site"):
            r = c.post("/api/v1/roasters", json={"name": "x"}, headers={**CSRF, "Sec-Fetch-Site": site})
            assert r.status_code == 403 and r.json()["code"] == "cross_site_request"
        assert c.post("/api/v1/roasters", json={"name": "ok"}, headers={**CSRF, "Sec-Fetch-Site": "same-origin"}).status_code == 201


def test_allowed_hosts(migrated_db, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setenv("BEANLOG_ALLOWED_HOSTS", "beanlog.localhost")
    get_settings.cache_clear()
    with TestClient(app, headers=CSRF) as c:
        assert c.get("/api/v1/auth/config").status_code == 421
        assert c.get("/health").status_code == 200  # probes are not host-restricted
    with TestClient(app, headers=CSRF, base_url="http://beanlog.localhost") as c:
        assert c.get("/api/v1/auth/config").status_code == 200


def test_every_product_route_requires_authentication(migrated_db):
    paths = app.openapi()["paths"]
    open_routes = {"/api/v1", "/api/v1/auth/login", "/api/v1/auth/refresh", "/api/v1/auth/logout",
                   "/api/v1/auth/register", "/api/v1/auth/config", "/api/v1/auth/recovery/redeem"}
    checked = 0
    with TestClient(app, headers=CSRF) as c:
        for path, ops in paths.items():
            if not path.startswith("/api/") or path in open_routes:
                continue
            url = re.sub(r"{[^}]+}", "1", path)
            if "sessions/1" in url:
                url = url.replace("sessions/1", "sessions/" + "0" * 36)
            for method in ops:
                r = c.request(method.upper(), url, json={})
                assert r.status_code == 401, (method, url, r.status_code)
                assert r.json()["code"] == "not_authenticated"
                checked += 1
        # a forged or malformed cookie is not a session either
        c.cookies.set("beanlog_at", "blat_" + "A" * 43, path="/api")
        assert c.get("/api/v1/coffees").json()["code"] == "session_invalid"
    assert checked >= 110


def test_api_responses_are_not_cacheable(api):
    for path in ("/api/v1/coffees", "/api/v1/auth/session", "/api/v1/intelligence/overview"):
        r = api.get(path)
        assert r.headers["cache-control"] == "no-store" and r.headers["x-content-type-options"] == "nosniff"


def test_legacy_workspace_is_unreachable_until_claimed(migrated_db):
    """`migrated_db` creates workspace 1 unclaimed: no session can reach it, and a new
    account gets its own empty workspace, never the legacy one."""
    con = dbraw.raw(role="owner")
    con.execute("INSERT INTO roaster (workspace_id, public_id, name, is_favorite, created_at, updated_at) "
                "VALUES (1, '00000000-0000-7000-8000-00000000abcd', 'Legacy', FALSE, '2025-01-01', '2025-01-01')")
    con.commit()
    con.close()
    with authed_client() as c:
        assert c.get("/api/v1/roasters").json()["total"] == 0
    db = _db()
    service.claim_legacy(db, "owner@example.test", PASSWORD)
    db.close()
    with pytest.raises(Exception):
        db = _db()
        try:
            service.claim_legacy(db, "second@example.test", PASSWORD)
        finally:
            db.close()
    with authed_client(email="owner@example.test") as c:
        assert [r["name"] for r in c.get("/api/v1/roasters").json()["items"]] == ["Legacy"]


# --- independent review findings (Phase 7A) ------------------------------------------


def test_retired_sibling_is_reuse_even_inside_the_grace_period(web, now):
    """M1: thief refreshes with a stolen token within the grace period (gets a sibling);
    the owner's child is used, retiring the thief's sibling; presenting the retired
    sibling must revoke the session, not start a second chain."""
    t1 = _mobile_login(web, new_account())
    owner = web.post(REFRESH, json={"refresh_token": t1["refresh_token"]}).json()
    now["t"] += timedelta(seconds=2)
    thief = web.post(REFRESH, json={"refresh_token": t1["refresh_token"]}).json()  # grace sibling
    owner2 = web.post(REFRESH, json={"refresh_token": owner["refresh_token"]})
    assert owner2.status_code == 200
    now["t"] += timedelta(seconds=2)
    r = web.post(REFRESH, json={"refresh_token": thief["refresh_token"]})
    assert r.status_code == 401
    assert web.post(REFRESH, json={"refresh_token": owner2.json()["refresh_token"]}).status_code == 401
    db = _db()
    assert db.scalar(select(AuthSession.revoke_reason)) == "reuse_detected"
    db.close()


def test_password_change_is_throttled(migrated_db):
    """M2: the current-password check shares the account's sign-in budget."""
    email = new_account()
    with authed_client(email) as c:
        codes = [
            c.post("/api/v1/auth/password", json={"current_password": f"wrong guess {i}!!", "new_password": "another long passphrase"}).status_code
            for i in range(service.LOGIN_ACCOUNT_LIMIT + 1)
        ]
        assert codes[: service.LOGIN_ACCOUNT_LIMIT] == [422] * service.LOGIN_ACCOUNT_LIMIT
        assert codes[-1] == 429
        r = c.post("/api/v1/auth/password", json={"current_password": PASSWORD, "new_password": "another long passphrase"})
        assert r.status_code == 429 and "retry-after" in r.headers  # even the right one waits


def test_parallel_login_burst_gets_at_most_the_limit_of_guesses(migrated_db):
    """L2: attempts are counted before the slow verify, so concurrency cannot multiply them."""
    from concurrent.futures import ThreadPoolExecutor

    email = new_account()
    with TestClient(app, headers=CSRF) as c:
        with ThreadPoolExecutor(max_workers=12) as pool:
            codes = list(pool.map(lambda i: c.post(L, json={"email": email, "password": f"wrong guess {i}!!"}).status_code, range(24)))
    assert codes.count(401) <= service.LOGIN_ACCOUNT_LIMIT
    assert set(codes) <= {401, 429, 503}


def test_successful_logins_do_not_exhaust_the_client_budget(web):
    email = new_account()
    for _ in range(service.LOGIN_CLIENT_LIMIT + 3):
        assert web.post(L, json={"email": email, "password": PASSWORD}).status_code == 200


def test_registration_conflicts_count_against_the_client(web, monkeypatch):
    """L3: an invite holder cannot probe arbitrary addresses for existing accounts."""
    from app.core.config import get_settings

    monkeypatch.setenv("BEANLOG_REGISTRATION", "invite")
    get_settings.cache_clear()
    db = _db()
    code = service.create_invite(db)
    db.close()
    taken = [new_account() for _ in range(service.REGISTER_CLIENT_LIMIT)]
    codes = [web.post("/api/v1/auth/register", json={"email": e, "password": PASSWORD, "invite_code": code}).status_code for e in taken]
    assert codes == [409] * service.REGISTER_CLIENT_LIMIT
    r = web.post("/api/v1/auth/register", json={"email": "fresh@example.test", "password": PASSWORD, "invite_code": code})
    assert r.status_code == 429


def test_operator_can_disable_an_account(migrated_db):
    """L5: `disable-account` ends sessions and blocks sign-in."""
    from app.identity import admin

    email = new_account()
    with authed_client(email) as c:
        assert admin.main(["disable-account", "--email", email]) == 0
        assert c.get(ME).status_code == 401
        assert c.post(L, json={"email": email, "password": PASSWORD}).status_code == 401
