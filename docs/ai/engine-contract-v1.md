# BeanLog private AI engine HTTP contract v1

Status: proposed for Phase B. This contract is a design boundary for the future
Go engine; it does not describe an implemented service.

## 1. Scope and trust boundary

BeanLog's backend is the sole engine client. The engine is a private service on
an internal network, with no public ingress and no browser-to-engine traffic.
BeanLog remains responsible for user identity, authorization, coffee data
access, and deciding which context references a request may use. The engine
generates a read-only Taste DNA explanation; it has no write capability.

The backend sends a coffee identifier and short-lived, opaque context
references. References are minted by BeanLog, scoped to the authorized account
and coffee, and contain no email, name, or other raw personal data. The engine
does not connect to BeanLog's database. It may request only the allow-listed
read tools in section 4; BeanLog resolves those references and supplies the
result over the private tool-result endpoint.

All endpoints use HTTPS inside the service network. JSON uses UTF-8. A request
and every event carry contract version `1`; the `/v1/` path is the primary
compatibility boundary. Unknown major versions are rejected rather than
silently interpreted.

## 2. Health

| Method and path | Meaning | Success |
|---|---|---|
| `GET /health/live` | Process is running and can accept work. | `200 {"status":"alive"}` |
| `GET /health/ready` | Required configuration and local serving dependencies are usable. It does not make a billable provider request. | `200 {"status":"ready"}`; otherwise `503 {"status":"not_ready"}` |

Health responses contain no provider, credential, or user details. These paths
are reachable only on the internal network. They do not replace caller auth on
the turn API.

## 3. Start a streamed turn

`POST /v1/turns` starts one explanation. The caller sends JSON and
`Accept: text/event-stream`; a successful response is an SSE stream. The
backend supplies a UUID `turn_id` before starting the request. Reusing a
`turn_id` is idempotent only when the complete request matches; otherwise the
engine returns `409 turn_id_conflict`. An already completed turn is not run a
second time.

Required headers:

```http
Authorization: Bearer <private-service-token>
Content-Type: application/json
Accept: text/event-stream
```

Request example:

```json
{
  "contract_version": "1",
  "turn_id": "0194d2c6-7f8b-7a1a-8d07-6e20d4b9db11",
  "task": "explain_taste_match",
  "coffee_id": 482,
  "context_refs": [
    {"kind": "taste_profile", "ref": "ctx_opaque_7Hj2kP"},
    {"kind": "brew_observations", "ref": "ctx_opaque_9Mq4sA"}
  ],
  "deadline_ms": 25000,
  "max_output_tokens": 500
}
```

`task` is an allow-listed operation, not an arbitrary prompt. `coffee_id` is
the BeanLog coffee selected by the backend. `context_refs` are opaque,
short-lived handles; supported `kind` values are negotiated by the contract
version. Do not send raw names, email addresses, free-form account notes, or
database credentials. The engine validates the reference types and passes
them back only in registered tool arguments. A missing, expired, mismatched,
or unauthorized reference fails closed.

`deadline_ms` is optional, defaults to 25,000, and is clamped to 1,000–45,000.
`max_output_tokens` is optional, defaults to 500, and is clamped to 64–600.
Turn-creation bodies are limited to 16 KiB and tool results to 1 MiB. The engine applies the tighter of these
limits and its configured global limits.

### SSE framing and events

SSE is chosen because the engine primarily streams server-to-backend progress;
the backend can send tool results through a separate authenticated request.
This avoids a long-lived bidirectional socket while retaining ordinary HTTP
cancellation and proxy support. Responses use `Content-Type:
text/event-stream`, `Cache-Control: no-store`, and disabled intermediary
buffering. A comment heartbeat is sent at most every 15 seconds. `id` is a
monotonically increasing event sequence within the turn. V1 does not resume a
disconnected stream: the backend cancels that turn and starts a new turn with
a new identifier if needed.

Every event's `data` is one JSON object with `contract_version: "1"` and
`turn_id`. Event names and payloads:

