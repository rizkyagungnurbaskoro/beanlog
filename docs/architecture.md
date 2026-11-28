# Architecture

## Approved constraints
- Single-user modular monolith: one FastAPI process, one SQLite database on persistent storage, React SPA.
- Synchronous SQLAlchemy 2.x; Alembic migrations for every schema change.
- Configuration from environment variables; `/health` for liveness/readiness.
- Target deployment: Atlas v0.2.1 (later phase). No microservices, Kubernetes, Redis or distributed databases.

## Current state (v0.1 bootstrap)
- `backend/app/main.py`: `GET /health`, `GET /api/v1`, FastAPI `/docs`.
- `frontend/`: Vite + React placeholder page.
- No database, models or migrations yet.

## Proposed (not approved)
- Backend layout: `app/core` (config), `app/db` (engine/session), `app/<feature>/` (router, schemas, service, models), `alembic/`.
- Frontend layout: `src/api/` (typed fetch), `src/features/<feature>/`, `src/components/`.
- Serving: SPA built by Vite and served as static files by FastAPI in a single container (decide in platform phase).
- Config names: `BEANLOG_DATABASE_URL`, `BEANLOG_ENV`.

## Decision records
| # | Date | Decision | Status |
|---|---|---|---|
| 1 | 2026-11-28 | Modular monolith, SQLite, sync SQLAlchemy, React+Vite SPA | Approved |
