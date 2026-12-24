# Phase B handover: the BeanLog AI assistant (Taste DNA explanation)

Recorded 2026-12-18 (Asia/Jakarta). Documentation only: nothing was re-run for this record. Test results
are those reported at each task's completion and in the independent review (`AI-06-security-review.md`).
Nothing here was pushed, merged, tagged, released or deployed.

## 1. Branch heads

Each head below was read with `git log -1` while writing this record.

| Task | Branch | Head | Base | What it holds |
|---|---|---|---|---|
| AI-01 | `feature/ai-engine-contract` | `92d78ed` | `41473b6` | `docs/ai/engine-contract-v1.md` |
| AI-02 (+AI-06 engine fixes) | `feature/ai-engine-go` | `2af393d` | `92d78ed` (via `f7983ca`) | Go mock engine in `ai-engine/`; base for AI-07 |
| AI-07 | `feature/ai-engine-atlas` | `7dbb273` | `2af393d` | `ai-engine/` image build, `deploy/ai-engine/` template |
| AI-03 (+AI-06 backend fixes) | `feature/ai-assistant-backend-v2` | `456c79f` | `41473b6` (via `9b2a6bb`) | `backend/app/assistant/`, config and router wiring, tests, `docs/architecture.md` section |
| AI-04 | `feature/ai-assistant-ui` | `36f6337` | `9b2a6bb` | `frontend/src/features/assistant/`, `frontend/src/api/assistant.ts`, 2-line hookup in `CoffeeDetailPage.tsx` |

`41473b6` is the frozen BeanLog candidate. A sixth branch, `feature/ai-assistant-backend` (also at
`41473b6`, no commits), is an abandoned worktree from a concurrent-edit incident during AI-03; ignore it.

