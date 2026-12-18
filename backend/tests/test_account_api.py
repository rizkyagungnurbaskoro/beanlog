"""Self-service account deletion and data export (Phase 8A, S-2; App Store 5.1.1(v)).

Runs on SQLite and on PostgreSQL (the purge goes through ``beanlog_purge_account`` there).
Synthetic data only; every name carries a marker so a leak is searchable in raw JSON.
"""

import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.ops import account_portability as portability
from tests import dbraw
from tests.account_helpers import populate
from tests.auth_helpers import CSRF, PASSWORD, authed_client, login
from tests.test_photos import photo_files

A = "/api/v1/account"
FORBIDDEN_KEYS = ("password_hash", "token_hash", "access_token", "refresh_token", "code_hash", "email_normalized")


def _workspace_of(email: str) -> int:
    return dbraw.read(
        "SELECT m.workspace_id FROM workspace_membership m JOIN user_account u ON u.id = m.user_id"
        " WHERE u.email_normalized = ?", (email.lower(),))[0][0]


def _counts(workspace_id: int) -> dict[str, int]:
    out = {}
    for table in portability._owned_tables():
        n = dbraw.read(f"SELECT count(*) FROM {table.name} WHERE workspace_id = ?", (workspace_id,))[0][0]
        if n:
            out[table.name] = n
    return out


def _delete(client, password: str = PASSWORD):
    return client.request("DELETE", A, json={"password": password})


def test_delete_needs_authentication_and_the_csrf_header(migrated_db):
    with TestClient(app) as c:
        response = c.request("DELETE", A, json={"password": PASSWORD}, headers=CSRF)
        assert response.status_code == 401 and response.json()["code"] == "not_authenticated"
        assert c.request("DELETE", A, json={"password": PASSWORD}).status_code in (401, 403)


def test_wrong_password_deletes_nothing_and_is_throttled(migrated_db):
    with authed_client() as a:
        populate(a, "a1")
        email = a.account_email
        ws = _workspace_of(email)
        before = _counts(ws)
        r = _delete(a, "not the password at all")
        assert r.status_code == 422 and r.json()["code"] == "validation_error"
        err = r.json()["errors"][0]
        assert err["field"] == "password" and err["code"] == "password_incorrect"
        assert _counts(ws) == before and a.get("/api/v1/auth/session").status_code == 200
        attempts = [_delete(a, "still wrong password!") for _ in range(5)]
        assert [r.status_code for r in attempts] == [422, 422, 422, 422, 429]
        assert attempts[-1].json()["code"] == "too_many_attempts"
        assert _counts(ws) == before


def test_delete_purges_everything_of_the_account_and_nothing_of_another(migrated_db):
    with authed_client() as a, authed_client() as b:
        pa, pb = populate(a, "aaa", seed=1), populate(b, "bbb", seed=2)
        ws_a, ws_b = _workspace_of(a.account_email), _workspace_of(b.account_email)
        before_b = _counts(ws_b)
        assert {"coffee", "coffee_bag", "inventory_event", "brew_session", "brew_review", "coffee_photo",
                "equipment", "recipe", "tasting", "sync_change", "sync_operation"} <= set(_counts(ws_a))
        files_before = {p.name for p in photo_files()}
        assert len(files_before) == 2
        a_key = pa.photo["file_url"]

        r = _delete(a)
        assert r.status_code == 204 and r.content == b""
        cookies = r.headers.get_list("set-cookie")
        for name in ("beanlog_at", "beanlog_rt"):
            assert any(c.startswith(name + "=") and "Max-Age=0" in c for c in cookies)

        assert _counts(ws_a) == {}                       # every owned row, sync cursors and operation ids included
        assert _counts(ws_b) == before_b                 # the other account is untouched
        assert len(photo_files()) == 1                   # only the other account's photo file is left
        assert dbraw.read("SELECT count(*) FROM user_account WHERE email_normalized = ?", (a.account_email,))[0][0] == 0
        assert dbraw.read("SELECT count(*) FROM auth_session WHERE workspace_id = ?", (ws_a,))[0][0] == 0
        assert dbraw.read("SELECT count(*) FROM workspace_membership WHERE workspace_id = ?", (ws_a,))[0][0] == 0
        assert dbraw.read("SELECT name FROM workspace WHERE id = ?", (ws_a,))[0][0] == "deleted"   # anonymous tombstone
        assert dbraw.read("SELECT count(*) FROM auth_event WHERE event_type = 'account_deleted'")[0][0] == 1

        assert a.get("/api/v1/auth/session").status_code == 401 and a.get(a_key).status_code == 401
        with TestClient(app, headers=CSRF) as fresh:
            assert fresh.post("/api/v1/auth/login", json={"email": a.account_email, "password": PASSWORD}).status_code == 401
        assert b.get("/api/v1/coffees").json()["total"] == 2       # B keeps working
        assert b.get(pb.photo["file_url"]).status_code == 200
        assert b.get(f"/api/v1/bags/{pb.bag['id']}").json()["remaining_weight_mg"] == 230_000


