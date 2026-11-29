# Progress

**Phase:** 3B — Coffee catalog API (implemented on branch; awaiting owner review and commit approval)
**Branch:** `feat/coffee-catalog` (uncommitted, created from `main` @ `d7018f9`)

## Completed
- Phase 1 bootstrap and Phase 2 database foundation merged into `main` (`5826c69`, `d7018f9`; local only, not pushed).
- Phase 3B: `roaster`, `coffee`, `coffee_tasting_note` models; migration `a41d7e9c5b82`; roaster and coffee REST API (CRUD, archive/restore, favorites, wishlist, rating/repurchase, search, filters, sorting, pagination); normalized errors; stable-id tasting-note reconciliation.
- ADR-3 and the approved domain decisions are recorded in `docs/architecture.md`.

## Decisions (see ADR-3)
- Wishlist and archive are states on Coffee; roaster is optional; provenance as columns with a free-text blend description; integer milligrams for inventory (3C); enjoyment rating 1–10; duplicate warnings instead of uniqueness; named collections and shipping cost deferred.
- Accepted limitation: SQLite search and case-insensitive matching are ASCII-only.

## Verified (2026-11-29)
`pytest` 427 passed (run twice) · `pip check` ✓ · compile ✓ · Alembic on temp DBs: head → baseline → base → head, revisions asserted · `/health`, `/health/ready`, `/api/v1`, `/docs` unchanged · lint ✓ · build ✓ · manifests unchanged. Reviewer: no blocking findings; should-fix items (offset overflow 500, stale docs) fixed. Final hardening: AUTOINCREMENT on all catalog tables, sanitized unknown-field names, invisible-only names/notes rejected (API) with a stronger DB CHECK; each regression test fails when its fix is removed.

## Known issues
- `service.py` is ~500 lines; split roasters/coffees/tasting notes if it grows further.
- Remaining differences: the DB blank-text CHECK covers a fixed character list; the API rule is broader (see architecture.md). Braille blank / Hangul filler are accepted by both.
- `requirements.txt` cleanup and the over-broad `.env.*` deny rule are deferred maintenance.
- Placeholder frontend page not inspected in a browser.

## Pending approvals
1. Commit of Phase 3B. 2. Visual direction (before the Coffee Library UI).

## Next step
After 3B is committed and merged: 3C purchased bags and inventory ledger. First settle the ledger-vs-deletion policy (docs/architecture.md, "ADR-3 deferred requirements").
