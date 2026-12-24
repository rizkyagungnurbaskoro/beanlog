"""Account export: an account deleted after the snapshot began gets 401, never an export or its size."""

import pytest

from app.account import export as export_module
from app.account import router as account_router
from tests import dbraw
from tests.account_helpers import populate
from tests.auth_helpers import PASSWORD, same_session_client

URL = "/api/v1/account/export"
FORMATS = ["json", "zip"]


def _delete() -> int:
    with same_session_client() as other:
        return other.request("DELETE", "/api/v1/account", json={"password": PASSWORD}).status_code


def _gone(response, api, deleted: list[int]) -> None:
    assert deleted == [204]
    assert response.status_code == 401, (response.status_code, response.text[:200])
    assert set(response.json()) == {"detail", "code"} and response.json()["code"] == "session_invalid"
    assert api.account_email not in response.text
    assert account_router._slots._value == account_router.MAX_CONCURRENT_EXPORTS


def _delete_before_the_final_check(monkeypatch) -> list[int]:
    """Delete on the way into the second authentication, the one after the snapshot. Nothing is released
    here: on SQLite the deletion only commits (204) if production has closed the snapshot by then."""
    authenticate = export_module._authenticate
    calls: list[None] = []
    deleted: list[int] = []

    def delete_then_authenticate(*args):
        calls.append(None)
        if len(calls) == 2:
            deleted.append(_delete())
        return authenticate(*args)

    monkeypatch.setattr(export_module, "_authenticate", delete_then_authenticate)
    return deleted


@pytest.mark.parametrize("fmt", FORMATS)
def test_deleted_after_the_snapshot_closed(api, monkeypatch, fmt):
    populate(api, "after")
    deleted = _delete_before_the_final_check(monkeypatch)
    _gone(api.get(URL, params={"format": fmt}), api, deleted)


@pytest.mark.parametrize("cap", [None, 1500], ids=["under the zip cap", "over the zip cap"])
def test_deleted_while_the_zip_copies_files(api, monkeypatch, cap):
    populate(api, "copy")
    body = {"kind": "bug", "message": "mine", "app": "web", "app_version": "1.0", "platform": "test"}
    assert api.post("/api/v1/feedback", json=body).status_code == 201
    copy = export_module._copy_into
    deleted: list[int] = []

    def delete_then_copy(*args, **kwargs):
        if not deleted:
            if cap is not None:   # the archive so far fits; this file's member passes the cap
                args[0].fp.limit = args[0].fp.file.tell() + 1
            deleted.append(_delete())
            if cap is not None:
                with args[0].open("x", "w") as entry:
                    entry.write(b"x" * cap)
        return copy(*args, **kwargs)

    monkeypatch.setattr(export_module, "_copy_into", delete_then_copy)
    _gone(api.get(URL, params={"format": "zip"}), api, deleted)


@pytest.mark.parametrize("fmt", FORMATS)
def test_deleted_as_the_byte_cap_is_passed(api, monkeypatch, fmt):
    populate(api, "cap")
    deleted = _delete_before_the_final_check(monkeypatch)
    monkeypatch.setattr(account_router, "MAX_EXPORT_JSON_BYTES", 1000)
    _gone(api.get(URL, params={"format": fmt}), api, deleted)


@pytest.mark.postgresql_only
@pytest.mark.parametrize("cap", [None, 1000], ids=["under the cap", "over the cap"])
@pytest.mark.parametrize("fmt", FORMATS)
def test_deleted_during_the_row_scan(api, monkeypatch, fmt, cap):
    from app.ops import account_portability as portability

    populate(api, "scan")
    iter_rows = portability.iter_rows
    deleted: list[int] = []

    def delete_midway(db, table, workspace_id):
        if not deleted:
            deleted.append(_delete())
        yield from iter_rows(db, table, workspace_id)

    monkeypatch.setattr(portability, "iter_rows", delete_midway)
    if cap is not None:
        monkeypatch.setattr(account_router, "MAX_EXPORT_JSON_BYTES", cap)
    _gone(api.get(URL, params={"format": fmt}), api, deleted)


@pytest.mark.parametrize("fmt", FORMATS)
def test_an_account_that_stays_still_gets_its_413(api, monkeypatch, fmt):
    populate(api, "stays")
    monkeypatch.setattr(account_router, "MAX_EXPORT_JSON_BYTES", 1000)
    response = api.get(URL, params={"format": fmt})
    assert response.status_code == 413 and response.json()["code"] == "export_too_large"
    if not dbraw.is_pg():
        assert api.get("/api/v1/auth/session").status_code == 200
