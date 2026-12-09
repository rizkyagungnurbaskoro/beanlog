# Progress

**Mission (2026-12-09):** Phase 7A, Core identity and workspace foundation (owner brief), on branch `feat/identity-workspaces` from `main@61419fd`. The brief authorises local commits and a `--no-ff` merge after an independent review. Never push. Do not upgrade the alpha. Do not touch personal or preview databases, Brew Bench or Vapor. Do not begin 7B or sync.
**Current milestone:** 7A is implemented and verified. The security review and merge are recorded below.
**Atlas private alpha (unchanged by 7A):** Phase 6 image on `http://beanlog.localhost:8080` (localhost only, fictional data, volume `beanlog-alpha-data`). Details: `docs/deployment.md`. API acceptance: `scripts/alpha_acceptance.py`.

## Phase 7A (identity and workspaces, ADR-10)
- Design: `docs/identity-and-workspaces.md` (decisions, enforcement matrix, threat model, runbook). PostgreSQL plan: `docs/postgresql-readiness.md`. Owner decisions are recorded in `docs/product-convergence.md` §10.
- Backend `90d3179`: identity tables, sessions with rotating refresh tokens, `workspace_id` on 21 tables, UUIDv7 `public_id` on 14 tables, isolation triggers, ORM criteria, SQL guard, operator CLI, restore revokes sessions, and a preflight check for required triggers. Migration `9b2f6d1c7e45` (head) is transactional, and its down/up path is tested.
- Frontend and QA `b81acf8`: sign-in gate, refresh coordinated across tabs, cache cleared on every identity change, cross-tab sign-out, and an account page. The acceptance suites now sign in, and there is a new identity suite. Isolated previews build into their own run directory.
- New dependency (authorised by the brief): `argon2-cffi==25.1.0`, plus `argon2-cffi-bindings==26.2.0`, `cffi==2.1.1` and `pycparser==3.11` (3.12 needs Python ≥ 3.11).

## Verified (2026-12-09)
- Backend `pytest`: 1202 passed after the review fixes. That is 1135 pre-existing tests (run authenticated) plus 37 auth, 8 workspace-isolation, 8 migration and 14 SQL-guard tests. Also clean: pip check and compileall.
- The isolation suite fails all 8 of its tests when the ORM workspace criteria are disabled (mutation check). It is not vacuous.
- Frontend: lint ✓, `tsc -b` ✓, vitest 41 ✓, build ✓. The main chunk is 525 kB; it was 513 kB on main, where the >500 kB warning already appeared.
- Browser (Playwright + system Chrome, isolated previews with their own data directories and ports): Brewing Lab 23/23, Sensory 27/27, Intelligence 31/31, all signed in; new identity suite 15/15.
- The sensory suite failed at step 13 on 2 of 4 runs. The table was read before re-rendering. The suite now waits for the content; 27/27 after the fix.
- The image builds locally (`beanlog:phase7a-check`, not deployed). In the container, Argon2id takes 39 ms and 37 MiB. Production migrate and preflight passed on a throwaway volume, which was removed.

## Independent review (reviewer agent, opus, 2026-12-09)
No Critical or High findings. Isolation across routes, search, aggregates, idempotency, photo files and blind cupping was verified clean. Every finding below is fixed and has a regression test that fails on the original code (M1 and M2 were checked by reverting the fix):
- **M1:** a retired refresh-token sibling could take the grace path and start a second permanent chain. Retired tokens are now also expired, so presenting one counts as reuse.
- **M2:** password change had no throttle. It now shares the account's sign-in budget and returns 429 with Retry-After.
- **M3:** downgrade could merge several accounts' data into one archive. It now refuses when more than one workspace owns records.
- **L1:** the SQL guard now checks comma-joined FROM lists, requires `<t>.workspace_id = ?` with the bound id among the parameters, and has its own tests. A test keeps product code away from raw connection SQL.
- **L2:** login attempts are counted before the Argon2 verify, so a parallel burst gets no more than the limit. Successful logins are refunded.
- **L3:** an email conflict at invite registration counts against the client's budget.
- **L4:** the web client never retries a request after the identity changed mid-flight.
- **L5:** new operator command `disable-account`.

## Known limitations (7A)
- `public_id` is stored but not returned by the product API yet. It will be exposed with the sync contract, together with blind-cupping masking.
- Lockout DoS: 5 failed logins per 15 minutes lock an account, and behind the Atlas proxy the per-client limit is global. This is acceptable on loopback only.
- There is no self-service password recovery and no email. Recovery is the operator CLI `reset-password`.
- `scripts/alpha_acceptance.py` and `docs/qa/alpha-ui-acceptance.mjs` target the un-upgraded alpha, so they do not sign in yet.
- Integer ids are sequential across workspaces. A user can infer total record volume, but not content.