**These are separate lines, not one integrated branch.** Integrating them is a remaining step before any
of this could ship, in the same way BL-T7 integrated Phase A's separate chains. This record does not do it.
For reference only: the three lines touch disjoint paths (engine: `ai-engine/`, `deploy/ai-engine/`,
`docs/ai/`; backend: `backend/`, `docs/architecture.md`; frontend: `frontend/`), `9b2a6bb` (inside the
frontend line's history) is an ancestor of `456c79f`, and a dry-run `git merge-tree` of the backend and
frontend lines produced no conflict. The engine line was checked by path disjointness only.

## 2. API contract version

Version `1`, as defined in `docs/ai/engine-contract-v1.md` (engine side: SSE turns, two read-only tools,
at most three tool calls per turn, structured errors). The user-facing endpoint is
`GET /api/v1/coffees/{id}/taste-dna`, returning `status` (`ok`, `uncertain`, `insufficient_history`),
`uncertain`, `explanation`, `notice`, `sources`, `evidence`.

## 3. Test evidence (as reported, not re-run)

| Area | Result |
|---|---|
| Engine, Go (AI-02) | `go test` pass (15 functions, 32 cases), `go vet` pass, `go test -race` pass |
| Engine after AI-06 fixes (`2af393d`) | `go test -race` and `go vet` pass; 9 new auth-refusal cases across the three protected endpoints |
| Engine in the Atlas branch (AI-07) | `go test -race`, 46 named tests pass; `go vet` pass |
| Backend, assistant (AI-03) | 86 passed on SQLite at `9b2a6bb` (assistant, config, intelligence, hardening) |
| Backend, independent review at `9b2a6bb` | `tests/test_assistant.py` 26 passed on SQLite and on PostgreSQL 18.7; 140-test regression set passed on SQLite |
| Backend after AI-06 fixes (`456c79f`) | assistant + config + hardening + identity-auth + coffees-API: 145 passed, SQLite only. **Not re-run on PostgreSQL after the fixes.** |
| Frontend (AI-04) | Node 24: lint, typecheck, build exit 0; Vitest 61 passed in 9 files (20 new) |
| Atlas image (AI-07) | built on the disposable `colima-atlas-test` daemon (linux/arm64); portless internal-network smoke test passed: `/health/live`, `/health/ready` and an authenticated mock turn |
| Mutation testing (AI-06) | 24 mutations, 19 caught, 5 survived and analysed; the two that mapped to real test gaps (L-1, L-4) are now closed |

## 4. Security review (AI-06)

Reviewer: beanlog-3. Report: `AI-06-security-review.md` in the session artifacts. **Critical 0, High 0,
Medium 3, Low 5.**

| Component | Verdict at review |
|---|---|
| AI-01 contract | APPROVE |
| AI-02 engine | APPROVE WITH FIXES (M-1 engine half, L-1) |
| AI-03 backend | APPROVE WITH FIXES (M-1 backend half, M-2, M-3) |
| AI-04 frontend | APPROVE |

Held up under review: workspace isolation (the ORM filter, and row-level security on PostgreSQL even with the
filter removed by mutation); context-reference replay fails closed; the engine enforces its own tool
allow-list and three-call cap; no write-capable tool exists; no token, credential or user text in logs;
prompt-injection text could not change tool selection or engine behaviour.

**Medium findings, all fixed:**

| ID | Finding | Fix |
|---|---|---|
| M-1 | One user could exhaust the engine's turn table (admission counted retained turns), and the backend had no rate limit | Engine `2af393d`: admission counts running turns and evicts the oldest terminal turn when full. Backend `456c79f`: per-account budget `BEANLOG_AI_EXPLAIN_LIMIT` (default 12 per 15 minutes, 429 `too_many_attempts`) plus one turn in flight per account (429 `assistant_busy`) |
| M-2 | The engine client honoured `http_proxy`/`https_proxy`, which would route the bearer token through a proxy | `456c79f`: `ProxyHandler({})` in the client, with a test using a local proxy listener |
| M-3 | Browser disconnect does not cancel the engine turn (deviation from contract section 5), documented only in code | `456c79f`: documented in `docs/architecture.md` as an accepted, bounded gap (buffered, not streamed; bounded by the 25 s deadline) |

**Low findings:** the two real test gaps are closed: L-1 (missing or non-Bearer `Authorization` header on
the engine, fixed in `2af393d`) and L-4 (brew history filtered to the requested coffee, fixed in
`456c79f`). The three non-practical items were left as they are:

- **L-2:** the backend text cleaner keeps invisible Unicode tag characters (U+E0000 to U+E007F) and bidi isolates (U+2066 to U+2069). The text still travels only as a JSON value under a fixed key, within the caller's own workspace, with no write tools.
- **L-3:** the backend's 30 s total budget is checked only when a real event arrives, so a hung engine that sends only heartbeats could hold a worker beyond it. The engine's own 25 s deadline bounds this in practice.
- **L-5:** no DOM-level tests for the React component (this repository has no DOM testing library); the pure state logic is tested, including mutation-strong cases.

The reviewer's gate before enabling any real, billable provider: per-user limiter (done), a decision on
disconnect propagation (accepted gap, see M-3), and a review of the real provider adapter's prompt
framing with tool results kept in a data role plus an engine-level adversarial-note test (not done, no real
provider exists yet).

## 5. Previewing it locally, end to end

Everything is mock-only: no provider, no external network call. First combine the lines in a scratch
checkout (do not do this on a branch you care about):

1. start from `feature/ai-assistant-backend-v2` (backend, `456c79f`);
2. merge `feature/ai-assistant-ui` (frontend; its backend commit is already an ancestor);
3. merge `feature/ai-engine-atlas` (engine, contract doc, deployment template; it contains the engine from `feature/ai-engine-go`).

Then, each in its own terminal:

- **Engine** (`ai-engine/`, Go): `cp config.yaml.example config.yaml`, then
  `ENGINE_SERVICE_TOKEN='local-development-token' go run ./cmd/engine -config config.yaml`. It listens on
  `127.0.0.1:8090` with the deterministic mock provider.
- **Backend** (`backend/`, per `docs/development.md`: `alembic upgrade head`, or `scripts/preview.sh setup` for isolated demo data):
  set `BEANLOG_AI_ENGINE_URL=http://127.0.0.1:8090` and `BEANLOG_AI_ENGINE_SERVICE_TOKEN=local-development-token`
  (the same value), then start the app on `127.0.0.1:8000`. The URL validator accepts plain `http` only on
  loopback. Use a disposable database, never personal data.
- **Frontend** (`frontend/`, Node 24): `npm run dev` on `127.0.0.1:5173`; it proxies `/api` to port 8000.

Open a coffee and press "Explain this coffee". The account needs at least three rated coffees (brew reviews
or tastings with an enjoyment rating) to get an explanation; with fewer, the panel shows the
"insufficient history" state and the engine is not called. Without the two `BEANLOG_AI_*` variables the
endpoint answers 503 `assistant_not_configured` and the panel shows a calm, no-retry message.
The Atlas-test container route is described in `deploy/ai-engine/README.md` (build with
`docker --context colima-atlas-test`; never Docker Desktop).

## 6. Deployment preparation (AI-07)

**Verified locally:** a digest-pinned multi-stage image (Go builder, Distroless static runtime), run as
UID/GID 65532, read-only root filesystem, no Linux capabilities, bounds of 128 MiB, 0.5 CPU and 64
processes, no published ports, token supplied as a mounted file via `ENGINE_SERVICE_TOKEN_FILE`; a
portless internal-network smoke test passed. No port collision, Docker Desktop untouched.

**Explicitly not done:** no real Atlas controller change (the current beta Atlas spec needs a host port,
while this service needs to join the `beanlog-backend` private network with none; the template only records
the intended shape for review), no live deployment, no public exposure or ingress, no TLS, no production
secrets (only a synthetic token was used). The backend's sanitised `assistant_unavailable` mapping for a
stopped engine could not be exercised from the engine-only branch and must be confirmed when the branches
are integrated.

## 7. Open owner decisions (unresolved)

1. **Source reuse.** The owner has accepted Apache-2.0 reuse of agent-orchestrator, subject to its actual
   LICENSE/NOTICE and attribution terms. No agent-orchestrator code has been copied so far, so no attribution
   is currently owed. Any future reuse must preserve its notices.
2. **Integration.** Phase B is integrated on `integration/phase-b-final`; the Phase A-based preparation is
   recorded below. It has not been merged into `main`.
3. **A real provider.** Whether and when to wire one up (mock-only everywhere today). This requires
   reviewing the first real adapter's prompt construction and tool-result framing, per AI-06.
4. **Rate-limit window.** The per-account limit reuses the house 15-minute fixed window. Confirm that is an
   acceptable UX trade-off, or ask for a dedicated shorter-window limiter later.
5. **AI-05.** The Brew Bench mobile entry point was skipped as explicitly optional; the owner can request it
   separately.
6. **Publishing.** No push, merge, tag, release or deploy of any of this has happened or is requested.

## 8. Linear integration

The five Phase B lines are combined on `integration/phase-b-final`; the verified code head is
`9477440` (based on frozen `41473b6`; the initial eight-pick head was `e4b0c5b`). Cherry-picks
with `-x` were applied in order:
`92d78ed`, `f7983ca`, `2af393d`, `7dbb273`, `9b2a6bb`, `456c79f`, `36f6337`, `ef8ecb4`.
All applied cleanly; there were no conflicts or resolutions.

On the initial eight-pick head, Go `vet` passed and `go test -race -count=1 ./...` passed
(46 named tests); frontend lint, typecheck, production build and Vitest passed (61 tests) on Node 24.
The linux/arm64 engine image also built on `colima-atlas-test`; its portless internal-network smoke
passed live/readiness and an authenticated mock SSE turn with the engine healthy, read-only, and
without port bindings. The smoke container, network and synthetic-token volume were removed.

The focused assistant/regression SQLite set passed on `9477440` (145 tests), and the SQLite pairing
check passed (2 tests). PostgreSQL 18.7 initially exposed that `bl_budget` rejected the
`assistant_explain` scope (22 failures in the selected set); PostgreSQL-only revision
`d54ac7812e30` adds the bounded scope and refusal semantics. After that fix, the focused PostgreSQL
set plus direct budget and fresh-migration checks passed (145 passed, 2 skipped). The Go, frontend,
and engine files were unchanged by this PostgreSQL-only follow-up.
The subsequent full PostgreSQL 18.7 regression (`scripts/test.sh postgresql 18`) passed on
`7e41073`: 1,569 passed, 270 skipped, 0 failures (exit 0).

## Addendum, 2026-12-19: review-fix round

Integration head `f8dc61b`. B-M1 budget scope and clamp tests were added (`f8dc61b`); PostgreSQL 18.7: 63 passed; mutations P1 to P4 were all caught; Opus review: APPROVE. Nothing above was rewritten.

## Addendum, 2026-12-19: Phase B prepared against Phase A

`integration/phase-b-on-a` replays the Phase B commits on Phase A `13929da` and carries the Phase A deploy
and readiness changes. It uses the mock provider only and has not been merged into `main`.
