# Progress

**Mission:** Autonomous Phase 4 Brewing Lab delivery (owner brief; resumed 2026-12-02 after a crash, from checkpoint `main@40ee0a3`). Local commits and `--no-ff` merges are authorized; never push. Do not begin Phase 5.
**Current milestone:** Phase 4 Brewing Lab delivered to `main`; isolated preview on 127.0.0.1:5174 / 8001 for owner review.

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

## Phase 5 checkpoint (in progress, 2026-12-02)
- Owner authorized Phase 5 (Sensory Journal and Exploration). Branches: `fix/brewing-ledger-guard` (83a2a47 ledger guard, 0bdb295 acceptance fixes) → `feat/sensory-journal` (5450401 backend). Not yet merged.
- 5A acceptance (agent, frozen worktree at ca892f1): 23/23 scripted journeys pass; exploratory: no material defects; 3 minor fixed in 0bdb295.
- 5.1 ledger guard: migration d5c1e8f3a274 (single-use `brew_correction_grant` + triggers).
- Backend: `app/sensory/` (models, migration f8a3c6e2d915, service, journal read model, router), shared `app/photos/upload.py`. 1066 backend tests pass.
- d4d1ea8 frontend + idempotent sensory preview seed; latest commit: review fixes (opus review: no blind leaks; 2 must-fix + 6 should-fix all fixed). 1076 backend tests, 26 vitest, tsc/lint/build pass.
- E2E: `docs/qa/sensory-acceptance.mjs` 27/27 (plus keyboard/error, console and network checks); Phase 4 script still 23/23. Failures along the way were script timing, not product defects; one layout tweak (cupping table numbers).
- §36 (2026-12-02): 1076 pytest, pip check clean, compileall, alembic up→down(d5c1e8f3a274)→base→head + `alembic check` clean, FK/integrity checks clean (scratch + seeded acceptance DB), all required triggers/indexes present, tsc/lint/26 vitest/build pass, git audit: one identity, 0 trailers, no remote.
- Docs: ADR-8 in architecture.md, backup procedure + personal-DB migration note in development.md, roadmap row.
- Remaining: merge both branches into main (--no-ff, keep branches), migrate + top-up seed of the preview via scripts/preview.sh, restart on 5174/8001, §39 report.

## Next step
Merge, preview launch and final report (see checkpoint). Personal DB migration is an owner task (docs/development.md). Do not begin Phase 6.