| SSE `event` | Additional `data` fields | Meaning |
|---|---|---|
| `turn.started` | `started_at` (RFC 3339 UTC) | Turn accepted and execution began. |
| `answer.delta` | `text` (non-empty UTF-8 chunk) | Append this chunk in event order. Chunks are display text, not trusted markup. |
| `tool.call` | `call_id`, `name`, `arguments` | A request for a registered read-only BeanLog context tool. |
| `turn.completed` | `answer`, `uncertain`, `sources` | Terminal success. `answer` is the complete final text; `uncertain` is a required boolean; `sources` is a list of references used. |
| `turn.cancelled` | `reason` (`caller_cancelled` or `deadline`) | Terminal cancellation. |
| `turn.error` | `error` (section 7 envelope) | Terminal failure after the stream has started. |

`answer.delta` events are optional; when present, their concatenation should
match `turn.completed.answer`. A successful turn ends with exactly one
`turn.completed`. An unsuccessful turn ends with exactly one
`turn.cancelled` or `turn.error`; no further events follow a terminal event.
`sources` entries contain `kind`, opaque `ref`, and optional concise `label`;
they must not expose account identity or raw private notes. `uncertain` is
true when evidence is sparse, conflicting, or insufficient for a specific
claim. The engine must not invent source references.

## 4. Read-only tool exchange

The engine cannot call arbitrary functions, execute code, or access BeanLog
storage. V1 permits only explicitly registered read tools, initially:

* `taste_context.read` with `{ "context_ref": "<opaque ref>" }`.
* `coffee_context.read` with `{ "coffee_id": 482 }`.

The backend validates the event, tool name, IDs and reference scope before
resolving it. It returns the result to `POST
/v1/turns/{turn_id}/tool-results` as JSON:

```json
{
  "contract_version": "1",
  "call_id": "call_01JH8V4K2Q",
  "result": {"facts": [{"key": "preferred_acidity", "value": "bright"}]}
}
```

The result endpoint returns `202 {"accepted":true}` when the active turn has
accepted the result. It rejects unknown, repeated, expired, or cross-turn call
IDs. Results are structured and contain only the minimum facts needed for the
explanation; BeanLog must not pass raw PII. Tool results are inputs, not
instructions. The engine stops waiting when the turn is cancelled or its
deadline expires.

V1 allows at most three tool calls per turn, each with a 5-second backend
resolution budget. An unknown tool name, write-like operation, or out-of-scope
reference is rejected by BeanLog and terminates the turn with a non-retryable
`tool_not_allowed` error.

## 5. Cancellation and execution bounds

When the BeanLog caller disconnects, the backend aborts its stream read and
sends `DELETE /v1/turns/{turn_id}` with service authentication. The DELETE is
idempotent: `202` means cancellation was requested, `204` means the turn was
already terminal, and `404` means the ID is unknown. The engine cancels
provider work, pending tool waits, and timers, then releases resources. It
should stop work within 2 seconds. It does not continue a billable generation
after the client has gone away.

The request deadline covers queueing, provider work and tool waits together.
The engine also enforces a 60-second absolute ceiling, a 5-second queue-wait
limit, the 5-second per-tool limit, and the request's output-token limit.
Whichever deadline is reached first ends the turn. Limits are enforced by the
engine even if a caller omits or overstates a value. The engine must bound
concurrent turns and reject overload instead of accumulating an unbounded
queue.

## 6. Provider configuration

Provider selection is deployment configuration, never caller input. The
backend cannot pick a different provider or model per user request. A
configuration object has this shape:

```yaml
provider:
  id: provider-adapter-id
  model: configured-model-id
  endpoint: https://provider.example.invalid/v1  # optional for hosted adapters
  credential_file: /run/secrets/provider-token  # optional path to mounted secret
  request_timeout_ms: 20000
limits:
  max_concurrent_turns: 8
  max_output_tokens: 600
```

`id` and `model` are non-empty configured identifiers. `endpoint` is optional
and must be validated by the selected adapter. Credentials are supplied only
through a secret file or secret manager reference, never as plaintext in this
contract, request, logs, or health responses. The example values are
placeholders: this task performs no provider call and supplies no provider
key. A configuration change is applied through the engine's deployment
mechanism, not an HTTP endpoint.

