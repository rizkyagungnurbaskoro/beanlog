"""The published sync contract (docs/contracts/sync-v1) matches the application (Phase 7C)."""

import json
from pathlib import Path

import pytest

from app.sync import contract
from app.sync.schemas import ChangePage, OperationBatch, OperationBatchResult, SyncMeta

DIR = Path(__file__).resolve().parents[2] / "docs" / "contracts" / "sync-v1"
FIXTURES = {
    "meta.response.json": SyncMeta,
    "changes.bootstrap-page.response.json": ChangePage,
    "changes.incremental.response.json": ChangePage,
    "operations.request.json": OperationBatch,
    "operations.rating-5.request.json": OperationBatch,
    "operations.response.json": OperationBatchResult,
    "operations.replay.response.json": OperationBatchResult,
}


def test_openapi_subset_is_current():
    assert (DIR / "openapi.json").read_text() == contract.render(), "run: python -m app.sync.contract"


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_fixtures_validate_against_the_contract(name):
    FIXTURES[name].model_validate(json.loads((DIR / name).read_text()))


def test_fixture_outcomes_cover_every_kind():
    outcomes = {r["outcome"] for r in json.loads((DIR / "operations.response.json").read_text())["results"]}
    assert outcomes == {"applied", "recorded_with_conflict", "conflict", "rejected", "retry"}
    assert all(r["replayed"] for r in json.loads((DIR / "operations.replay.response.json").read_text())["results"])
    assert json.loads((DIR / "error.cursor_invalid.response.json").read_text())["code"] == "cursor_invalid"


def test_contract_has_no_internal_integer_ids():
    text = (DIR / "openapi.json").read_text()
    spec = json.loads(text)
    for path in spec["paths"]:
        assert "{" not in path or path.endswith(("_id}", "_id}/file", "_id}/resolve", "_id}/bag-options")), path
    for name in ("BrewData", "CoffeeData", "BagData", "BrewObservationData"):
        props = spec["components"]["schemas"][name]["properties"]
        assert props["id"]["type"] == "string", name


def test_operation_payload_schemas_are_published():
    from app.sync.operations import HANDLERS

    spec = json.loads((DIR / "openapi.json").read_text())
    assert set(spec["x-operation-payloads"]) == set(HANDLERS)
    for ref in spec["x-operation-payloads"].values():
        assert ref["$ref"].rsplit("/", 1)[1] in spec["components"]["schemas"]
    request = json.loads((DIR / "operations.request.json").read_text())
    for o in request["operations"][:4]:  # the well-formed ones; the last two are deliberate failures
        HANDLERS[o["type"]][0].model_validate(o["payload"])


def test_rating_5_fixture_payloads_and_error_reasons():
    from app.sync.operations import HANDLERS

    request = json.loads((DIR / "operations.rating-5.request.json").read_text())
    for o in request["operations"]:
        HANDLERS[o["type"]][0].model_validate(o["payload"])
    assert json.loads((DIR / "meta.response.json").read_text())["features"] == ["review_rating_5"]
    expired = json.loads((DIR / "error.cursor_expired.response.json").read_text())
    assert expired["code"] == "cursor_expired" and expired["reason"] in {"epoch_changed", "below_floor", "ahead_of_server"}
