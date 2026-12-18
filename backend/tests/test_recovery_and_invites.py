"""Operator-issued recovery tokens and e-mail-bound invites (Phase 8A, S-4). Synthetic accounts only."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import clock as clock_mod
from app.core.config import get_settings
from app.db.session import get_admin_session_factory
from app.identity import admin, service, tokens
from app.identity.models import AuthEvent, AuthSession, RecoveryToken
from app.main import app
from tests.auth_helpers import CSRF, PASSWORD, login, new_account

REDEEM = "/api/v1/auth/recovery/redeem"
NEW_PASSWORD = "another sturdy passphrase 42"


@pytest.fixture
def web(migrated_db):
    with TestClient(app, headers=CSRF) as c:
        yield c


@pytest.fixture
def now(monkeypatch):
    from tests.auth_helpers import IdentityClock

    state = IdentityClock()
    state["t"] = clock_mod.utcnow()
    monkeypatch.setattr(clock_mod, "utcnow", lambda: state["t"])
    return state


def _db():
    return get_admin_session_factory()()


def _issue(email: str, ttl: timedelta = timedelta(hours=1)) -> str:
    db = _db()
    try:
        return service.issue_recovery(db, email, ttl)
    finally:
        db.close()


def _redeem(web, token: str, password: str = NEW_PASSWORD):
    return web.post(REDEEM, json={"token": token, "new_password": password})


def _sign_in_attempt(email: str, password: str) -> int:
    with TestClient(app, headers=CSRF) as c:
        return c.post("/api/v1/auth/login", json={"email": email, "password": password}).status_code


def test_redeem_sets_password_revokes_every_session_and_is_single_use(web):
    email = new_account()
    other = TestClient(app, headers=CSRF)
    other.__enter__()
    try:
        login(web, email)
        login(other, email)
        token = _issue(email)
        r = _redeem(web, token)
        assert r.status_code == 204
        assert web.get("/api/v1/auth/session").status_code == 401
        assert other.get("/api/v1/auth/session").status_code == 401
        assert _sign_in_attempt(email, PASSWORD) == 401
        assert _sign_in_attempt(email, NEW_PASSWORD) == 200
        again = _redeem(web, token, "yet another long passphrase 7")
        assert again.status_code == 403 and again.json()["code"] == "recovery_invalid"
        assert _sign_in_attempt(email, NEW_PASSWORD) == 200  # the second attempt changed nothing
    finally:
        other.__exit__(None, None, None)
    db = _db()
    try:
        assert db.scalar(select(AuthEvent.id).where(AuthEvent.event_type == "password_recovered")) is not None
    finally:
        db.close()


def test_token_is_stored_only_as_a_digest_and_has_the_documented_shape(web):
    email = new_account()
    token = _issue(email)
    assert token.startswith("blrc_") and tokens.well_formed(token, tokens.RECOVERY_PREFIX)
    db = _db()
    try:
        row = db.scalar(select(RecoveryToken))
        assert row.token_hash == tokens.digest(token) and token not in row.token_hash
    finally:
        db.close()


def test_expired_token_is_refused_with_the_generic_error(web, now):
    email = new_account()
    token = _issue(email, timedelta(minutes=30))
    now["t"] += timedelta(minutes=31)
    r = _redeem(web, token)
    assert r.status_code == 403 and r.json()["code"] == "recovery_invalid"
    assert _sign_in_attempt(email, PASSWORD) == 200


def test_default_lifetime_is_one_hour(web, now):
    email = new_account()
    db = _db()
    try:
        token = service.issue_recovery(db, email)
    finally:
        db.close()
    now["t"] += timedelta(minutes=59)
    assert _redeem(web, token).status_code == 204


def test_a_new_token_supersedes_older_unused_ones(web):
    email = new_account()
    first, second = _issue(email), _issue(email)
    assert _redeem(web, first).json()["code"] == "recovery_invalid"
    assert _redeem(web, second).status_code == 204


def test_unknown_malformed_and_disabled_all_answer_alike(web):
    email = new_account()
    token = _issue(email)
    db = _db()
    try:
        service.disable_account(db, email)
    finally:
        db.close()
    bodies = []
    for bad in ("blrc_" + "x" * 43, "garbage", "", token):
        r = _redeem(web, bad) if bad else web.post(REDEEM, json={"token": "", "new_password": NEW_PASSWORD})
        bodies.append((r.status_code, r.json().get("code")))
    assert bodies[0] == (403, "recovery_invalid") and bodies[1] == (403, "recovery_invalid")
    assert bodies[3] == (403, "recovery_invalid")  # a disabled account cannot be revived by recovery
    assert bodies[2][0] == 422  # empty token fails the request shape, nothing account-specific


def test_weak_password_is_rejected_and_the_token_survives(web):
    email = new_account()
    token = _issue(email)
    weak = _redeem(web, token, "short")
    assert weak.status_code == 422
    assert weak.json()["errors"][0]["field"] == "new_password"
    assert _redeem(web, token).status_code == 204


def test_redeem_resets_the_sign_in_lockout(web):
    email = new_account()
    for _ in range(5):
        assert web.post("/api/v1/auth/login", json={"email": email, "password": "wrong wrong wrong"}).status_code in (401, 429)
    assert web.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD}).status_code == 429
    token = _issue(email)
    assert _redeem(web, token).status_code == 204
    assert _sign_in_attempt(email, NEW_PASSWORD) == 200


def test_redeem_is_rate_limited_per_client(web):
    codes = [_redeem(web, "blrc_" + "y" * 43).status_code for _ in range(12)]
    assert codes[:10] == [403] * 10
    assert codes[10] == 429
    limited = _redeem(web, "blrc_" + "y" * 43)
    assert limited.status_code == 429 and limited.json()["code"] == "too_many_attempts" and "retry-after" in limited.headers
    # a valid token is also refused while throttled (the budget is per client, not per token)
    email = new_account()
    assert _redeem(web, _issue(email)).status_code == 429


def test_redeem_needs_the_csrf_header_without_a_bearer_token(migrated_db):
    with TestClient(app) as c:
        r = c.post(REDEEM, json={"token": "blrc_" + "z" * 43, "new_password": NEW_PASSWORD})
        assert r.status_code == 403 and r.json()["code"] == "csrf_header_missing"


def test_redeem_never_logs_secrets(web, caplog):
    email = new_account()
    token = _issue(email)
    with caplog.at_level("DEBUG"):
        _redeem(web, token)
    text = caplog.text
    assert token not in text and NEW_PASSWORD not in text and email not in text


def test_issue_validates_ttl_and_account(migrated_db):
    email = new_account()
    db = _db()
    try:
        with pytest.raises(Exception):
            service.issue_recovery(db, email, timedelta(days=2))
        with pytest.raises(Exception):
            service.issue_recovery(db, "nobody@example.test")
    finally:
        db.close()


def test_cli_issue_recovery_prints_a_working_token(web, capsys):
    email = new_account()
    assert admin.main(["issue-recovery", "--email", email, "--minutes", "5"]) == 0
    token = capsys.readouterr().out.strip().rsplit(": ", 1)[1]
    assert _redeem(web, token).status_code == 204


# --- invites bound to an e-mail ---------------------------------------------------------


@pytest.fixture
def invites_open(monkeypatch):
    monkeypatch.setenv("BEANLOG_REGISTRATION", "invite")
    get_settings.cache_clear()


def _register(web, email: str, code: str):
    return web.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD, "invite_code": code})


def test_bound_invite_accepts_only_its_email(web, invites_open):
    db = _db()
    try:
        code = service.create_invite(db, email="Friend@Example.test")
    finally:
        db.close()
    wrong = _register(web, "someone-else@example.test", code)
    assert wrong.status_code == 403 and wrong.json()["code"] == "invite_invalid"
    ok = _register(web, "friend@example.TEST", code)  # case-insensitive
    assert ok.status_code == 201


def test_mismatch_leaves_the_invite_unused_and_counts_as_a_failure(web, invites_open):
    db = _db()
    try:
        code = service.create_invite(db, email="friend@example.test")
    finally:
        db.close()
    for _ in range(10):
        assert _register(web, "x@example.test", code).status_code == 403
    assert _register(web, "friend@example.test", code).status_code == 429  # budget spent by the mismatches


def test_unbound_invite_keeps_working_for_any_email(web, invites_open):
    db = _db()
    try:
        code = service.create_invite(db)
    finally:
        db.close()
    assert _register(web, "anyone@example.test", code).status_code == 201


def test_invalid_bound_email_is_refused_at_creation(migrated_db):
    db = _db()
    try:
        with pytest.raises(Exception):
            service.create_invite(db, email="not an email")
    finally:
        db.close()


def test_cli_requires_an_email_or_an_explicit_any_email(migrated_db, capsys):
    with pytest.raises(SystemExit):
        admin.main(["create-invite"])
    assert admin.main(["create-invite", "--email", "pal@example.test"]) == 0
    assert admin.main(["create-invite", "--any-email"]) == 0
    capsys.readouterr()
    assert admin.main(["list-invites"]) == 0
    out = capsys.readouterr().out
    assert "pal@example.test" in out and "(any e-mail)" in out