def test_the_same_email_can_register_again_with_an_empty_workspace(migrated_db, monkeypatch):
    from app.core.config import get_settings
    from app.db.session import get_admin_session_factory
    from app.identity import service

    with authed_client() as a:
        email = a.account_email
        populate(a, "ccc")
        assert _delete(a).status_code == 204
    monkeypatch.setenv("BEANLOG_REGISTRATION", "invite")
    get_settings.cache_clear()
    db = get_admin_session_factory()()
    try:
        code = service.create_invite(db, email=email)
    finally:
        db.close()
    with TestClient(app, headers=CSRF) as c:
        assert c.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD, "invite_code": code}).status_code == 201
        login(c, email)
        assert c.get("/api/v1/coffees").json()["total"] == 0


def test_delete_of_an_account_without_data_works(migrated_db):
    with authed_client() as a:
        assert _delete(a).status_code == 204


# --- export -----------------------------------------------------------------------------


def test_export_json_is_the_callers_data_only(migrated_db):
    with authed_client() as a, authed_client() as b:
        pa, pb = populate(a, "aaa", seed=1), populate(b, "bbb", seed=2)
        r = a.get(f"{A}/export")
        assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
        assert "attachment" in r.headers["content-disposition"] and r.headers["cache-control"] == "no-store"
        doc = r.json()
        text = r.text
        assert doc["format"] == "beanlog-export-v1" and doc["account"]["email"] == a.account_email
        assert "Marker-aaa Coffee" in text and "Marker-aaa Brewer" in text and "Marker-aaa Recipe" in text
        assert "Marker-bbb" not in text and b.account_email not in text          # nothing of the other account
        assert pb.sync_op_id not in text and pb.sync_coffee not in text
        for key in FORBIDDEN_KEYS:
            assert key not in text
        tables = doc["tables"]
        assert {"roaster", "coffee", "coffee_bag", "inventory_event", "brew_session", "brew_review", "equipment",
                "recipe", "tasting", "coffee_photo"} <= set(tables)
        assert [bag["id"] for bag in tables["coffee_bag"]][0] == pa.bag["id"]
        assert doc["photos"][0]["file_url"] == pa.photo["file_url"] and len(doc["photos"]) == 1
        assert a.get(doc["photos"][0]["file_url"]).status_code == 200
        # the other account's export is likewise only its own
        other = b.get(f"{A}/export").text
        assert "Marker-bbb Coffee" in other and "Marker-aaa" not in other and a.account_email not in other


def test_export_zip_holds_json_and_photo_files(migrated_db):
    with authed_client() as a, authed_client() as b:
        pa = populate(a, "aaa", seed=1)
        populate(b, "bbb", seed=2)
        r = a.get(f"{A}/export", params={"format": "zip"})
        assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
        archive = zipfile.ZipFile(io.BytesIO(r.content))
        names = archive.namelist()
        assert "export.json" in names and len([n for n in names if n.startswith("photos/")]) == 1
        doc = json.loads(archive.read("export.json"))
        assert f"photos/{doc['photos'][0]['storage_key']}" in names
        assert archive.read(f"photos/{doc['photos'][0]['storage_key']}") == a.get(pa.photo["file_url"]).content
        assert "Marker-bbb" not in archive.read("export.json").decode()


def test_export_format_is_validated_and_authentication_required(migrated_db):
    with authed_client() as a:
        assert a.get(f"{A}/export", params={"format": "xml"}).status_code == 422
    with TestClient(app) as anon:
        assert anon.get(f"{A}/export").status_code == 401


def test_export_is_rate_limited_per_account(migrated_db):
    with authed_client() as a, authed_client() as b:
        assert [a.get(f"{A}/export").status_code for _ in range(4)] == [200, 200, 200, 429]
        limited = a.get(f"{A}/export")
        assert limited.json()["code"] == "too_many_attempts" and "retry-after" in limited.headers
        assert b.get(f"{A}/export").status_code == 200       # the budget is per account


def test_export_after_deleting_records_omits_them(migrated_db):
    with authed_client() as a:
        keep = populate(a, "kkk")
        gone = a.post("/api/v1/coffees", json={"name": "Marker-kkk Gone"}).json()
        assert a.delete(f"/api/v1/coffees/{gone['id']}").status_code == 204
        text = a.get(f"{A}/export").text
        assert "Marker-kkk Gone" not in text and "Marker-kkk Coffee" in text
        _ = keep


