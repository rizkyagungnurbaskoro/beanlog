---
name: beanlog-backend-engineering
description: "BeanLog backend conventions for FastAPI, SQLAlchemy 2.x, Alembic, Pydantic and configuration. Use when writing or changing Python code, API endpoints, database models or migrations under backend/."
---

# BeanLog Backend Engineering

## Environment
- Venv: `backend/.venv` (ignored). Run tools via `backend/.venv/bin/python -m ...`.
- Deps pinned in `backend/requirements.txt`. Changing it needs owner approval.
- App entry: `backend/app/main.py` (`app = FastAPI(...)`). Run: `cd backend && .venv/bin/python -m uvicorn app.main:app --reload`.

## Conventions
- Type hints everywhere; Pydantic models for request/response schemas (`...Create`, `...Update`, `...Read`).
- Sync SQLAlchemy 2.x style: `Mapped[...]`, `mapped_column`, `select()`; session per request via dependency.
- Every schema change ships as an Alembic migration; never `create_all` in production paths. Review autogenerate output by hand.
- SQLite: enable `PRAGMA foreign_keys=ON`; store timestamps in UTC; DB path from env (`BEANLOG_DATABASE_URL`, proposed name).
- Errors: raise `HTTPException` with specific status codes at the API layer; domain code raises domain exceptions.
- Keep routers thin; one feature = router + schemas + service + model.
- Units are explicit in field names when ambiguous (`dose_g`, `water_g`, `temp_c`, `brew_time_s`).

## Do not
Add async DB drivers, ORMs other than SQLAlchemy, background workers, or auth without approval.

## Verify
`python -m compileall -q app`, app import, `pytest` (when tests exist), endpoint smoke via `fastapi.testclient`.
