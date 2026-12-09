"""Authenticated test clients and isolated synthetic accounts (Phase 7A).

Every account here is synthetic and lives only in the per-test temp database.
"""

import itertools
from contextlib import contextmanager
from typing import Iterator

from fastapi.testclient import TestClient

from app.db.session import get_session_factory
from app.identity import service
from app.main import app

CSRF = {"X-BeanLog-CSRF": "1"}
PASSWORD = "correct horse battery staple"
_seq = itertools.count(1)


def new_account(email: str | None = None, password: str = PASSWORD) -> str:
    email = email or f"tester{next(_seq)}@example.test"
    db = get_session_factory()()
    try:
        service.create_account(db, email, password)
    finally:
        db.close()
    return email


def claim_fixture_workspace(email: str | None = None, password: str = PASSWORD) -> str:
    """Claim workspace 1 (created unclaimed by ``migrated_db``) so raw-SQL fixtures
    written with ``workspace_id = 1`` belong to the signed-in test account."""
    email = email or f"owner{next(_seq)}@example.test"
    db = get_session_factory()()
    try:
        service.claim_legacy(db, email, password)
    finally:
        db.close()
    return email


def login(client: TestClient, email: str, password: str = PASSWORD) -> dict:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


@contextmanager
def authed_client(email: str | None = None, claim: bool = False, password: str = PASSWORD, **kwargs) -> Iterator[TestClient]:
    """TestClient signed in (cookies) as a fresh or given account, CSRF header set."""
    with TestClient(app, headers=CSRF, **kwargs) as c:
        email = email or (claim_fixture_workspace() if claim else new_account())
        login(c, email, password)
        c.account_email = email  # type: ignore[attr-defined]
        CURRENT["cookies"] = c.cookies
        try:
            yield c
        finally:
            CURRENT.pop("cookies", None)


CURRENT: dict = {}


def same_session_client(**kwargs) -> TestClient:
    """Another TestClient sharing the current signed-in session's cookies (for
    concurrency tests that need one client per thread)."""
    return TestClient(app, headers=CSRF, cookies=CURRENT["cookies"], **kwargs)


def workspace_id_of(email: str) -> int:
    from sqlalchemy import select

    from app.identity.models import UserAccount, WorkspaceMembership

    db = get_session_factory()()
    try:
        return db.scalar(
            select(WorkspaceMembership.workspace_id)
            .join(UserAccount, UserAccount.id == WorkspaceMembership.user_id)
            .where(UserAccount.email_normalized == email.lower())
        )
    finally:
        db.close()

# Statements every authenticated request spends resolving its session (one join).
AUTH_STATEMENTS = 1


def relogin(client: TestClient) -> None:
    """Sign in again after a test moves the fake clock past the session's lifetime."""
    login(client, client.account_email)  # type: ignore[attr-defined]
