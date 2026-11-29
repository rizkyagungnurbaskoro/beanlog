# Architecture

## Approved constraints
- Single-user modular monolith: one FastAPI process, one SQLite database on persistent storage, React SPA.
- Synchronous SQLAlchemy 2.x; Alembic migrations for every schema change.
- Configuration from environment variables; `/health` for liveness/readiness.
- Target deployment: Atlas v0.2.1 (later phase). No microservices, Kubernetes, Redis or distributed databases.

## Current state (Phase 3B — coffee catalog; Phase 2 foundation below)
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

### ADR-3 deferred requirements (Phase 3C inventory, 3D photos)
- **3C:** resolve the immutable-ledger vs bag-deletion contradiction before implementing (recommended: no hard delete once any ledger event exists; correct a mistaken purchase with a compensating event or archive). Specify event sign constraints, exactly one initial purchase per bag, corrections limited to the same bag, non-negative remaining weight, finished-bag reopening, duplicate-request handling, future exactly-once brew deductions. `BEGIN IMMEDIATE` only for ledger-writing transactions (short, existing busy timeout, clean lock-contention errors). Triggers and application policy must agree; later batch migrations must preserve and verify the triggers. Weights in integer milligrams (UI shows grams).
- **3D:** generated storage keys, bounded streaming uploads, JPEG/PNG/WebP only, 10 MB per file, 10 photos per coffee, no image-processing dependency. Validate bag/coffee ownership; prevent path traversal and unsafe serving (`nosniff`). Signature checks do not prove an image is fully valid; HEIC and EXIF removal are not assumed (document metadata/privacy limits); explicit cleanup and orphan detection; storage under the data directory; coordinated DB + photo backups need a consistent snapshot or paused writes.
