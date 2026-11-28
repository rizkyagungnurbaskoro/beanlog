---
name: beanlog-system-design
description: "BeanLog architecture boundaries and technical decision rules. Use when deciding module structure, data flow between FastAPI and the React SPA, persistence strategy, or when a change crosses backend/frontend/platform boundaries."
---

# BeanLog System Design

## Fixed constraints (approved)
- Single-user personal app; **modular monolith**. No microservices, Kubernetes, Redis, queues or distributed DBs.
- Backend: Python 3.10+, FastAPI, synchronous SQLAlchemy 2.x, Alembic migrations, Pydantic settings from environment.
- Storage: SQLite on a persistent volume (path from env, never hard-coded).
- Frontend: React 19 + TypeScript + Vite SPA. No Next.js, no SSR/RSC.
- Deployment target: Atlas v0.2.1 (later phase). Design must stay container-friendly: one process, config via env, `/health` endpoint.

## Module boundaries (proposed for Phase 2+)
`backend/app/` → `api/` (routers, HTTP only) · `domain/` or per-feature packages (logic) · `db/` (session, models) · `core/` (config). Routers never hold business logic; models never import routers.

## Decision rules
1. Prefer the simplest design that satisfies current approved requirements.
2. New dependency, new process, new storage engine or public API shape change → write a short ADR in `docs/architecture.md` and get owner approval.
3. API versioned under `/api/v1`. Breaking changes need a new version or explicit approval.
4. Mark undecided items **Proposed** in docs; never present them as final.

## Output when consulted
Recommendation, alternatives rejected (one line each), consequences, files affected, owner decisions needed.
