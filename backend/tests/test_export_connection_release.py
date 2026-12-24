"""Account export: no database connection is held while the finished file is delivered; the slot is."""

import pytest

from app.account import router as account_router
from app.db.session import get_engine
from tests.account_helpers import populate

URL = "/api/v1/account/export"


@pytest.mark.parametrize("fmt", ["json", "zip"])
def test_delivery_holds_the_slot_and_no_database_connection(api, monkeypatch, fmt):
    populate(api, "release")
    deliver = account_router._ExportResponse.__call__
    at_start: list[tuple[int, int]] = []

    async def observed(response, scope, receive, send):
        async def watching(message):
            if message["type"] == "http.response.start":   # the response has the file; no byte of it is read
                at_start.append((get_engine().pool.checkedout(), account_router._slots._value))
            await send(message)

        await deliver(response, scope, receive, watching)

    monkeypatch.setattr(account_router._ExportResponse, "__call__", observed)
    response = api.get(URL, params={"format": fmt})
    assert response.status_code == 200 and response.content
    assert at_start == [(0, account_router.MAX_CONCURRENT_EXPORTS - 1)]
    assert account_router._slots._value == account_router.MAX_CONCURRENT_EXPORTS
