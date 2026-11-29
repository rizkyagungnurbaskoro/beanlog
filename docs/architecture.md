# Architecture

## Approved constraints
- Single-user modular monolith: one FastAPI process, one SQLite database on persistent storage, React SPA.
- Synchronous SQLAlchemy 2.x; Alembic migrations for every schema change.
- Configuration from environment variables; `/health` for liveness/readiness.
- Target deployment: Atlas v0.2.1 (later phase). No microservices, Kubernetes, Redis or distributed databases.

## Current state (Phase 3C — bags and inventory ledger; Phase 3B catalog and Phase 2 foundation below)
- `backend/app/main.py`: `GET /health` (liveness), `GET /health/ready` (database connectivity), `GET /api/v1`, FastAPI `/docs`.
- `backend/app/core/config.py`: environment-based settings. `backend/app/db/`: declarative `Base`, lazy engine/session wiring, `get_db` dependency.
- `backend/alembic/`: migration environment, the empty baseline revision `3f9c2a7b1d40` and the Phase 3B catalog revision `a41d7e9c5b82`.
- Product tables currently: `roaster`, `coffee`, `coffee_tasting_note` (see "Coffee catalog"). No bags, inventory, photos or brewing yet.
- `frontend/`: Vite + React placeholder page.

### Configuration (`BEANLOG_` prefix)
| Variable | Default | Notes |
|---|---|---|
| `BEANLOG_ENV` | `development` | `development`, `test` or `production` |
| `BEANLOG_DATA_DIR` | `<backend>/data` (independent of CWD) | Default dir is auto-created. An explicit value must be an absolute, existing, writable directory or startup fails with a `ConfigError`. |
| `BEANLOG_TIMEZONE` | `UTC` | IANA name (e.g. `Asia/Jakarta`, `Asia/Kuala_Lumpur`, `UTC`) defining "today" for freshness and date validation; validated with stdlib `zoneinfo` (invalid name fails settings load). Containers need the OS tzdata package (a system package, not a Python dependency). Stored timestamps stay UTC. |
| `BEANLOG_DATABASE_URL` | `sqlite:///<DATA_DIR>/beanlog.db` | Wins over `DATA_DIR`. Parsed with SQLAlchemy `make_url`; only `sqlite` (pysqlite) with an absolute file path is accepted. |

Precedence: real environment variables > `backend/.env` > defaults. `.env.example` documents the names.

### Database and sessions
- Synchronous SQLAlchemy 2.x. Engine and session factory are created lazily on first use (nothing at import time), once, under a lock (sync endpoints run in a thread pool).
- `PRAGMA foreign_keys=ON` on every connection; `check_same_thread=False`; 5 s busy timeout; default pool. WAL is not enabled (see ADR-2).
- `get_db()` yields a request-scoped session and always closes it. It never commits: services commit explicitly. `Session.close()` rolls back uncommitted work and releases the connection, so no explicit rollback is needed.
- No `create_all`; the schema changes only through Alembic.

### Readiness
`/health/ready` runs `SELECT 1`: 200 `{"status":"ok","database":"ok"}` or a sanitized 503 `{"status":"unavailable","database":"error"}` (details only in server logs). It verifies connectivity, **not** that migrations are applied.

### Coffee catalog (Phase 3B)
Package `backend/app/library/` (`models`, `schemas`, `service`, `router`); shared helpers in `app/core/errors.py`, `app/core/clock.py`, `app/db/types.py` (`UTCDateTime`: aware UTC in Python, naive UTC in SQLite). Migration `a41d7e9c5b82` (after baseline `3f9c2a7b1d40`).

```
roaster 0..1──n coffee 1──n coffee_tasting_note
```
| Table | Notes |
|---|---|
| `roaster` | `name` required; country, city, website (http/https only), notes; `is_favorite`; `archived_at` |
| `coffee` | `name` required; `roaster_id` **nullable** (FK RESTRICT); provenance (country, region, farm, producer, cooperative, lot, variety, process, process_detail, altitude min/max in metres, harvest_year, harvest_note) all optional free text/ints; `roast_level` (as stated by roaster); `is_blend` + `blend_description` (components table deferred); `roaster_description` (original text, kept whole); `personal_notes`; `default_rest_days`; `enjoyment_rating` 1–10 (personal enjoyment, **not** a cupping or sensory score); `repurchase` yes/maybe/no; `is_favorite`; `wishlisted_at`/`wishlist_note`; `archived_at` |
| `coffee_tasting_note` | **Roaster-provided** flavour descriptors: `coffee_id` (CASCADE), `note`, `position`, UNIQUE(coffee_id, position) |

