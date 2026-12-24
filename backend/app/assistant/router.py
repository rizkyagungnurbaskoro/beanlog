"""``GET /api/v1/coffees/{id}/taste-dna``: a read-only, authenticated explanation. No write path exists."""

import threading
from contextlib import contextmanager
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, Path, Request, Response
from pydantic import BaseModel

from app.assistant import service
from app.assistant.engine_client import EngineClient, HttpEngineClient
from app.core.config import get_settings
from app.core.http import refuse_cross_site
from app.identity import service as identity_service
from app.identity.deps import CurrentPrincipal, IdentityDB, WorkspaceDB
from app.intelligence.facts import load_facts
from app.library.schemas import MAX_ID

router = APIRouter(prefix="/api/v1", tags=["assistant"])


class Source(BaseModel):
    kind: str
    ref: str
    label: Optional[str] = None


class TasteDnaExplanation(BaseModel):
    coffee_id: int
    # "ok" is the only status that may be shown as a confident answer.
    status: Literal["ok", "uncertain", "insufficient_history"]
    uncertain: bool
    explanation: Optional[str]
    notice: Optional[str]
    sources: list[Source]
    evidence: dict[str, int]


_in_flight: set[int] = set()  # accounts with a turn running in this process
_in_flight_lock = threading.Lock()


@contextmanager
def _one_turn_at_a_time(user_id: int):
    with _in_flight_lock:
        busy = user_id in _in_flight
        _in_flight.add(user_id)
    if busy:
        raise service.AssistantError(429, "assistant_busy", "An explanation is already running. Wait for it to finish.", True)
    try:
        yield
    finally:
        with _in_flight_lock:
            _in_flight.discard(user_id)


def get_engine_client() -> Optional[EngineClient]:
    """The configured engine client, or None when the assistant is not configured (overridable in tests)."""
    settings = get_settings()
    if not settings.ai_engine_url or not settings.ai_engine_service_token:
        return None
    return HttpEngineClient(settings.ai_engine_url, settings.ai_engine_service_token)


@router.get("/coffees/{coffee_id}/taste-dna", response_model=TasteDnaExplanation)
def explain_taste_dna(
    request: Request,
    db: WorkspaceDB,
    principal: CurrentPrincipal,
    identity: IdentityDB,
    response: Response,
    coffee_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    client: Annotated[Optional[EngineClient], Depends(get_engine_client)],
) -> dict:
    refuse_cross_site(request)  # an engine turn spends the account's budget
    facts = load_facts(db)  # bound to the verified workspace: another account's coffee is simply absent
    db.rollback()  # read-only: release the transaction before the (slow) engine call
    response.headers["Cache-Control"] = "no-store"

    def admit():
        # Same house style as the data export: a per-account budget (429 too_many_attempts), plus one turn
        # in flight per account so a loop cannot hold the engine's slots.
        identity_service.charge_budget(identity, "assistant_explain", str(principal.user_id), get_settings().ai_explain_limit)
        return _one_turn_at_a_time(principal.user_id)

    return service.explain(facts, coffee_id, client, admit)
