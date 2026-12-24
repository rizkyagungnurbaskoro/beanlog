"""HTTP client for the private engine (contract v1). Standard library only; no redirects.

The service bearer token is sent in one header and never appears in an exception message, a log
line or anything returned to a caller. Raw engine error bodies are parsed for the stable ``code``
and ``retryable`` fields only; the engine's message text is dropped.
"""

import http.client
import json
import logging
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Optional, Protocol

logger = logging.getLogger(__name__)

CONTRACT_VERSION = "1"
MAX_STREAM_BYTES = 256 * 1024
MAX_LINE_BYTES = 64 * 1024
KNOWN_ERROR_CODES = frozenset({
    "invalid_request", "unauthorized", "turn_id_conflict", "context_unavailable", "tool_not_allowed",
    "overloaded", "provider_unavailable", "deadline_exceeded", "internal_error",
})


class EngineError(Exception):
    """A failure reported by (or while talking to) the engine. ``code`` is a contract code or
    ``transport`` / ``protocol`` for failures on our side of the wire."""

    def __init__(self, code: str, retryable: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


@dataclass(frozen=True)
class EngineEvent:
    name: str
    data: dict[str, Any]


class EngineClient(Protocol):
    def stream_turn(self, request: dict[str, Any], timeout_s: float) -> Iterator[EngineEvent]: ...

    def post_tool_result(self, turn_id: str, call_id: str, result: dict[str, Any]) -> None: ...

    def cancel_turn(self, turn_id: str) -> None: ...


def error_from_envelope(envelope: Any) -> EngineError:
    """Reduce an engine error object to its code and retryable flag; everything else is dropped."""
    body = envelope.get("error") if isinstance(envelope, dict) and "error" in envelope else envelope
    code = body.get("code") if isinstance(body, dict) else None
    if not isinstance(code, str) or code not in KNOWN_ERROR_CODES:
        return EngineError("internal_error", False)
    return EngineError(code, body.get("retryable") is True)


@contextmanager
def _boundary() -> Iterator[None]:
    """Around every read and decode of an engine response: whatever fails there becomes an
    ``EngineError``. Only the exception's type name is logged, never a message, body or token."""
    try:
        yield
    except EngineError:
        raise
    except Exception as exc:
        logger.warning("engine response failed: %s", type(exc).__name__)
        raise EngineError("transport", True) from None


class _BoundedWire:
    """The response's socket file with a byte budget that includes chunk framing. ``http.client``
    accepts a negative chunk size and then reads to EOF, so the bound has to sit underneath it."""

    def __init__(self, fp: Any, budget: int) -> None:
        self._fp = fp
        self._left = budget

    def _take(self, read: Callable[[int], bytes], size: Optional[int]) -> bytes:
        if size is None or size < 0:
            raise http.client.HTTPException("unbounded read")
        data = read(min(size, self._left + 1))
        self._left -= len(data)
        if self._left < 0:
            raise http.client.HTTPException("response is larger than its limit")
        return data

    def read(self, size: Optional[int] = None) -> bytes:
        return self._take(self._fp.read, size)

    def read1(self, size: int = -1) -> bytes:
        return self._take(self._fp.read1, size)

    def readline(self, size: int = -1) -> bytes:
        return self._take(self._fp.readline, size)

    def __getattr__(self, name: str) -> Any:  # peek, flush, close: nothing is consumed
        if name.startswith("readinto"):
            raise AttributeError(name)
        return getattr(self._fp, name)


def _bound(response: Any, budget: int) -> None:
    fp = getattr(response, "fp", None)
    if fp is not None:
        response.fp = _BoundedWire(fp, budget)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:  # the token must never follow a redirect
        return None


def parse_sse(lines: Iterator[bytes], max_bytes: int = MAX_STREAM_BYTES) -> Iterator[EngineEvent]:
    """Server-sent events -> validated events. Comments (heartbeats) are skipped."""
    name: Optional[str] = None
    data: list[str] = []
    total = 0
    for raw in lines:
        total += len(raw)
        if total > max_bytes or len(raw) > MAX_LINE_BYTES:
            raise EngineError("protocol")
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if line == "":
            if name is not None and data:
                yield _event(name, "\n".join(data))
            name, data = None, []
        elif line.startswith(":"):
            continue
        else:
            field, _, value = line.partition(":")
            value = value[1:] if value.startswith(" ") else value
            if field == "event":
                name = value
            elif field == "data":
                data.append(value)


def _event(name: str, payload: str) -> EngineEvent:
    try:
        body = json.loads(payload)
    except (ValueError, RecursionError):
        raise EngineError("protocol") from None
    if not isinstance(body, dict) or body.get("contract_version") != CONTRACT_VERSION:
        raise EngineError("protocol")
    return EngineEvent(name, body)


class HttpEngineClient:
    def __init__(self, base_url: str, token: str) -> None:
        self._base = base_url.rstrip("/")
        self._token = token
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)  # the private engine is never proxied

    def _request(self, method: str, path: str, body: Optional[dict[str, Any]], accept: str) -> urllib.request.Request:
        data = None if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
        request = urllib.request.Request(self._base + path, data=data, method=method)
        request.add_header("Authorization", f"Bearer {self._token}")
        request.add_header("Accept", accept)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        return request

    def _open(self, request: urllib.request.Request, timeout_s: float):
        with _boundary():
            try:
                return self._opener.open(request, timeout=max(timeout_s, 0.1))
            except urllib.error.HTTPError as exc:
                try:
                    _bound(exc.fp, 2 * MAX_LINE_BYTES)
                    envelope = json.loads(exc.read(MAX_LINE_BYTES))
                except Exception as failure:  # the status alone still makes it an engine error
                    logger.warning("engine error body unreadable: %s", type(failure).__name__)
                    envelope = None
                finally:
                    exc.close()
                raise error_from_envelope(envelope) from None

    def stream_turn(self, request: dict[str, Any], timeout_s: float) -> Iterator[EngineEvent]:
        response = self._open(self._request("POST", "/v1/turns", request, "text/event-stream"), timeout_s)
        deadline = time.monotonic() + timeout_s
        with _boundary():
            try:
                _bound(response, 2 * MAX_STREAM_BYTES)  # room for the chunk framing around the stream
                for event in parse_sse(iter(lambda: response.readline(MAX_LINE_BYTES + 1), b"")):
                    yield event
                    if time.monotonic() > deadline:
                        raise EngineError("deadline_exceeded", True)
            finally:
                response.close()

    def post_tool_result(self, turn_id: str, call_id: str, result: dict[str, Any]) -> None:
        body = {"contract_version": CONTRACT_VERSION, "call_id": call_id, "result": result}
        request = self._request("POST", f"/v1/turns/{turn_id}/tool-results", body, "application/json")
        with _boundary(), self._open(request, 5.0):
            return

    def cancel_turn(self, turn_id: str) -> None:
        try:
            request = self._request("DELETE", f"/v1/turns/{turn_id}", None, "application/json")
            with _boundary(), self._open(request, 2.0):
                return
        except EngineError:
            logger.warning("engine turn cancellation failed")
