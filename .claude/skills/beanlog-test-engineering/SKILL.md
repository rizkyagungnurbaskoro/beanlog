---
name: beanlog-test-engineering
description: "BeanLog testing strategy and commands for pytest and frontend checks. Use when adding tests, deciding what to verify for a change, or reporting verification results."
---

# BeanLog Test Engineering

## Backend
- `pytest` (pinned in requirements). Tests in `backend/tests/`, mirroring `app/` layout.
- Use `fastapi.testclient.TestClient`; isolated SQLite (temp file or in-memory with `StaticPool`) per test; never touch a personal DB.
- Run: `cd backend && .venv/bin/python -m pytest -q`.

## Frontend
- Current gates: `npm run lint`, `npm run build` (type-check). No test runner installed; adding Vitest requires owner approval.

## Rules
- Test behavior and public interfaces, not implementation details.
- Deterministic: fixed dates/clock injection, no network, no ordering dependence.
- Each bug fix gets a regression test where practical.
- Run targeted tests first; full suite before review or release.
- Report exactly what ran and the result. Never claim a pass that was not executed.
