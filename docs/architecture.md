# Architecture

## Approved constraints
- Single-user modular monolith: one FastAPI process, one SQLite database on persistent storage, React SPA.
- Synchronous SQLAlchemy 2.x; Alembic migrations for every schema change.
- Configuration from environment variables; `/health` for liveness/readiness.
- Target deployment: Atlas v0.2.1 (later phase). No microservices, Kubernetes, Redis or distributed databases.

## Current state (Phase 2 — database foundation)
- `backend/app/main.py`: `GET /health` (liveness), `GET /health/ready` (database connectivity), `GET /api/v1`, FastAPI `/docs`.
- `backend/app/core/config.py`: environment-based settings. `backend/app/db/`: declarative `Base`, lazy engine/session wiring, `get_db` dependency.
- `backend/alembic/`: migration environment and an empty baseline revision. No product models or tables yet.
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
