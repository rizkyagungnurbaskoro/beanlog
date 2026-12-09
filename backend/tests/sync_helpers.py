"""Synthetic sync client helpers (Phase 7C). No real device data, ever."""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

S = "/api/v1/sync"
DEVICE = "6f1c0a52-0d4e-4b6b-9a51-1b2c3d4e5f60"


def uid() -> str:
    return str(uuid.uuid4())


def ago(**kw) -> str:
    return (datetime.now(timezone.utc) - timedelta(**kw)).isoformat()


def op(op_type: str, payload: dict, op_id: Optional[str] = None) -> dict:
    return {"op_id": op_id or uid(), "type": op_type, "payload": payload}


def submit(api, *ops: dict, device: str = DEVICE, expect: int = 200) -> dict:
    r = api.post(f"{S}/operations", json={"device_id": device, "operations": list(ops)})
    assert r.status_code == expect, r.text
    return r.json()


def one(api, op_type: str, payload: dict, op_id: Optional[str] = None) -> dict:
    return submit(api, op(op_type, payload, op_id))["results"][0]


def drain(api, cursor: Optional[str] = None, limit: int = 200) -> tuple[list[dict], str, int]:
    """All changes after ``cursor`` (or the full bootstrap); returns (changes, cursor, pages)."""
    out, pages = [], 0
    while True:
        params: dict[str, Any] = {"limit": limit}
        if cursor:
            params["cursor"] = cursor
        r = api.get(f"{S}/changes", params=params)
        assert r.status_code == 200, r.text
        page = r.json()
        pages += 1
        out.extend(page["changes"])
        cursor = page["next_cursor"]
        if not page["has_more"]:
            return out, cursor, pages


def latest(changes: list[dict]) -> dict[tuple[str, str], dict]:
    state: dict[tuple[str, str], dict] = {}
    for c in changes:
        state[(c["type"], c["id"])] = c
    return state


def find(changes: list[dict], etype: str, **match: Any) -> dict:
    hits = [c["data"] for c in latest(changes).values()
            if c["type"] == etype and c["data"] and all(c["data"].get(k) == v for k, v in match.items())]
    assert len(hits) == 1, (etype, match, hits)
    return hits[0]


def register_coffee(api, name: str = "Synthetic Gesha", weight: int = 250_000, **extra) -> tuple[str, str]:
    coffee, bag = uid(), uid()
    r = one(api, "register_coffee", {"coffee_id": coffee, "name": name,
                                     "bag": {"id": bag, "purchased_weight_mg": weight}, **extra})
    assert r["outcome"] == "applied", r
    return coffee, bag


def brew_payload(coffee: str, bag: Optional[str], dose: int = 18_000, **extra) -> dict:
    return {"brew_id": uid(), "coffee_id": coffee, "bag_id": bag, "brewed_at": ago(minutes=5), "dose_mg": dose,
            **extra}