- **Coffee vs bag:** a Coffee is an offering/identifiable lot; purchased bags (Phase 3C) are separate rows. Different roast dates do not need new Coffee rows; a different known harvest or lot may.
- **Wishlist** is a state on Coffee (`wishlisted_at`), independent of archive and of owned bags. `wishlist_note` requires a wishlisted coffee. Buying a bag will not clear the wishlist automatically (3C: explicit flag or UI prompt).
- **Archive** is separate from inventory. Archived roasters/coffees stay editable and restorable. Archiving a roaster does not archive its coffees; new coffees cannot be put under an archived roaster (409).
- **Deletion:** roaster delete is blocked while any coffee (archived included) references it; coffee delete cascades its tasting notes (3C bags will block it).
- **Identifiers:** `roaster`, `coffee` and `coffee_tasting_note` use SQLite `AUTOINCREMENT`, so an id deleted from the top of the table is never handed to a new row (ids are externally referenced). Unchanged tasting notes keep their id across reorder and normalization. AUTOINCREMENT does **not** replace historical snapshots: future brewing and sensory records must still store the descriptor/coffee values they used rather than relying on an id alone. Because SQLite renders the key inline (`INTEGER PRIMARY KEY AUTOINCREMENT`), the primary-key constraints are unnamed in DDL.
- **Blank and invisible text:** the API rejects names, and drops tasting notes, made only of control, format (zero-width space/joiners, direction marks, BOM), separator, surrogate or unassigned characters; optional text fields made only of them become null. Text that merely contains such characters (e.g. a ZWNJ inside a Persian word) is stored as submitted: nothing is stripped from meaningful international text. The database CHECK is a narrower backstop: SQLite `trim()` strips only spaces, so the CHECK also trims tab, newline and other ASCII whitespace, NEL, NBSP, Ogham space, U+2000–U+200F, line/paragraph separators, narrow NBSP, U+205F, U+2060, ideographic space and BOM (no custom SQLite functions). Other invisible code points (for example soft hyphen U+00AD, Braille blank U+2800, Hangul filler U+3164) are not caught by the CHECK; the API rejects those in Cf/Zs/Zl/Zp/Cc categories but U+2800/U+3164 (letters/symbols) remain accepted by both.
- **Integrity:** CHECK constraints also assert SQLite storage classes (`typeof(...)`) because SQLite typing is flexible (e.g. 5.5 would otherwise pass an integer range check).
- **Tasting notes** are normalized (trim, collapse whitespace, case-insensitive de-duplication keeping the first spelling and order; ≤100 chars, ≤30 per coffee). Updates reconcile by normalized text so unchanged notes keep their `id`, in one transaction (delete removed → shift kept positions → final positions), so UNIQUE(coffee_id, position) is never violated mid-write.
- **Future records must not depend on live note text.** Brewing and tasting records that reference roaster descriptors (flavour targets, observations) must store the descriptor value they used; later edits to a coffee's roaster notes must not rewrite history.
- **Distinct concepts, never merged:** roaster-provided notes (here) · personally observed notes (Phase 5) · desired flavour targets (Phase 4) · sensory intensity · personal enjoyment (`enjoyment_rating`).

