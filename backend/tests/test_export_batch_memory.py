"""Account export: the driver never holds more than a few rows, however many large ones there are."""

import gc
import tracemalloc

import pytest

from app.account import router as account_router
from app.db.ownership import mark_system
from app.db.session import get_admin_session_factory, read_snapshot
from app.ops import account_portability as portability
from tests import dbraw
from tests.helpers import make_coffee

URL = "/api/v1/account/export"
MIB = 1 << 20
ROWS, TEXT = 12, 2 * MIB
BOUND = 10 * MIB   # a row, the copy being encoded and overhead; all twelve rows are 24 MiB


@pytest.fixture
def large_rows(api) -> int:
    """``ROWS`` tastings with far longer notes than the API accepts; returns the workspace id."""
    coffee = make_coffee(api, "Large")
    for _ in range(ROWS):
        body = {"context": "home", "coffee_id": coffee["id"], "enjoyment": 7, "notes": "x"}
        assert api.post("/api/v1/tastings", json=body).status_code == 201
    ws = dbraw.read(
        "SELECT m.workspace_id FROM workspace_membership m JOIN user_account u ON u.id = m.user_id"
        " WHERE u.email_normalized = ?", (api.account_email.lower(),))[0][0]
    dbraw.write("UPDATE tasting SET notes = ? WHERE workspace_id = ?", ("n" * TEXT, ws), workspace_id=ws)
    return ws


def test_streaming_a_table_of_large_rows_holds_only_a_few(large_rows):
    with get_admin_session_factory()() as db:
        mark_system(db)
        read_snapshot(db)
        gc.collect()
        tracemalloc.start()
        try:
            seen = held = 0
            for name, rows in portability.iter_tables(db, large_rows):
                for row in rows:
                    if name == "tasting":
                        assert len(row["notes"]) == TEXT
                        seen += 1
                        held = max(held, tracemalloc.get_traced_memory()[0])
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    assert seen == ROWS
    assert held < BOUND and peak < BOUND, (held, peak)


@pytest.mark.parametrize("fmt", ["json", "zip"])
def test_an_over_cap_export_is_refused_without_loading_the_large_rows_together(api, large_rows, monkeypatch, fmt):
    # past the second row: the driver's first fetch is a single row, whatever the batch size
    monkeypatch.setattr(account_router, "MAX_EXPORT_JSON_BYTES", 5 * MIB)
    gc.collect()
    tracemalloc.start()
    try:
        response = api.get(URL, params={"format": fmt})
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert response.status_code == 413 and response.json()["code"] == "export_too_large"
    assert peak < BOUND, peak
