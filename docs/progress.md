# Progress

## Current state (refreshed 2026-12-21, Phase 8A closed-beta release candidate)
Authoritative record: `docs/beta-readiness.md` (checkpoints 1-4 and 5a in this checkout). Cross-agent rules, decisions and the task queue:
`docs/agent-handover.md`. The Phase 7E and earlier sections below are history.
- **Code:** local `main` at `5b2ed41`. Per checkpoint 5a the candidate head moved from `41473b6` to `756500a`; `main` adds a frontend dev-tooling
  advisory patch (commit `5b2ed41`). Nothing is pushed, tagged, released or deployed.
- **Closed since Phase 7E:** DB-3/DB-4 (identity-secret privilege separation, forced RLS) and cross-workspace purge authorization (checkpoint 4); they are
  no longer launch blockers. Recovery tokens, bound invites and account export/deletion (checkpoint 2), photo metadata stripping and body caps (checkpoint 1).
- **Open, owner-only** (checkpoint 3, "Open, by severity"): server, domain/DNS and ACME, backup target and age key, reboot and port-scan acceptance, Apple
  membership and App Store Connect, public beta hostname, privacy-notice URL; and every merge, push and tag.
- **Open, engineering:** DB-5 remains partial (checkpoint 4); amd64 images are unexercised and PostgreSQL 15 is not among the recorded runs (checkpoints 3
  and 4); the Linux rehearsal was not rerun for checkpoint 5a (checkpoint 5a).
- **Last recorded gates in this ledger:** full PostgreSQL 16 tier 1537 passed / 270 skipped on `8f37052` and a targeted PostgreSQL 18 run of 275 tests
  (checkpoint 4). The SQLite and PostgreSQL 16 totals of checkpoint 3 (1461 and 1448 passed) are older.
- **Uncommitted, 2026-12-21:** `python -m app.ops.sync_compact` sets `lock_timeout` and `statement_timeout` on PostgreSQL (defaults from
  `BEANLOG_DB_LOCK_TIMEOUT_MS` / `BEANLOG_DB_STATEMENT_TIMEOUT_MS`; flags `--lock-timeout-ms`, `--statement-timeout-ms`, accepted range 100-600000 ms
  as in the settings). They bound each statement and each lock wait, not total runtime or connection setup. A timeout exits 2; the run is one
  transaction. Evidence: SQLite `tests/test_sync_ops.py` 16 passed / 1 skipped and the full SQLite suite 1483 passed / 337 skipped (run 2026-12-21); an owner-run PostgreSQL 18 pass of
  `tests/test_sync_ops.py` (7 passed, 1 skipped; inferred from counts, not a `-v` run); an independent review run on PostgreSQL 16 (beanlog-15) passed the
  lock test and the mutation check failed as expected. **Not covered:** PostgreSQL 18 under review, a purge of an earlier workspace being rolled back by a
  later workspace's timeout, and the full PostgreSQL tier.

