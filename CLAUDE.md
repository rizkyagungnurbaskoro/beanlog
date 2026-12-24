# BeanLog — Claude Code project guide

@AGENTS.md

BeanLog is a single-user personal coffee journal / "Coffee OS" for specialty coffee enthusiasts. Modular monolith: FastAPI backend + React SPA, later deployed via Atlas v0.2.1.

## Stack
- Backend: Python 3.12 (uv-managed venv), FastAPI, SQLAlchemy 2.x (sync), Alembic, Pydantic settings, SQLite — `backend/`
- Frontend: React 19, TypeScript, Vite 8, plain CSS — `frontend/`
- Platform: `Dockerfile`, `.dockerignore` (allowlist), `deploy/` (entrypoint, Atlas specs, backup/restore scripts) — see `docs/deployment.md`
- Config: `BEANLOG_ENV`, `BEANLOG_DATA_DIR`, `BEANLOG_DATABASE_URL` (see `docs/architecture.md`)

## Commands
```bash
# backend (venv at backend/.venv)
cd backend && .venv/bin/python -m uvicorn app.main:app --reload
cd backend && uv venv --seed --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements-dev.txt   # dev/test deps; the image uses requirements.txt only
cd backend && .venv/bin/python -m pytest
cd backend && .venv/bin/python -m alembic upgrade head   # see docs/development.md
# frontend
cd frontend && npm run dev | npm run lint | npm run build
```

## Current phase
See `docs/progress.md` (read it first when resuming). Roadmap: `docs/roadmap.md`.

## Approval boundaries (owner approval required)
- New or changed dependencies (`requirements.txt`, `package.json`).
- Database schema, public API shape, new infrastructure or services.
- Changes to the visual direction and design tokens (decided in Phase 3E — `docs/design/directions.md`).
- Any commit, push, branch publication or PR.
- Out of scope until their phase: later product phases (Phase 7+), auth, CD (automatic deployment). PR checks in `.github/workflows/ci.yml` are approved; changes to them need owner approval. The private Atlas alpha is documented in `docs/deployment.md`; do not expose it publicly.

## Git ownership and attribution policy (permanent)
The owner is the sole Git contributor. Claude is a tool, not a contributor.
- Preserve the owner's existing author and committer identity; never modify global or local Git config.
- Never add `Co-authored-by` trailers, AI signatures or AI footers to commits or PRs (project `attribution` setting is empty for commit and pr).
- Never commit without separate explicit owner approval. Never commit to `main`, push, force-push, rewrite history, create remotes, or open/merge PRs.
- Conventional Commits. Feature work on branches (`feat/...`, `chore/...`).
- Before an approved commit: show author/committer name+email and the message. After: `git log -1 --format=fuller`.
- Audit: `git log --all --format='%an <%ae> | %cn <%ce>' | sort -u` and `git log --all --format=%B | grep -i 'co-authored-by'`.
- Report unexpected identities immediately; do not rewrite history without approval.
- Keep third-party license notices intact (`docs/third-party/`).

## Working style
- Main session orchestrates. Choose an operating mode (Quick Fix / Standard / Complex / Release) — skill `beanlog-context-efficiency`.
- Feature process — skill `beanlog-feature-workflow`. Handover — skill `beanlog-session-handover`.
- Search before reading; never browse `node_modules/`, `.venv/`, `dist/`, `coverage/`.
- Delegate to an agent only when it adds clear value; never invoke every agent.
- Never skip required verification. Report only checks actually run; claim visual verification only after real browser inspection.
- Mark unapproved decisions as **Proposed**. Do not invent requirements, research findings, metrics or tokens.

## Agents (`.claude/agents/`)
architect (opus) · backend-engineer · frontend-engineer · platform-engineer · coffee-domain-specialist · ux-researcher · ui-designer (opus) · design-systems-engineer · test-engineer · reviewer (opus) · code-simplifier. Others use sonnet.

## Skills (`.claude/skills/`)
BeanLog: system-design, backend-engineering, frontend-engineering, coffee-domain, test-engineering, design-language, ux-patterns, context-efficiency, code-quality, feature-workflow, session-handover (all prefixed `beanlog-`).
External (pinned in `skills-lock.json`, provenance in `docs/development.md`): frontend-design, vercel-react-best-practices, vercel-composition-patterns, web-design-guidelines. Apply React guidance client-side only — no Next.js/RSC.

Path-scoped rules: `.claude/rules/` (backend, frontend, database, design, testing).

## Compaction
Preserve: current phase, branch, pending approvals, uncommitted-change status, and the Git policy above.
