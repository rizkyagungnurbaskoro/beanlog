# Progress

**Mission:** autonomous delivery of the first BeanLog Coffee Library product preview (owner brief, 2026-11-29): 3C merge → 3D photos → 3E design → 3F frontend → 3G integration → local launch. Local commits and `--no-ff` merges are authorized; never push.
**Current milestone:** 3G complete — product preview running locally for owner review. Phase 4 not started.

## Completed
- Phases 1, 2, 3B merged (`5826c69`, `d7018f9`, `7f25b8d`). 3C merged as `fa50a01`. 3D photos merged as `2ce6689` (migration head `e3a9d7c41f58`).
- 3E design direction decided and documented (`docs/design/directions.md`, `design-system.md`): Modern Coffee Archive lead, editorial prose, precision ledger.
- 3E–3G merged to `main` as `5cfdf13` (`feat/coffee-library-ui`: `6463a67`, `8429293`). 3F frontend: Overview, Library (grid/list, search, filters, sort, pagination, archive), coffee detail/edit/registration, Inventory + bag ledger (all ledger operations), Roasters, Wishlist, Search, Photos. Backend additions: `/inventory/summary`, `/coffees/facets`, bag coffee `roaster_name`/`country`/`primary_photo_id` (ADR-6).
- 3G: opt-in isolated preview data (`app/devtools/preview.py`, `scripts/preview.sh`) and real-browser journey verification.

## Verified (2026-11-29)
- Backend `pytest` 1003 passed (972 baseline + 23 photos + 4 summary/facets + 4 preview seed); `pip check` ✓; compile ✓.
- Frontend: lint ✓, `tsc -b` ✓, vitest 15 passed, production build ✓.
- Browser (Playwright + system Chrome, isolated throwaway DB): 55/55 checks — 14 routes × desktop 1440 and mobile 390 (no overflow, no broken images, labelled controls), dark mode, 17 journeys incl. lost-response retry with one idempotency key and one recorded event.
- Independent reviews: 3D (3 should-fix, fixed) and 3F (4 should-fix: proxy 5xx as unknown outcome, registration duplicate-on-retry, key rotation after mismatch, comma input — all fixed with tests).
- Preview launch: `scripts/preview.sh` start/stop/start cycle verified; health and proxy checked.

## Decisions
- ADR-5 photos (raw-body upload), ADR-6 frontend stack. Low-stock threshold 25 % is **Proposed**.
- Preview frontend is a production build served by `vite preview` (Vite 8 allows one dev server per project).

## Known issues / deferred
- Owner's own dev servers occupy 8000/5173, so the preview runs on 8001/5174 (`BEANLOG_PREVIEW_*_PORT`).
- `.claude/rules/design.md` and the `beanlog-design-language` skill still say "no direction approved" (edit was not permitted in-session; update by hand).
- `backend/.env.example` unverifiable (`.env.*` deny rule).
- Photos: no thumbnails (originals scaled in the browser), EXIF kept, header-only validation; no HEIC.
- Ledger timestamps are server time of entry (no back-dating of `occurred_at` in the UI).
- No frontend component tests beyond unit logic; browser journeys live in a scratch script, not CI.
- Search/case-insensitivity ASCII-only.

## Next step
Owner review of the preview. Phase 4 (brewing) only after approval.