**Phase 7E (connected private alpha, owner brief 2026-12-10/11): engineering done; private connectivity, physical iPhone and personal-data migration are prepared and waiting for owner approval.** Branch `feat/phase-7e-connected-alpha` from `main@9811abd` (not merged, not pushed). Operator guide: `docs/connected-alpha.md`.
- **Authenticated Core deployed** as Atlas app `beanlog-core`: image `beanlog:0.2.0-d2e8a95`, new volume `beanlog-core-data`, SQLite at `d6a3f8c1e592`, `127.0.0.1:8012` only, registration closed, migration mode off, non-root, operator-created synthetic test account (`~/.config/beanlog-core/test-account.env`). The Phase 6 alpha and `beanlog-alpha-data` were not touched.
- **Mobile 1-5 ratings** sync as `rating_5` (never converted to the 1-10 enjoyment); paired migrations `d6a3f8c1e592` / `9e4b7a2d6c15`; `features` in sync meta; 410 `reason`; desktop shows stars read-only (`docs/sync.md` section 10).
- **Restore evidence and reconciliation** live on the phone (Brew Bench `docs/beanlog-integration.md` section 12); verified with a real backup, restore and resend (250 g -> 230 g, one brew, one event).
- **Entrypoint** no longer trusts `X-Forwarded-*` unless `BEANLOG_FORWARDED_ALLOW_IPS` lists IPs/CIDRs (>= /24); `deploy/core-redeploy-check.sh` guards against redeploying a spec with a stale volume after a restore.
- **Migration tool** `scripts/bb_migration.py` (inspect, dry-run, guarded commit, verify), rehearsed on the synthetic fixture only.
- Independent reviews (two reviewers, opus): no Critical. Material findings fixed (stars wiped after restore/feed, interrupted bootstrap skipping the restore check, newer review text undone by a restore, deleted brews flagged, resend of missing references, stale-volume redeploy, CIDR validation) with regression tests whose mutations fail; remaining items are listed in `docs/connected-alpha.md` section 10.
- Verified on the final code: SQLite regression 1343 passed / 244 skipped; PostgreSQL 18 1318 passed / 269 skipped; frontend lint, `tsc -b`, vitest 42, scratch build; browser on an isolated preview: Brewing 23/23, Sensory 27/27, Intelligence 31/31, Identity 15/15, Sync 12/12; Brew Bench hermetic 138 (13 skipped live/UI) and live E2E, 410, restore and UI round trip on the production image.
- Not done (by brief): Tailscale not installed, nothing installed on the iPhone, no real data read, no push, no TestFlight, Phase 7F not started.

**Phase 7D (Brew Bench native integration, owner brief 2026-12-10): implemented, reviewed, verified.**
- BeanLog side (branch `fix/phase-7d-followups`, narrowly scoped): owner decisions recorded
  (`docs/sync.md` §10); S19 migration fidelity verified explicitly (SQLite and PostgreSQL
  bootstrap after upgrade); NUL/lone surrogates refused with `422 unstorable_text` on every
  `/api` route (fixes the PostgreSQL desktop 500s), with a sweep over all desktop write
  routes; `review_brew.base` per-field compare-and-set with recoverable conflicts; importer
  roaster suggestions only (case/space folded); openapi and contract fixtures regenerated.
  Verified: SQLite regression 1328 passed / 244 skipped; PostgreSQL 18 1305 passed / 267
  skipped; frontend lint, `tsc -b`, vitest 42.
- Brew Bench side (its own repository, `docs/beanlog-integration.md`): connected mode with a
  per-workspace store, Keychain sessions with serialised rotation, durable outbox, atomic
  feed pages, 410 rebuild, explicit bag choice, reconciliation guidance, review conflicts,
  bundled engine only (96 golden cases match), previewed import. Verified against an
  isolated loopback BeanLog (synthetic accounts only): unit 112 passed, live E2E 7 + the
  orchestrated 410 (2 phases), UI round trip through the app (offline brew → relaunch →
  sync → exactly one deduction on the desktop → desktop edit visible on the phone).
- Recipe-version payload inspected: `recipe_version_id` + dose/water/temperature/grind as
  recorded; saved versions run in the phone's timer without becoming templates.
- Observed contract behaviours documented in `docs/sync.md` (whole-envelope 422, import
  provenance ids, refresh grace).
- Not done (by brief): no real data exported or imported, alpha and Atlas untouched, no
  private connectivity, no TestFlight. Phase 7E not started.

