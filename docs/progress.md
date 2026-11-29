# Progress

**Phase:** 3C — Bags, inventory ledger and freshness (implemented on branch; awaiting owner review and commit approval)
**Branch:** `feat/coffee-inventory` (uncommitted, created from `main` @ `7f25b8d`)

## Completed
- Phases 1, 2 and 3B merged into `main` (`5826c69`, `d7018f9`, `7f25b8d`; local only, not pushed).
- Phase 3C: `coffee_bag`, `inventory_event`, `idempotency_key`; migration `c7e25b94d1a3` with 9 integrity triggers and partial indexes; `write_transaction` (BEGIN IMMEDIATE) with `database_busy` 503 mapping; persistent required idempotency keys; bag/ledger REST API (create, list, PATCH, open, consumption, discard, adjustment, correction, finish, reopen, cancel, events); exact money (decimal string in, integer minor units); freshness derived values; `BEANLOG_TIMEZONE`; additive coffee stock fields and `in_stock` filter; coffee deletion blocked by bags.
- ADR-4 and the approved inventory policies are recorded in `docs/architecture.md`.

## Decisions (see ADR-4)
- Six event types, no finish event; stock = `SUM(delta_mg)`; 50 kg bounds; permanent cancellation; no pruning of idempotency records; ISO 4217 exponents (IDR = 2); `opened_on` cannot be cleared once set.
- Phase 4 must add a permanent business-level UNIQUE link between a brew session and its inventory deduction; HTTP idempotency alone does not give exactly-once consumption.

## Verified (2026-11-29/30)
`pytest` 972 passed (run twice) · `pip check` ✓ · compile ✓ · Alembic on temp DBs: head → library → baseline → base → head, revisions asserted, representative-data downgrade tested · schema parity/drift + required trigger/index checks ✓ · lint ✓ · build ✓ · manifests unchanged. Mutation checks: each critical safeguard (triggers, write lock, idempotency, stock/finish/correction/cancel rules, money exponent, zero rest days, opened_on rule, reason rules) fails a test when removed. Independent reviewer: no blocking findings; the two should-fix bugs (cancelled bag reported as opened; opened_on clearable) and nits fixed. Batch 1 found INSERT OR REPLACE could rewrite events; closed with insert guards on both tables.

## Known issues
- `backend/.env.example` still needs `BEANLOG_TIMEZONE` (blocked by the `.env.*` deny rule; see report for the exact lines).
- Future rebuilds of `coffee_bag` / `inventory_event` need the SQLite 12-step procedure; `env.py` has no foreign-key-off machinery yet.
- A raw connection can still drop triggers or edit the file (out of scope for a local single-user DB).
- `service.py` files are large; split only if responsibilities blur.
- Search/case-insensitivity is ASCII-only. `requirements.txt` cleanup and the over-broad `.env.*` deny rule remain deferred.
- Placeholder frontend page not inspected in a browser.

## Pending approvals
1. Commit of Phase 3C. 2. Visual direction (before the Coffee Library UI).

## Next step
After 3C is committed and merged: 3D coffee photography (see "ADR-3 deferred requirements" in `docs/architecture.md`).