### API (`/api/v1`)
`/roasters` and `/coffees`: `GET` (list), `POST` (201), `GET /{id}`, `PATCH /{id}`, `DELETE /{id}` (204), `POST /{id}/archive`, `POST /{id}/restore`. Favorites and wishlist are PATCH fields (`is_favorite`, `is_wishlisted`, `wishlist_note`); there is no separate wishlist resource (`GET /coffees?wishlisted=true`).
- **PATCH:** omitted = unchanged; explicit `null` clears optional fields; `null` on required fields → 422; unknown/read-only fields → 422. `tasting_notes: null` is treated as omitted (unchanged); use `[]` to remove all notes. Validation runs on the **merged** resulting state (e.g. sending only `altitude_min_m` is checked against the stored `altitude_max_m`).
- **Lists:** `limit` (1–200, default 50) / `offset` (0 to 2⁶³−1); response `{items, total, limit, offset}`; `sort` allow-list with `-` for descending (coffees: `name`, `created_at`, `updated_at`, `enjoyment_rating`, `harvest_year`; roasters: `name`, `created_at`, `updated_at`), always tie-broken by `id`; empty rating/harvest sort last. Filters: coffees `q`, `roaster_id`, `country`, `process`, `variety`, `roast_level`, `is_favorite`, `wishlisted`, `repurchase`, `min_rating`, `status=active|archived|all`; roasters `q`, `country`, `is_favorite`, `status`.
- **Search `q`:** every whitespace-separated word (≤8, ≤100 chars) must match some field; wildcards are escaped; tasting notes are matched with EXISTS so rows are never duplicated and `total` is exact.
- **Errors:** `{"detail", "code"}`; 404 `not_found`; 409 `roaster_has_coffees`, `roaster_archived`, `integrity_conflict`; 422 `validation_error` adds `errors: [{in, field, code, message}]` and never echoes submitted values. Unknown request field names are untrusted: names that are not 1–64 ASCII letters/digits/`_`/`-` (long, control characters, dots, brackets, non-ASCII, empty) are reported as the generic field `(unknown field)`. Unexpected exceptions remain 500.
- **Warnings (non-blocking)** on create/update responses: `possible_duplicate`, `harvest_year_unusual`, `altitude_unusual`.
- **Limitation:** SQLite `LIKE`/`lower()` are case-insensitive for ASCII only. Search, ASCII-name sorting, country/process filters and duplicate detection do not fold accented or non-Latin letters (`É` ≠ `é`). Accepted for now; no normalization columns or search dependencies.

### Inventory and freshness (Phase 3C, ADR-4)
Package `backend/app/inventory/` (`models`, `money`, `freshness`, `schema_checks`, `ledger`, `idempotency`, `schemas`, `service`, `router`). Migration `c7e25b94d1a3` (after `a41d7e9c5b82`).