**Phase 7C (sync + historical import, ADR-12, `docs/sync.md`): implemented, reviewed, verified (2026-12-10).** Branch `feat/sync-import` from `main@566b51f`, merged locally with `--no-ff` (no push). Owner brief 2026-12-09. Phase 7D not started.
- Backend `app/sync/`: trigger-based change capture (40 triggers per backend, migrations `c4f1a2b9d3e7` / `8c2d5e7f1a30`, backfill), snapshot-consistent paged feed with opaque workspace cursors (epoch, compaction floor, 410 → bootstrap), 9 typed operations through the domain services, idempotent per workspace (five outcomes), per-field compare-and-set edits, offline brews that cannot deduct kept as `brew_observation`s with explicit resolution, Brew Bench import (dry run, atomic, idempotent, verbatim provenance, no ledger effect), declarative template registry v1 + 96 golden cases, body limits, `app.ops.sync_compact`, epoch rotation on restore. History joins the Sensory Journal (origin "Brew history") and taste intelligence (kind `history`) without rating conversion.
- Desktop: Brewing Lab → Mobile & import (mobile brews and conflict resolution, imported history with provenance, import with dry-run report).
- Contract: `docs/contracts/sync-v1/` (OpenAPI subset with operation payload schemas, JSON fixtures; drift test).
- Independent reviews (architect + reviewer): blocker (bootstrap continuation pages dropped tombstones) and material findings (whole-entity `base_rev` conflicted with stock changes → per-field compare-and-set; brews refused after validation → all refusals before any write, equipment snapshot; 500s on surrogates, oversized conflicts/import records, duplicate import ids; table-wide UPDATE grants → column-level) fixed with regression tests. Privilege separation still needed before a beta: `docs/sync.md` §9.
- Verified on the final code: SQLite regression 1312 passed / 243 skipped; PostgreSQL 18 regression 1289 passed / 266 skipped (incl. 6 real-concurrency tests); frontend lint, `tsc -b`, vitest 42, scratch build; browser on an isolated preview (8071/5271): Sync 12/12, Brewing 23/23, Sensory 27/27, Intelligence 31/31, Identity 15/15. The sensory suite's step 22 used the UTC date and failed between 00:00 and 08:00 at +08 (pre-existing); fixed to the local date.
- Known, not fixed here (pre-existing): the desktop API returns 500 on PostgreSQL for text containing NUL (sync and import refuse it). Proposed decisions awaiting the owner are listed in `docs/sync.md` (client-chosen UUIDs, per-field edits, 180-day retention, limits, bag-options endpoint, future-dated brews rejected, review last-writer-wins per field, templates not converted to recipe versions).

**Mission (2026-12-09):** Phase 7B, PostgreSQL production readiness (owner brief), on branch `feat/postgresql-readiness` from `main@09fada1`. The brief authorises verified local commits and a `--no-ff` local merge after independent review. Never push. Do not modify Atlas, Brew Bench, the alpha, or personal/preview databases. Do not begin 7C.
**Current milestone:** 7B implemented, reviewed and verified (below). Owner follow-up brief: test-performance tiers (done, below).
**Atlas private alpha (unchanged by 7A and 7B):** Phase 6 image on `http://beanlog.localhost:8080` (localhost only, SQLite, fictional data, volume `beanlog-alpha-data`). Details: `docs/deployment.md`.

## Phase 7B (PostgreSQL, ADR-11, `docs/postgresql.md`)
- PostgreSQL is a second first-class backend (psycopg 3.3.9, PostgreSQL ≥ 15), selected by URL scheme, no fallback. Own Alembic tree `alembic_postgresql/` (baseline `7b1e0c4a9d20` ≙ SQLite `9b2f6d1c7e45`).
- Roles owner / runtime / maintenance; FORCE RLS on 21 tables (transaction-local workspace, fail closed); composite FKs; 60 invariant triggers (SQLSTATE 23B01); per-workspace + identity advisory locks; 503 for busy/timeout/pool exhaustion.
- Tools: `app.ops.pg_roles`, `pg_import` (SQLite → PostgreSQL, verified, dry-run, manifest), `pg_post_restore`; `scripts/pg-dev.sh` (Colima atlas-test only), PostgreSQL mode in `scripts/preview.sh`.
- Real bugs found by running the suite on PostgreSQL and fixed: `json_each` in the journal, `price_minor` and ids bound as 32-bit (ids > 2^31 gave 500), malformed session id → 500, settings `repr` showed the database password, SQL_ASCII databases returned bytes.
- New dependency (authorised by the brief, verified): `psycopg==3.3.9`, `psycopg-binary==3.3.9` (LGPL-3.0, `docs/third-party/psycopg.md`).