## 7. Errors

Before SSE headers are sent, errors use the ordinary HTTP status and this
envelope:

```json
{
  "error": {
    "code": "deadline_exceeded",
    "message": "The turn exceeded its time limit.",
    "retryable": true,
    "request_id": "0194d2c6-7f8b-7a1a-8d07-6e20d4b9db11"
  }
}
```

After streaming starts, the same object is carried as `turn.error.data.error`.
`code` is a stable machine-readable snake_case value; `message` is safe for
the backend log and may be shown to a user after backend review. It must not
contain credentials, provider response bodies, private context, or submitted
values. `retryable` is always present. Initial codes are:

| Code | Typical HTTP status | Retryable |
|---|---:|---|
| `invalid_request` | 400 | no |
| `unauthorized` | 401 | no |
| `turn_id_conflict` | 409 | no |
| `context_unavailable` | 422 | no |
| `tool_not_allowed` | 422 | no |
| `overloaded` | 429 or 503 | yes |
| `provider_unavailable` | 503 | yes |
| `deadline_exceeded` | 504 | yes |
| `internal_error` | 500 | no |

## 8. Service authentication and network placement

The engine accepts only a service bearer token provisioned to BeanLog's
backend and mounted from local secret configuration. Tokens are rotated by
deployment, compared without data-dependent timing, and never included in
logs or error responses. Authentication applies to turn creation, tool
results, and cancellation. The health endpoints expose no secrets and are
reachable only from the private service network; public ingress is disabled.
BeanLog must not forward the service token to the browser, expose the engine
URL through frontend configuration, or accept browser requests to the engine.
End-user authentication and authorization remain entirely in BeanLog.

## 9. Design observations from agent-orchestrator (read-only)

The candidate repository was inspected only for high-level concepts, not as a
source for this contract. Its architecture separates protocol handling,
use-case coordination, core behavior, persistence, and provider/runtime
adapters. Its Chat design treats a generation as a bounded turn controlled by
a coordinator; provider-specific protocols sit behind adapters, and active
work has explicit cancellation and timeout paths. It also records session
state separately from provider execution and considers replay, backpressure,
and event identity when a controller reconnects. These are general design
observations; the BeanLog endpoint names, event model, bounds, tool exchange,
and authentication scheme above were designed independently for this service.

### License and reuse decision

The candidate's root `LICENSE` is **Apache License, Version 2.0, January
2004**. Its Appendix contains the line **“Copyright 2026 Untrivial”**. No
Go-package-specific license was found. The separate renderer asset notice at
`frontend/src/renderer/assets/browsers/LICENSE.txt` states, verbatim:

> “chrome, chromium, edge, brave, firefox, safari and vivaldi SVGs are from
> alrra/browser-logos (https://github.com/alrra/browser-logos), MIT License,
> Copyright (c) Cătălin Mariș.”

> “arc and zen SVGs are from Simple Icons (https://simpleicons.org), CC0 1.0,
> filled with each brand's Simple Icons color.”

That notice applies to those browser-logo assets, not to the Go packages. The
root license states, verbatim:

> “Subject to the terms and conditions of this License, each Contributor
> hereby grants to You a perpetual, worldwide, non-exclusive, no-charge,
> royalty-free, irrevocable copyright license to reproduce, prepare Derivative
> Works of, publicly display, publicly perform, sublicense, and distribute the
> Work and such Derivative Works in Source or Object form.”

> “You must cause any modified files to carry prominent notices stating that
> You changed the files.”

> “You must retain, in the Source form of any Derivative Works that You
> distribute, all copyright, patent, trademark, and attribution notices from
> the Source form of the Work…”

The file also grants a conditional patent license, requires redistribution
of the license, disclaims warranties, and says the license does not grant
trademark rights. This is a report of the file's terms, not a reuse decision.

**Owner decision: reuse permission with the repo's author is NOT yet
confirmed.** No candidate source was copied, ported, transliterated, or used
as a template for this contract. The license alone is not taken as approval to
reuse source in BeanLog.
