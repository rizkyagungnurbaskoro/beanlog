"""A write that races or queues behind an account deletion must fail and leave no rows (review P2-2).

The request is authenticated before the purge and reaches its write after it: the stale, verified
principal is replayed (``authenticate_access`` patched), which is exactly the state of a request that
was in flight. Both backends; the PostgreSQL variant forces the overlap with the purge's own lock."""

import pytest
from fastapi.testclient import TestClient

from app.db.session import WORKSPACE_LOCK_NS, get_admin_session_factory, get_session_factory
from app.identity import service
from app.main import app
from app.ops import account_portability as portability
from tests import dbraw
from tests.account_helpers import populate
from tests.auth_helpers import CSRF, authed_client
from tests.inv_helpers import post

COOKIE = "beanlog_at"


def _stale_principal(client):
    db = get_session_factory()()
    try:
        return service.authenticate_access(db, client.cookies[COOKIE])
    finally:
        db.close()


def _purge(client):
    db = get_admin_session_factory()()
    try:
        portability.delete_account(db, client.account_email, confirm_email=client.account_email)
    finally:
        db.close()


def _rows(ws: int) -> int:
    return sum(dbraw.read(f"SELECT count(*) FROM {t.name} WHERE workspace_id = ?", (ws,))[0][0]
               for t in portability._owned_tables())


@pytest.fixture
def stale(migrated_db, monkeypatch):
    with authed_client() as a:
        populate(a, "race")
        ws = dbraw.read("SELECT m.workspace_id FROM workspace_membership m JOIN user_account u ON u.id = m.user_id"
                        " WHERE u.email_normalized = ?", (a.account_email,))[0][0]
        principal = _stale_principal(a)
        yield a, ws, principal, monkeypatch


def _replay(monkeypatch, principal):
    monkeypatch.setattr(service, "authenticate_access", lambda db, token: principal)


def test_orm_write_after_the_purge_is_refused_and_leaves_no_rows(stale):
    a, ws, principal, mp = stale
    _purge(a)
    assert _rows(ws) == 0
    _replay(mp, principal)
    with TestClient(app, headers=CSRF, raise_server_exceptions=False) as late:
        late.cookies.set(COOKIE, "blat_" + "a" * 43)
        r = late.post("/api/v1/roasters", json={"name": "Ghost Roasters"})
        assert r.status_code == 401 and r.json()["code"] == "session_invalid", r.text
        r = late.post("/api/v1/coffees", json={"name": "Ghost Coffee"})
        assert r.status_code == 401
    assert _rows(ws) == 0


def test_ledger_write_after_the_purge_is_refused_and_leaves_no_rows(stale):
    a, ws, principal, mp = stale
    _purge(a)
    _replay(mp, principal)
    with TestClient(app, headers=CSRF, raise_server_exceptions=False) as late:
        late.cookies.set(COOKIE, "blat_" + "a" * 43)
        r = post(late, "/api/v1/brews", {"bag_id": 1, "method": "pour_over"})
        assert r.status_code == 401, r.text
        r = post(late, "/api/v1/coffees/1/bags", {"purchased_weight_mg": 250_000})
        assert r.status_code == 401, r.text
    assert _rows(ws) == 0


def _blocked_backends() -> int:
    """Backends of this database waiting for an advisory, row or transaction lock (transaction and tuple
    locks carry no database id in pg_locks, so they are joined to the backend)."""
    return dbraw.read("SELECT count(*) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid"
                      " WHERE NOT l.granted AND l.locktype IN ('advisory', 'transactionid', 'tuple')"
                      " AND a.datname = current_database()")[0][0]


@pytest.mark.postgresql_only
@pytest.mark.serial
@pytest.mark.parametrize("path, body", [
    ("/api/v1/coffees", {"name": "Queued Ghost"}),                         # library write: row-lock guard only
    ("/api/v1/coffees/1/bags", {"purchased_weight_mg": 250_000}),          # ledger write: workspace advisory lock
])
def test_write_queued_behind_a_running_purge_fails(stale, path, body):
    """The purge holds its locks inside an uncommitted transaction; the write queues on them."""
    import time
    from concurrent.futures import ThreadPoolExecutor

    from tests.test_pg_concurrency import DEADLINE_S

    a, ws, principal, mp = stale
    user = dbraw.read("SELECT m.user_id FROM workspace_membership m WHERE m.workspace_id = ?", (ws,))[0][0]
    _replay(mp, principal)

    def late_write():
        with TestClient(app, headers=CSRF, raise_server_exceptions=False) as late:
            late.cookies.set(COOKIE, "blat_" + "a" * 43)
            return post(late, path, body)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with dbraw.connect(None) as con:                       # the purge, not yet committed
            con.execute("SELECT beanlog_purge_account(?, ?)", (user, ws))
            fut = pool.submit(late_write)
            deadline = time.monotonic() + DEADLINE_S
            while _blocked_backends() < 1:                     # observed in pg_locks, not assumed
                assert time.monotonic() < deadline, "the write never queued behind the purge"
                time.sleep(0.005)
            assert not fut.done()
        r = fut.result(timeout=DEADLINE_S * 2)                 # the purge committed: the write wakes up and fails
    assert r.status_code == 401 and r.json()["code"] == "session_invalid", r.text
    assert _rows(ws) == 0


def test_the_purge_function_uses_the_application_lock_namespace():
    from pathlib import Path

    text = next((Path(__file__).resolve().parents[1] / "alembic_postgresql" / "versions").glob("c9f4a7d2e6b1_*.py")).read_text()
    assert f"pg_advisory_xact_lock({WORKSPACE_LOCK_NS}," in text
