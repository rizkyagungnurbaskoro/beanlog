# Progress

**Atlas private alpha (2026-12-09):** BeanLog is packaged (multi-stage non-root image, SPA served by FastAPI, schema-aware readiness, explicit `BEANLOG_MIGRATE=1` gate, stopped-app backup/restore) and deployed through Atlas at `http://beanlog.localhost:8080` (localhost only, fictional data only). Details, procedures and residual risks: `docs/deployment.md`. Browser acceptance script: `docs/qa/alpha-ui-acceptance.mjs`; API acceptance: `scripts/alpha_acceptance.py`. Phase 7 has not begun.

**Mission:** Autonomous Phase 6 Coffee Intelligence (owner brief 2026-12-02, from `main@20b44e2`). Local commits and `--no-ff` merges are authorized; never push. Do not begin Phase 7 or Atlas deployment.
**Current milestone:** Phase 6 delivered and merged to `main`; isolated preview on 127.0.0.1:5174 / 8001 for owner review.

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
Owner review of Phase 6 and the preview. Then Phase 7 (platform / private Atlas alpha) per `docs/atlas-readiness.md`; do not begin without owner go-ahead.