## Earlier phases

## Completed (Phase 4)
- Phase 3 acceptance (15/15 journeys, real browser) — one material defect fixed: more than one primary action per screen (`e646ecf`, merged `3ec2eb9`).
- Backend `feat/brewing-lab-backend` (`b776d85`): equipment, immutable recipe versions + steps, preferred recipe per coffee, brew sessions (draft → completed → voided) with exactly-once inventory deduction, dose correction and void through ledger corrections, reviews, experiments with variations, explainable rule-based recommendations, comparisons. Migration `b7d4e2a9c613` (head) with integrity triggers. ADR-7 in `architecture.md`.
- Review fixes `bc4963e`; conclusion sets the preferred recipe + preview brewing demo `6435d5c`; frontend `1353654` (`feat/brewing-lab-ui`).

## Verified (2026-12-02)
- Backend `pytest` 1041 passed. Frontend lint ✓, `tsc -b` ✓, vitest 21 ✓, build ✓ (lab routes lazy-loaded; main chunk 495 kB).
- Browser (Playwright + system Chrome, throwaway DB): 23/23 — the 20 §24 journeys incl. lost completion response retried with the same key (one deduction; a new key → 409), double-click guard, correction +0.4 g and void +17 g with ledger sum = remaining, desktop 1440 + mobile 390 without overflow. Script: `docs/qa/brewing-lab-acceptance.mjs`.
- Independent review of the backend (opus): no must-fix; 1 should-fix (documented: triggers guard session writes only) and 4 nits (fixed).

## Decisions
- ADR-7 Brewing Lab. Low-stock threshold 25 % is provisionally approved as a product default (owner may change it).
- Recommendations are deterministic rules over coffee facts, personal history and preference; every value carries its basis; no AI or paid services.

## Known issues / owner decisions
- **Personal database** `backend/data/beanlog.db` was never opened, migrated or modified (tests assert it). It is still at its own schema revision: before using Phase 4 with personal data, back it up and run `alembic upgrade head` yourself.
- **Sync duplicates recur**: empty folders named `… 2` exist (`.claude/agents 2`, `.claude/rules 2`, `docs/design 2`, `frontend/src/features/{inventory,library,roasters} 2`; Nov 28–30). Git ignores empty folders; they were left untouched. The project folder appears to be inside a file-sync service — consider excluding it.
- `.claude/rules/design.md` and the design-language skill still say "no direction approved" (protected; update by hand). `backend/.env.example` unverifiable.
- Timer is client-side and not persisted across reloads (optional by design). Idempotency keys live in memory per operation; a reload before retrying relies on the server's business uniqueness (second completion → 409).
- Recommendations cannot account for water chemistry or grinder calibration across grinders; brew comparison flags differences only, not causes.

## Phase 6 (delivered 2026-12-02)
- Branch `feat/coffee-intelligence`: backend `app/intelligence/` (read-only, no migration; head stays `f8a3c6e2d915`), frontend Intelligence destination (7 subviews) + contextual strips, ADR-9, `docs/atlas-readiness.md`, `docs/qa/intelligence-acceptance.mjs`.
- Verified: pytest 1095 (19 new known-result tests), pip check, compileall, alembic up/down/up + `alembic check`, FK/integrity clean, 40 triggers, lint, tsc, vitest 33, build. Browser: Intelligence 31/31 (desktop+mobile, light+dark, filters, evidence links, update-after-mutation, error/empty states, blind protection); Phase 4 script 23/23 and Phase 5 script 27/27 re-run unchanged (6A: no regression defects).
- Defects found during acceptance and fixed: SQLite booleans read as ints (`would_repeat`/`would_return` undercounted), figure tile order, table row-header casing, chart table captions.

## Known limitations (Phase 6)
- Analytics are computed per request from all records (fine for a personal collection; no caching). Range filters apply to Overview, Taste DNA, Brewing, Spending, Inventory trends and Exploration; Recommendations and stock status describe the present.
- Free-text attributes (country, process, variety, roast level) group by case/space-insensitive text, not a controlled vocabulary: "Washed" and "Fully washed" are different groups.
- Depletion estimates need 3+ consumption events over 14+ days; recommendations cannot weigh water, grinder calibration or mood.
- Personal database remains at an older revision; upgrading it is an owner task (docs/development.md).

## Next step
Owner review of Phase 7A and its preview. Then the owner decides on the alpha upgrade (`docs/deployment.md`, "Phase 7A identity and the alpha") and on Phase 7B.
