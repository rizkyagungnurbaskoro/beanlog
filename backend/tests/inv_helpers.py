"""Helpers for bag/inventory API tests (batch 2). No fixtures with side effects."""

import itertools
import json
import sqlite3
from typing import Any, Optional

from tests.helpers import make_coffee

B = "/api/v1/bags"
C = "/api/v1/coffees"
G250 = 250_000  # 250 g in mg
KG50 = 50_000_000

_keys = itertools.count(1)


def new_key(prefix: str = "key") -> str:
    return f"{prefix}-{next(_keys):08d}"


def post(api, path: str, body: Optional[dict] = None, key: Optional[str] = None, **kw):
    headers = {"Idempotency-Key": key or new_key()}
    if body is None:
        return api.post(path, headers=headers, **kw)
    return api.post(path, json=body, headers=headers, **kw)


def mk_bag(api, coffee_id: Optional[int] = None, weight: int = G250, **fields: Any) -> dict:
    """Create a bag and return the full result body (bag, events, warnings...)."""
    if coffee_id is None:
        coffee_id = make_coffee(api)["id"]
    r = post(api, f"{C}/{coffee_id}/bags", {"purchased_weight_mg": weight, **fields})
    assert r.status_code == 201, r.text
    return r.json()


def bag_id_of(result: dict) -> int:
    return result["bag"]["id"]


def consume(api, bag_id: int, mg: int, **fields):
    return post(api, f"{B}/{bag_id}/consumption", {"weight_mg": mg, **fields})


def discard(api, bag_id: int, mg: int, **fields):
    return post(api, f"{B}/{bag_id}/discard", {"weight_mg": mg, **fields})


def adjust(api, bag_id: int, delta: int, reason: Optional[str] = "recount", **fields):
    body = {"delta_mg": delta, **fields}
    if reason is not None:
        body["reason"] = reason
    return post(api, f"{B}/{bag_id}/adjustment", body)


def correct(api, bag_id: int, event_id: int, delta: int, reason: Optional[str] = "fix", **fields):
    body = {"delta_mg": delta, **fields}
    if reason is not None:
        body["reason"] = reason
    return post(api, f"{B}/{bag_id}/events/{event_id}/correction", body)


def finish(api, bag_id: int, **body):
    return post(api, f"{B}/{bag_id}/finish", body or None)


def reopen(api, bag_id: int, **body):
    return post(api, f"{B}/{bag_id}/reopen", body or None)


def cancel(api, bag_id: int, **body):
    return post(api, f"{B}/{bag_id}/cancel", body or None)


def get_bag(api, bag_id: int) -> dict:
    r = api.get(f"{B}/{bag_id}")
    assert r.status_code == 200, r.text
    return r.json()


def events(api, bag_id: int, **params) -> list[dict]:
    params.setdefault("limit", 200)
    params.setdefault("sort", "id")
    r = api.get(f"{B}/{bag_id}/events", params=params)
    assert r.status_code == 200, r.text
    return r.json()["items"]


def remaining(api, bag_id: int) -> int:
    return get_bag(api, bag_id)["remaining_weight_mg"]


def db_path(engine) -> str:
    return engine.url.database


def db_rows(engine, sql: str, params: tuple = ()) -> list[tuple]:
    """Raw read on either backend (tests/dbraw.py); ``engine`` is kept for callers."""
    from tests import dbraw

    return dbraw.read(sql, params)


def db_sum(engine, bag_id: int) -> int:
    return db_rows(engine, "SELECT COALESCE(SUM(delta_mg),0) FROM inventory_event WHERE bag_id=?", (bag_id,))[0][0]


def counts(engine) -> dict[str, int]:
    return {
        t: db_rows(engine, f"SELECT count(*) FROM {t}")[0][0]
        for t in ("coffee_bag", "inventory_event", "idempotency_key")
    }


def field_codes(resp) -> list[tuple[str, str]]:
    return [(e["field"], e["code"]) for e in resp.json().get("errors", [])]


FORBIDDEN_FRAGMENTS = (
    "sqlite", "select ", "insert ", "update ", "traceback", "inventory_", "coffee_bag_",
    "unique constraint", ".py", "/tmp", "/private", "/users", "sqlalchemy", "constraint",
)


def assert_clean(resp, *sentinels: str) -> None:
    text = resp.text.lower()
    for frag in FORBIDDEN_FRAGMENTS:
        assert frag not in text, f"{frag!r} leaked in {resp.text}"
    for s in sentinels:
        assert s.lower() not in text, f"{s!r} echoed in {resp.text}"


def body_bytes(resp) -> bytes:
    return resp.content
