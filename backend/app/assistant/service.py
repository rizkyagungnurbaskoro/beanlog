"""Taste DNA explanation: gather context (read-only), run one engine turn, validate the outcome."""

import logging
from contextlib import nullcontext
import time
import uuid
from collections.abc import Callable
from typing import Any, Optional

from app.assistant import context as ctx
from app.assistant.engine_client import CONTRACT_VERSION, EngineClient, EngineError, error_from_envelope
from app.core.errors import AppError, NotFoundError
from app.intelligence.facts import Facts

logger = logging.getLogger(__name__)

TASK = "explain_taste_match"
DEADLINE_MS = 25_000
MAX_OUTPUT_TOKENS = 500
MAX_TOOL_CALLS = 3
MAX_ANSWER_CHARS = 4_000
TOTAL_BUDGET_S = DEADLINE_MS / 1000 + 5

# status values the UI renders: only "ok" may read as a confident answer
STATUS_OK = "ok"
STATUS_UNCERTAIN = "uncertain"
STATUS_INSUFFICIENT = "insufficient_history"

NOTICES = {
    STATUS_UNCERTAIN: "The assistant is not sure about this one: your history does not give it enough to be specific. Treat the text as a guess.",
    STATUS_INSUFFICIENT: "Not enough rated coffees yet for a Taste DNA explanation. Rate a few more brews or tastings and try again.",
}

# engine code -> (HTTP status, API code, safe message, retryable)
_ERRORS = {
    "deadline_exceeded": (504, "assistant_timeout", "The assistant took too long. Try again.", True),
    "overloaded": (503, "assistant_busy", "The assistant is busy. Try again shortly.", True),
    "provider_unavailable": (503, "assistant_unavailable", "The assistant is unavailable right now. Try again later.", True),
    "transport": (503, "assistant_unavailable", "The assistant is unavailable right now. Try again later.", True),
}
_FALLBACK = (502, "assistant_error", "The assistant could not produce an explanation.", False)


class AssistantError(AppError):
    def __init__(self, status: int, code: str, message: str, retryable: bool) -> None:
        super().__init__(message, code=code, extra={"retryable": retryable},
                         headers={"Retry-After": "5"} if status == 503 else None)
        self.status_code = status


def assistant_error(exc: EngineError) -> AssistantError:
    """Public, sanitised mapping. Engine messages and bodies are never forwarded."""
    return AssistantError(*_ERRORS.get(exc.code, _FALLBACK))


def explain(facts: Facts, coffee_id: int, client: Optional[EngineClient], admit: Optional[Callable[[], Any]] = None) -> dict[str, Any]:
    """``admit`` runs only when an engine turn is about to start (the rate limit): answers that need no
    engine call cost nothing."""
    if coffee_id not in facts.coffees:
        raise NotFoundError("Coffee")
    if client is None:
        raise AssistantError(503, "assistant_not_configured", "The assistant is not configured.", False)
    evidence = ctx.evidence(facts, coffee_id)
    base = {"coffee_id": coffee_id, "evidence": evidence}
    if evidence["rated_coffees"] < ctx.MIN_RATED_COFFEES:
        # No opinion can be formed: say so without spending a provider call.
        return {**base, "status": STATUS_INSUFFICIENT, "uncertain": True, "explanation": None, "sources": [],
                "notice": NOTICES[STATUS_INSUFFICIENT]}
    with admit() if admit is not None else nullcontext():
        answer, uncertain, sources = _run_turn(facts, coffee_id, client)
    status = STATUS_UNCERTAIN if uncertain else STATUS_OK
    return {**base, "status": status, "uncertain": uncertain, "explanation": answer, "sources": sources,
            "notice": NOTICES.get(status)}


