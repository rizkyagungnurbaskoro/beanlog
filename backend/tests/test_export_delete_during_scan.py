"""Account export: the identity comes from the same snapshot as the rows, so an account deleted while
the feedback log is scanned gets no export."""

import pytest

from app.account import export as export_module
from app.account import router as account_router
from app.feedback import service as feedback_service
from tests.account_helpers import populate
from tests.auth_helpers import PASSWORD, same_session_client

URL = "/api/v1/account/export"


def _send_feedback(api) -> None:
    body = {"kind": "bug", "message": "mine", "app": "web", "app_version": "1.0", "platform": "test"}
    assert api.post("/api/v1/feedback", json=body).status_code == 201


@pytest.mark.parametrize("cap", [None, 10], ids=["under the cap", "over the cap"])
@pytest.mark.parametrize("fmt", ["json", "zip"])
def test_an_account_deleted_during_the_feedback_scan_gets_no_export(api, monkeypatch, fmt, cap):
    populate(api, "gone")
    _send_feedback(api)
    if cap is not None:   # the caller's own feedback alone passes it
        monkeypatch.setattr(account_router, "MAX_EXPORT_JSON_BYTES", cap)
    entries = feedback_service.iter_entries
    deleted: list[int] = []

    def delete_midway():
        for entry in entries():
            if not deleted:
                deleted.append(0)
                with same_session_client() as other:
                    response = other.request("DELETE", "/api/v1/account", json={"password": PASSWORD})
                    deleted[0] = response.status_code
            yield entry

    monkeypatch.setattr(feedback_service, "iter_entries", delete_midway)
    response = api.get(URL, params={"format": fmt})
    assert deleted == [204]
    assert response.status_code == 401 and response.json()["code"] == "session_invalid"
    assert set(response.json()) == {"detail", "code"} and api.account_email not in response.text
    assert account_router._slots._value == account_router.MAX_CONCURRENT_EXPORTS


def test_the_identity_is_read_inside_the_snapshot(api, monkeypatch):
    _send_feedback(api)
    events: list[str] = []
    entries = feedback_service.iter_entries
    snapshot, account = export_module.read_snapshot, export_module._account

    def read_log():
        yield from entries()
        events.append("feedback scanned")

    def open_snapshot(db):
        events.append("snapshot")
        snapshot(db)

    def read_account(db, *args):
        assert db.in_transaction()
        events.append("identity")
        result = account(db, *args)
        assert db.in_transaction()   # authenticating did not end the snapshot
        return result

    monkeypatch.setattr(feedback_service, "iter_entries", read_log)
    monkeypatch.setattr(export_module, "read_snapshot", open_snapshot)
    monkeypatch.setattr(export_module, "_account", read_account)
    document = api.get(URL).json()
    assert events == ["feedback scanned", "snapshot", "identity"]
    assert document["account"]["email"] == api.account_email and document["account"]["created_at"]
    assert [e["message"] for e in document["feedback"]] == ["mine"]
