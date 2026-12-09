"""HTTP idempotency for ledger writes (``Idempotency-Key`` header).

Semantics
- The key is required on stock-changing operations; format ``[A-Za-z0-9_-]{8,64}``.
- The whole use case runs in one write transaction (BEGIN IMMEDIATE), so concurrent
  duplicates serialize and the mutation runs exactly once.
- Same key + same operation + same request hash replays the stored status and body
  with ``Idempotency-Replayed: true``. The replayed body is the ORIGINAL response and
  may be stale (the bag may have changed since).
- A key reused with another operation, target or payload is a 422
  ``idempotency_key_mismatch``.
- Only successful (2xx) results are stored, in the same transaction as the mutation;
  the response is JSON-serialized before commit so a serialization failure rolls
  everything back. Failed operations leave no row and may be retried with the key.
- Records are never pruned: they are retained indefinitely (a deliberate, documented
  choice; the table is tiny for a personal app).

This does NOT replace business-level uniqueness. Phase 4 brew deductions need a
permanent UNIQUE link between a brew session and its inventory event, which outlives
any HTTP key.
"""

import hashlib
import json
import re
from collections.abc import Callable
from typing import Annotated, Any, Optional

from fastapi import Header
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import AppError, guarded
from app.db.ownership import WorkspaceContextError, bound_workspace
from app.db.session import write_transaction
from app.inventory.models import IdempotencyKey

KEY_PATTERN = re.compile(r"[A-Za-z0-9_-]{8,64}")
REPLAY_HEADER = "Idempotency-Replayed"


class IdempotencyError(AppError):
    status_code = 422

    def __init__(self, code: str, message: str) -> None:
        super().__init__(
            "Validation failed",
            code=code,
            errors=[{"in": "header", "field": "Idempotency-Key", "code": code, "message": message}],
        )


def idempotency_key(
    value: Annotated[Optional[str], Header(alias="Idempotency-Key", max_length=200)] = None,
) -> str:
    """FastAPI dependency: the validated key. The value is never echoed."""
    if value is None:
        raise IdempotencyError("idempotency_key_required", "The Idempotency-Key header is required.")
    if KEY_PATTERN.fullmatch(value) is None:
        raise IdempotencyError(
            "idempotency_key_invalid",
            "Idempotency-Key must be 8-64 characters: letters, digits, '_' or '-'.",
        )
    return value


def request_hash(operation: str, path: dict[str, int], body: Optional[BaseModel]) -> str:
    canonical = json.dumps(
        {
            "op": operation,
            "path": path,
            "body": body.model_dump(mode="json") if body is not None else None,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _json_response(status_code: int, text: str, replayed: bool) -> Response:
    headers = {REPLAY_HEADER: "true"} if replayed else None
    return Response(
        content=text, status_code=status_code, media_type="application/json", headers=headers
    )


def run_idempotent(
    db: Session,
    *,
    key: str,
    operation: str,
    path: dict[str, int],
    body: Optional[BaseModel],
    status_code: int,
    handler: Callable[[], Any],
) -> Response:
    """Run ``handler`` (returns a response model) once per key; replay afterwards.

    ``handler`` runs inside the open write transaction and must not commit.
    """
    digest = request_hash(operation, path, body)
    with write_transaction(db):
        workspace_id = bound_workspace(db)
        if workspace_id is None:
            raise WorkspaceContextError("Idempotent writes need a workspace context.")
        stored = db.get(IdempotencyKey, (workspace_id, key))
        if stored is not None:
            if stored.operation != operation or stored.request_hash != digest:
                raise IdempotencyError(
                    "idempotency_key_mismatch",
                    "This Idempotency-Key was already used for a different request.",
                )
            return _json_response(stored.status_code, stored.response_json, replayed=True)
        with guarded(db):
            result = handler()
            text = json.dumps(jsonable_encoder(result), separators=(",", ":"))
            db.add(
                IdempotencyKey(
                    workspace_id=workspace_id,
                    key=key,
                    operation=operation,
                    request_hash=digest,
                    status_code=status_code,
                    response_json=text,
                    created_at=clock.utcnow(),
                )
            )
            db.flush()
    return _json_response(status_code, text, replayed=False)