def _run_turn(facts: Facts, coffee_id: int, client: EngineClient) -> tuple[str, bool, list[dict[str, str]]]:
    registry = ctx.ContextRegistry(coffee_id)
    registry.mint(ctx.KIND_TASTE_PROFILE)
    registry.mint(ctx.KIND_BREW_OBSERVATIONS)
    turn_id = str(uuid.uuid4())
    request = {  # fixed fields only: nothing a user typed is interpolated into this object
        "contract_version": CONTRACT_VERSION, "turn_id": turn_id, "task": TASK, "coffee_id": coffee_id,
        "context_refs": registry.context_refs(), "deadline_ms": DEADLINE_MS, "max_output_tokens": MAX_OUTPUT_TOKENS,
    }
    started = time.monotonic()
    terminal = False
    calls = 0
    try:
        for event in client.stream_turn(request, TOTAL_BUDGET_S):
            if event.data.get("turn_id") != turn_id:
                raise EngineError("protocol")
            if event.name == "tool.call":
                calls += 1
                if calls > MAX_TOOL_CALLS:
                    raise EngineError("tool_not_allowed")
                result = _resolve_tool(facts, registry, coffee_id, event.data)
                client.post_tool_result(turn_id, event.data["call_id"], result)
            elif event.name == "turn.completed":
                terminal = True
                return _completed(event.data, registry)
            elif event.name == "turn.error":
                terminal = True
                raise error_from_envelope(event.data.get("error"))
            elif event.name == "turn.cancelled":
                terminal = True
                raise EngineError("deadline_exceeded", True)
            # turn.started, answer.delta and unknown future events need no action: the final answer is
            # taken whole from turn.completed.
            if time.monotonic() - started > TOTAL_BUDGET_S:
                raise EngineError("deadline_exceeded", True)
        terminal = True  # the stream is over: nothing left running to cancel
        raise EngineError("protocol")
    except EngineError as exc:
        raise assistant_error(exc) from None
    finally:
        if not terminal:
            client.cancel_turn(turn_id)


def _resolve_tool(facts: Facts, registry: ctx.ContextRegistry, coffee_id: int, event: dict[str, Any]) -> dict[str, Any]:
    """Only the two allow-listed read tools, only for this turn's coffee and minted references."""
    name, args, call_id = event.get("name"), event.get("arguments"), event.get("call_id")
    if not isinstance(call_id, str) or not call_id or not isinstance(args, dict):
        raise EngineError("tool_not_allowed")
    try:
        if name == "coffee_context.read" and set(args) == {"coffee_id"}:
            if isinstance(args["coffee_id"], bool) or args["coffee_id"] != coffee_id:
                raise ctx.ContextRefError("coffee out of scope")
            return ctx.coffee_facts(facts, coffee_id)
        if name == "taste_context.read" and set(args) == {"context_ref"}:
            kind = registry.resolve(args["context_ref"])
            if kind == ctx.KIND_TASTE_PROFILE:
                return ctx.taste_profile_facts(facts)
            if kind == ctx.KIND_BREW_OBSERVATIONS:
                return ctx.brew_observation_facts(facts, coffee_id)
    except ctx.ContextRefError:
        pass
    raise EngineError("tool_not_allowed")


def _encodable(text: str) -> bool:
    """False for a lone surrogate: JSON can carry one, the UTF-8 response cannot."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _completed(data: dict[str, Any], registry: ctx.ContextRegistry) -> tuple[str, bool, list[dict[str, str]]]:
    answer, uncertain, sources = data.get("answer"), data.get("uncertain"), data.get("sources")
    if not isinstance(answer, str) or not answer.strip() or len(answer) > MAX_ANSWER_CHARS or not _encodable(answer):
        raise EngineError("protocol")
    if not isinstance(uncertain, bool) or not isinstance(sources, list):
        raise EngineError("protocol")
    kept: list[dict[str, str]] = []
    for s in sources:
        if not isinstance(s, dict) or not registry.knows(s.get("kind"), s.get("ref")):
            logger.warning("engine returned a source reference this turn did not mint; dropped")
            continue
        entry = {"kind": s["kind"], "ref": s["ref"]}
        label = ctx.clean_text(s.get("label"), 80)
        if label:
            if not _encodable(label):
                raise EngineError("protocol")
            entry["label"] = label
        kept.append(entry)
    return answer.strip(), uncertain, kept
