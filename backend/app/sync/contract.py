"""The published sync/import contract: the OpenAPI subset a mobile client depends on.

``docs/contracts/sync-v1/openapi.json`` is generated from the running application by
``python -m app.sync.contract``; tests/test_sync_contract.py fails when the two drift, so a
contract change is always a visible, reviewed diff.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

PREFIXES = ("/api/v1/sync/", "/api/v1/imports", "/api/v1/brew-observations", "/api/v1/auth/login",
            "/api/v1/auth/refresh", "/api/v1/auth/logout")
OUT = Path(__file__).resolve().parents[3] / "docs" / "contracts" / "sync-v1" / "openapi.json"


def _refs(node: Any, found: set[str]) -> None:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
            found.add(ref.rsplit("/", 1)[1])
        for v in node.values():
            _refs(v, found)
    elif isinstance(node, list):
        for v in node:
            _refs(v, found)


def subset() -> dict:
    from app.main import app

    full = app.openapi()
    paths = {p: ops for p, ops in sorted(full["paths"].items()) if p.startswith(PREFIXES)}
    schemas = full.get("components", {}).get("schemas", {})
    wanted: set[str] = set()
    _refs(paths, wanted)
    while True:  # close over nested references
        before = len(wanted)
        for name in list(wanted):
            _refs(schemas.get(name, {}), wanted)
        if len(wanted) == before:
            break
    components = {k: schemas[k] for k in sorted(wanted)}
    # Operation payloads travel as an untyped object in OperationIn.payload; publish each
    # type's schema so a client can generate and validate them.
    from pydantic.json_schema import models_json_schema

    from app.sync.operations import HANDLERS

    models = [(model, "validation") for model, _ in HANDLERS.values()]
    _, defs = models_json_schema(models, ref_template="#/components/schemas/{model}")
    for name, schema in defs.get("$defs", {}).items():
        components.setdefault(name, schema)
    payloads = {op_type: {"$ref": f"#/components/schemas/{model.__name__}"} for op_type, (model, _) in sorted(HANDLERS.items())}
    return {
        "openapi": full["openapi"],
        "info": {"title": "BeanLog sync contract", "version": "1"},
        "paths": paths,
        "components": {"schemas": dict(sorted(components.items()))},
        "x-operation-payloads": payloads,
    }


def render() -> str:
    return json.dumps(subset(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    OUT.write_text(render())
    sys.stdout.write(f"wrote {OUT}\n")