```
coffee 1──n coffee_bag 1──n inventory_event        idempotency_key (standalone)
```
- **coffee_bag** (AUTOINCREMENT): `coffee_id` (RESTRICT, immutable), `purchased_weight_mg` (immutable, 1..50,000,000), `purchased_on`/`roast_date`/`opened_on` (calendar dates, no zone), `rest_days` (0..365, optional), `price_minor` + `currency` (both or neither), `notes`, `finished_at`, `cancelled_at`. Lifecycle is derived: `active` / `finished` / `cancelled`.
- **inventory_event** (AUTOINCREMENT, append-only): `purchase` (+, exactly one per bag, written with the bag), `consumption` (−), `discard` (−), `adjustment` (± , reason required), `correction` (± , reason required, references the corrected event), `cancellation` (− , reverses the purchase). There is **no** `finish` event. Remaining weight is always `SUM(delta_mg)`; no totals are stored.
- **Quantities:** integer milligrams everywhere; ≤ 50 kg per event, per purchase and per resulting bag balance; balance never negative.
- **Corrections:** only consumption, discard or adjustment events of the same bag can be corrected (never purchases, cancellations or corrections). Several corrections may target one event. Effective quantity = original delta + all its corrections; it may not flip the original sign (full reversal to zero is allowed) and must stay within ±50 kg. Increasing or decreasing the recorded magnitude is allowed, as long as the resulting balance stays in [0, 50 kg].
- **Finishing:** an empty bag only gets `finished_at` (no zero-weight event). A bag with stock needs an explicit disposition (`consumed`, `discarded`, `adjusted` + reason) that writes one event for the remainder, then sets `finished_at`. A finished bag always has zero stock.
- **Reopening** clears `finished_at` (the previous timestamp is not audited; the ledger does not audit metadata changes). Optional `restore_weight_mg` + reason writes a positive adjustment in the same transaction; the purchase weight is never restored automatically. Positive stock on a closed bag is otherwise impossible.
- **Opening:** `opened_on` is a recorded calendar date. `POST /bags/{id}/open` is idempotent and never re-stamps an existing date. Once set, the date can be corrected to another date but not cleared (PATCH `null` → 422 `opened_on_cannot_be_cleared`, backed by the `trg_coffee_bag_opened_sticky` trigger), because cancellation requires an unopened bag. The derived `opening_state` is `opened` (date recorded), `opened_date_unknown` (no date but consumption or discard events exist) or `unopened`; positive adjustments and cancellations do not imply opening.
- **Reasons:** optional on consumption, discard and finish-with-disposition; required on adjustments, corrections, `adjusted` dispositions and restoring stock on reopen. A reason on an operation that writes no event (finishing an empty bag, reopening without restore) is rejected with 422 `reason_not_applicable`, never silently dropped.
- **Cancellation** is permanent and only allowed for an active, unopened bag with only its purchase event. It atomically writes the reversing event and sets `cancelled_at`; the bag stays as history, becomes read-only and is excluded from active stock and any future spending. A mistaken cancellation is fixed by creating a new bag.
- **Deletion:** bags and events are never deleted; a coffee with any bag (even finished or cancelled) cannot be deleted (409 `coffee_has_bags`).
- **Database-enforced vs service-enforced.** Database (CHECKs, partial unique index, triggers; stable abort tokens): integer typing, per-type signs, bounds, reasons, one purchase per bag and purchase = bag weight, purchase before other events, no events on closed bags, non-negative and ≤ 50 kg balance, correction target/sign/bounds, event immutability, undeletable bags, immutable `coffee_id`/`purchased_weight_mg`, closing requires zero balance, irreversible and read-only cancelled bags, date validity. Service (inside one write transaction): "every bag has its purchase event" (SQLite has no deferred triggers), disposition rules, cancellation eligibility, idempotency, wishlist clearing, archived-coffee rule, all domain errors. Services check first so ordinary conflicts return clean 409s; a trigger firing means a bug and surfaces as a sanitized, logged 500.
- **REPLACE bypass closed.** SQLite's `INSERT OR REPLACE` deletes a conflicting row without firing DELETE triggers (unless `recursive_triggers` is on). The BEFORE INSERT triggers on `inventory_event` and `coffee_bag` therefore reject any insert whose `id` already exists, so neither an event nor a bag can be rewritten that way, even from a raw connection. App code never emits REPLACE. Limit: a raw connection can still `DROP TRIGGER`, drop tables or edit the file; these are out of scope for a single-user local database.
- **Transactions.** Every ledger-changing use case runs in `write_transaction(db)`: raw `BEGIN IMMEDIATE` as the first statement, before any read of the balance. Ledger functions call `require_write(db)`, only flush and never commit, so a future BrewSession can call them inside its own transaction. Ordinary reads and non-ledger writes are unchanged (no WAL; the 5 s busy timeout stays). Lock contention (`database is locked`, and only that) maps to **503 `database_busy`** with `Retry-After: 1`; unrelated `OperationalError`s are not mapped.
- **Idempotency.** `Idempotency-Key` (8–64 chars `[A-Za-z0-9_-]`) is required on bag creation and every ledger-changing POST (consumption, discard, adjustment, correction, finish, reopen, cancel). The key lookup, the mutation and the stored response share one transaction. Same key + same operation and payload fingerprint → the original status and body with `Idempotency-Replayed: true` (the body may be stale relative to the bag's current state); different operation/payload → 422 `idempotency_key_mismatch`; failed or rolled-back operations store nothing. Concurrent duplicates serialize on the lock and run once. Records are retained indefinitely (no pruning in this phase). `open` and `PATCH` are naturally idempotent (opening never re-stamps an existing date) and need no key. **HTTP idempotency does not guarantee exactly-once brewing consumption:** Phase 4 must add a business-level, permanently enforced UNIQUE link between a brew session and its inventory event (additive `brew_consumption`), created in the same transaction as the brew.
- **Freshness (calculated, never stored):** `days_since_roast`, `effective_rest_days` (bag `rest_days`, else `coffee.default_rest_days`; `0` is a valid explicit preference), `rest_source`, `ready_from`, `rest_period_reached`. Unknown roast date or unknown preference → unknown (null) values. These describe the owner's own resting preference, not universal expiry or optimal windows, and resting never blocks opening or consuming. "Today" is the calendar date in `BEANLOG_TIMEZONE`; dates more than one day ahead are rejected (timezone slack). Soft warnings: roast after purchase, roast more than a year before purchase, opened before purchase.
- **Money:** request `price` is an exact decimal **string** plus `currency` (both or neither); stored as integer minor units. Fixed currency table (ISO 4217 exponents): 2 — USD EUR GBP MYR IDR SGD THB AUD CAD NZD CHF CNY HKD TWD INR PHP AED SAR; 0 — JPY KRW VND; 3 — KWD BHD OMR JOD TND. IDR uses exponent 2 per ISO (a future UI may hide `.00`). Maximum 10¹³ minor units. Amounts must match the currency's exponent exactly: JPY `"1000"` is accepted, `"1000.00"` is rejected. No floats, no conversion, no spending analytics.
- **Catalog integration (additive):** coffee responses gain `active_bag_count` (lifecycle-active bags, even with zero stock) and `remaining_weight_mg` (sum over those bags); `GET /coffees?in_stock=true` means remaining weight > 0. Creating a bag under an archived coffee → 409 `coffee_archived`. A purchase clears the wishlist only when the request sets `clear_wishlist` (same transaction).
- **Migration notes:** downgrading past `c7e25b94d1a3` **destroys all inventory data** (bags, events, idempotency records). Alembic autogenerate does not manage SQLite triggers or partial-index predicates; `app.inventory.schema_checks` lists the required triggers/indexes and tests assert them against the migrated schema.
- **Future table rebuilds (required procedure).** A batch/rebuild of `coffee_bag` or `inventory_event` fails or silently drops the triggers. Any such migration must use SQLite's 12-step procedure: `PRAGMA foreign_keys=OFF` outside the transaction, drop the triggers, rebuild, recreate every trigger and index, `PRAGMA foreign_key_check`, restore foreign keys. `alembic/env.py` has no generic foreign-key-disabling machinery yet (built when first needed); the trigger tests fail loudly if a rebuild loses them.

### Atlas persistence (future)
Mount the persistent volume and set `BEANLOG_DATA_DIR` to its absolute path. The existence check does not prove the path is a real mounted volume: an unmounted path may be ephemeral container storage. Mount verification, WAL and migrate-on-deploy are deferred to the platform phase.

## Proposed (not approved)
- Backend layout: `app/core` (config), `app/db` (engine/session), `app/<feature>/` (router, schemas, service, models), `alembic/`.
- Frontend layout: `src/api/` (typed fetch), `src/features/<feature>/`, `src/components/`.
- Serving: SPA built by Vite and served as static files by FastAPI in a single container (decide in platform phase).

## Decision records
| # | Date | Decision | Status |
|---|---|---|---|
| 1 | 2026-11-28 | Modular monolith, SQLite, sync SQLAlchemy, React+Vite SPA | Approved |
| 2 | 2026-11-28 | SQLite file under `BEANLOG_DATA_DIR` (override: `BEANLOG_DATABASE_URL`); FK enforcement, no WAL; sessions never auto-commit; Alembic reads the same settings; empty baseline revision; `/health/ready` | Approved (owner, Phase 2) |
| 3 | 2026-11-29 | Coffee catalog: Roaster / Coffee / CoffeeTastingNote; provenance columns + free-text blend description; wishlist and archive as states on Coffee; nullable `roaster_id`; integer milligrams for inventory weights (3C); `enjoyment_rating` 1–10; no uniqueness on names (duplicate warnings); named collections deferred; limit/offset pagination; typeof-aware CHECKs; AUTOINCREMENT on all three catalog tables | Approved (owner, Phase 3A/3B) |
| 4 | 2026-11-29 | Inventory ledger: append-only integer-mg events (no `finish` event), `SUM(delta_mg)` as the only stock, bags never deleted, permanent cancellation, correction/finish/reopen rules, 50 kg bounds, DB triggers as backstop, `BEGIN IMMEDIATE` write transactions opened only by the outermost use case, persistent required idempotency keys (no pruning), `BEANLOG_TIMEZONE`, ISO 4217 money table, additive coffee stock fields | Approved (owner, Phase 3C) |

### ADR-3 deferred requirements (Phase 3D photos)
- **3D:** generated storage keys, bounded streaming uploads, JPEG/PNG/WebP only, 10 MB per file, 10 photos per coffee, no image-processing dependency. Validate bag/coffee ownership; prevent path traversal and unsafe serving (`nosniff`). Signature checks do not prove an image is fully valid; HEIC and EXIF removal are not assumed (document metadata/privacy limits); explicit cleanup and orphan detection; storage under the data directory; coordinated DB + photo backups need a consistent snapshot or paused writes.