# --- export hardening (review P2-8) ---------------------------------------------------------------------


def test_export_refuses_cross_site_requests_but_accepts_same_origin_and_native(migrated_db):
    with authed_client() as a:
        for site in ("cross-site", "same-site"):
            r = a.get(f"{A}/export", headers={"Sec-Fetch-Site": site})
            assert r.status_code == 403 and r.json()["code"] == "cross_site_request"
        assert a.get(f"{A}/export", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200
        assert a.get(f"{A}/export", headers={"Sec-Fetch-Site": "none"}).status_code == 200


def test_zip_over_the_size_cap_is_refused_clearly(migrated_db, monkeypatch):
    monkeypatch.setattr("app.account.router.MAX_ZIP_BYTES", 100)
    with authed_client() as a:
        populate(a, "big")
        r = a.get(f"{A}/export", params={"format": "zip"})
        assert r.status_code == 413 and r.json()["code"] == "export_too_large"
        assert a.get(f"{A}/export").status_code == 200   # the JSON form has no size cap


def test_exports_are_limited_globally_and_the_slot_is_always_returned(migrated_db, monkeypatch):
    import threading

    from app.account import router as account_router

    monkeypatch.setattr(account_router, "_slots", threading.BoundedSemaphore(2))
    # Exercise the global slots across accounts within the three-export SQL budget.
    with authed_client() as a, authed_client() as b:
        assert account_router._slots.acquire(blocking=False) and account_router._slots.acquire(blocking=False)
        r = a.get(f"{A}/export")
        assert r.status_code == 503 and r.json()["code"] == "export_busy" and "retry-after" in r.headers
        account_router._slots.release()
        account_router._slots.release()
        for client, fmt in ((a, "json"), (a, "zip"), (b, "json")):
            assert client.get(f"{A}/export", params={"format": fmt}).status_code == 200
        monkeypatch.setattr(account_router, "MAX_ZIP_BYTES", 1)
        assert b.get(f"{A}/export", params={"format": "zip"}).status_code == 413
        assert account_router._slots.acquire(blocking=False) and account_router._slots.acquire(blocking=False)   # both free again


def test_an_abandoned_zip_stream_closes_its_spool_and_frees_the_slot():
    import tempfile

    from app.account.router import _chunks

    freed = []
    spool = tempfile.TemporaryFile()
    spool.write(b"x" * 200_000)
    spool.seek(0)
    stream = _chunks(spool, release=lambda: freed.append(1), size=1000)
    next(stream)
    stream.close()   # the client went away mid-download
    assert spool.closed and freed == [1]


@pytest.mark.postgresql_only
@pytest.mark.serial
def test_two_reauthenticated_deletions_commit_exactly_once(api, monkeypatch):
    """Both requests verify first, then queue on the workspace and identity locks."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from app.db.session import IDENTITY_LOCK_NS, WORKSPACE_LOCK_NS
    from tests.auth_helpers import same_session_client
    from tests.test_pg_concurrency import DEADLINE_S, wait_for_waiters

    populate(api, "concurrent")
    ws = _workspace_of(api.account_email)
    before = _counts(ws)
    both_verified = threading.Barrier(2, timeout=DEADLINE_S)
    purge = portability.purge_account

    def synchronized_purge(*args, **kwargs):
        both_verified.wait()
        return purge(*args, **kwargs)

    def delete():
        with same_session_client() as client:
            return _delete(client)

    monkeypatch.setattr(portability, "purge_account", synchronized_purge)
    with ThreadPoolExecutor(max_workers=2) as pool:
        with dbraw.connect(ws) as writer:
            writer.execute("SELECT pg_advisory_xact_lock(?, ?)", (WORKSPACE_LOCK_NS, ws))
            futures = [pool.submit(delete) for _ in range(2)]
            wait_for_waiters(1)
            wait_for_waiters(1, IDENTITY_LOCK_NS)
            assert _counts(ws) == before
        responses = [f.result(timeout=DEADLINE_S) for f in futures]
    success, rejected = sorted(responses, key=lambda r: r.status_code)
    assert success.status_code == 204 and success.content == b""
    assert rejected.status_code == 401 and rejected.json()["code"] == "session_invalid"
    assert _counts(ws) == {}
    assert dbraw.read("SELECT count(*) FROM auth_event WHERE event_type='account_deleted'") == [(1,)]
    assert dbraw.read("SELECT count(*) FROM auth_session WHERE workspace_id=?", (ws,)) == [(0,)]
    assert dbraw.read("SELECT count(*) FROM user_account WHERE email_normalized=?", (api.account_email,)) == [(0,)]
    assert not photo_files()
