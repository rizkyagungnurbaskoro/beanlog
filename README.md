# BeanLog

A personal coffee journal for specialty coffee enthusiasts: record beans, brewing sessions and tasting notes, and learn from your own data.

**Status:** v0.1 engineering bootstrap. No product features yet — see [docs/roadmap.md](docs/roadmap.md) and [docs/progress.md](docs/progress.md).

## Stack
FastAPI · SQLAlchemy 2 · Alembic · SQLite · React 19 · TypeScript · Vite

## Run locally
```bash
# Backend
cd backend
uv venv --seed --python 3.12 .venv
uv pip install --python .venv/bin/python --require-hashes -r requirements-dev.lock.txt
.venv/bin/python -m uvicorn app.main:app --reload   # http://127.0.0.1:8000/health

# Frontend
cd frontend
npm ci
npm run dev                                         # http://localhost:5173
```

## Configuration and database
Defaults need no setup (SQLite at `backend/data/beanlog.db`, ignored by Git). To override, see `backend/.env.example`. Migrations and tests: [docs/development.md](docs/development.md).

## Docs
- [Architecture](docs/architecture.md) · [Development](docs/development.md) · [Roadmap](docs/roadmap.md)
- Design: [directions](docs/design/directions.md) · [design system](docs/design/design-system.md) · [user flows](docs/design/user-flows.md)
