# Progress

**Phase:** 2 — Database foundation (implemented on branch; awaiting review and commit approval)
**Branch:** `feat/database-foundation` (uncommitted, created from `main` @ `5826c69`)

## Completed
- Phase 1 engineering bootstrap committed (`24eb6b9`) and merged into `main` (`5826c69`, local only, not pushed).
- Phase 2: settings (`BEANLOG_ENV`, `BEANLOG_DATA_DIR`, `BEANLOG_DATABASE_URL`), lazy SQLAlchemy engine/session, `get_db`, `/health/ready`, Alembic with an empty baseline revision, pytest suite on temporary SQLite databases.
- Removed six untracked Finder duplicate files (verified byte-identical to tracked originals).

## Decisions
- 2026-11-28: ADR-2 approved (see `docs/architecture.md`): FK enforcement, no WAL, no auto-commit in `get_db`, `/health/ready`, empty baseline revision.
- Deferred: WAL, migrate-on-deploy, Atlas mount verification, `requirements.txt` cleanup (it is a full `pip freeze`).

## Verified
2026-11-28, on `feat/database-foundation` (uncommitted):
- `pytest`: 53 passed, run twice (file order; no randomisation plugin) · `pip check` ✓ · `compileall` app/alembic/tests ✓
- Alembic on temp DBs: upgrade → current → upgrade → current → downgrade base → current (empty) → upgrade, revision `3f9c2a7b1d40` asserted at each step; also via `-c` from repo root
- `/health`, `/api/v1`, `/docs` unchanged; `/health/ready` 200 / sanitized 503 (incl. invalid settings)
- `npm run lint` ✓ · `npm run build` ✓ · manifests unchanged · `git diff --check` clean (project files)
- Independent review: no blocking findings. Should-fix (invalid settings → 500 on `/health/ready`) fixed. Hardening pass: portable tmp_path-based tests, behavioural rollback/baseline tests, lock-guarded engine creation, Alembic logging no longer reset in-process (`configure_logger` attribute); new tests mutation-checked.

## Known issues
- `requirements.txt` carries many transitive/unused pins (cleanup is a separate task).
- Palette contrast values in `docs/design/directions.md` are unchecked estimates.
- Placeholder page rendered in the owner's browser; console errors unconfirmed.

## Pending approvals
1. Commit of Phase 2. 2. Visual direction choice (before Phase 3 UI).

## Next step
Owner reviews Phase 2, then approves the commit; next phase is Coffee Library (Phase 3), which needs schema and visual-direction decisions.
