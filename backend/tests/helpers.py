"""Small API factories shared by library tests."""

import itertools
from typing import Any

_seq = itertools.count(1)

SENTINEL = "SENTINEL-SECRET-123"


def make_roaster(api, name: str = "Onyx", **fields: Any) -> dict:
    r = api.post("/api/v1/roasters", json={"name": name, **fields})
    assert r.status_code == 201, r.text
    return r.json()


def make_coffee(api, name: str | None = None, **fields: Any) -> dict:
    """Default name is unique per call so incidental duplicate warnings never appear."""
    name = name or f"Coffee {next(_seq)}"
    r = api.post("/api/v1/coffees", json={"name": name, **fields})
    assert r.status_code == 201, r.text
    return r.json()


def codes(response) -> list[str]:
    return [e["code"] for e in response.json().get("errors", [])]


def fields_of(response) -> list[str]:
    return [e["field"] for e in response.json().get("errors", [])]


def iso(dt) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S")