## Verified (2026-12-09, final code)
- Final runs (`scripts/test.sh`): SQLite 1234 passed, 181 skipped (both with the template copy, 34 s, and with a full migration per test, 61 s); PostgreSQL 18.7: 1153 passed, 262 skipped (119 s); PostgreSQL 15.20: same (121 s); PostgreSQL 19.0 (optional check): same (117 s). Skips are exactly the backend markers: 181 `postgresql_only` on SQLite, 262 `sqlite_only` on PostgreSQL, each with a reason; no other skip.
- Frontend: lint ✓, `tsc -b` ✓, vitest 41 ✓, build ✓ (built to a scratch directory; no running preview's files replaced).
- Browser (Playwright 1.65.1 in a scratch directory + system Chrome) against an isolated PostgreSQL-backed preview (ports 8071/5271): Brewing 23/23, Sensory 27/27, Intelligence 31/31, Identity 15/15, repeated on the final code.
- Image built on the disposable daemon: preflight refuses an unmigrated database, migrates with `BEANLOG_MIGRATE=1` (owner), starts with the runtime role only, `/health/ready` ok. Removed afterwards.
- Backup round trip (pg_dump as maintenance, pg_restore as owner, `pg_post_restore`): data identical, old session 401, idempotent replay after restore. Manual record in `docs/postgresql.md` §8.
- Independent reviews (architect + reviewer, opus): no Critical/High. Material findings fixed with regression tests (64-bit ids, SET ROLE membership check, dev-tool cluster guard, import commit/cleanup, pool 503, TLS over networks, migration pairing and grant matrix tests, post-restore runtime-role check and invite expiry); documentation corrected (PgBouncer unsupported, RLS threat model, operator gaps).

## Test performance (owner brief, 2026-12-09)
Measured on the same full suites, single process, before → after: SQLite 173.5 s → 83.1 s (setup 130 → 40 s: one migrated template copied per test instead of migrating per test); PostgreSQL 18 303 s → 245 s (parity world built once per module as a template database; one sequence instead of 24). With sharding (`scripts/test.sh`, no new dependency): SQLite 35 s (4 workers), PostgreSQL 18 122 s (3 workers; 2 → 164 s, 4 → 105 s on a 2-CPU VM). Argon2 was already test-sized; not a bottleneck. Tiers: `docs/development.md` "Testing tiers". Independent review of the test infrastructure: one material finding (the runner could test the wrong PostgreSQL major after `eval` of a failed `pg-dev.sh env`) fixed and verified, plus minor hardening (collection errors fail the tier, read-only template, `.env` guards in session fixtures, stale role memberships revoked).

## Known limitations (7B)
- RLS guards against query-building mistakes, not SQL running as the runtime role (custom setting is user-settable); identity tables are outside RLS (runtime role reads password/token hashes).
- Global identity lock serialises authentication writes; lockout DoS as in 7A. Not ready for public exposure.
- PgBouncer unsupported; collation must be `C`; no PITR (RPO = dump interval).
- Atlas does not host PostgreSQL; requirements in `docs/postgresql.md` §10. Nothing was migrated: alpha, personal data and Brew Bench untouched.
- The IDR spending chart clips large y-axis labels (frontend, pre-existing, independent of the database).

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
Owner review of Phase 7B. Owner decisions: hosting PostgreSQL under Atlas (`docs/postgresql.md` §10), whether to hash-lock requirements, accepting the documented RLS/identity-table risks, and when to upgrade the alpha. Do not begin 7C without a brief.

## Phase 7E.1 (2026-12-12): personal alpha operations
- Core runs privately at the tailnet HTTPS address; Phase 6 alpha retired (stopped, volume and archival backup kept); scheduled verified backups (daily 03:00 Asia/Jakarta, 7/4/3 retention), Atlas controller and keep-awake-on-AC launchd agents; Brew Bench Dev renewal script. Operator guide: `docs/personal-alpha.md`; feedback template: `docs/personal-alpha-feedback.md`.
- Old on-device Brew Bench history abandoned by owner decision; no personal data migrated. Personal account creation and the owner-coordinated restart are owner actions.
- **Phase 7F blocker:** iOS 17 failed-save rollback (`BeanLogOutboxTests.testFailedSaveLeavesNothingBehind`, `BeanLogSyncTests.testPersistenceFailureNeitherAppliesPageNorAdvancesCursor` fail on an iOS 17.4 simulator; pass on 18.2/26.3). Deployment target stays iOS 17.0; tests are not skipped. Cause and fix, or an evidence-based minimum OS, come before feature work.
- Deferred by decision: paid Apple Developer account; GitHub push, historical attribution cleanup and a publication-readiness/security review.
