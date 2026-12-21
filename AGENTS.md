# BeanLog — shared agent instructions

Read by Claude Code (through `CLAUDE.md`, which imports this file) and OpenCode (natively).
This file is a map. The documents it names are authoritative; do not copy them here.

## Product and place in the system
BeanLog is a private coffee journal ("Coffee OS"): FastAPI backend + React SPA, SQLite for the personal alpha and
PostgreSQL 15+ as a second first-class backend. It is one of three related repositories, all under `~/Developer/personal/`:
- **Atlas** (`atlas/`, Go): the self-hosted PaaS that runs BeanLog Core as the Atlas app `beanlog-core`.
- **BeanLog** (this repo): the Core API, web app and Linux deployment package.
- **Brew Bench** (`brew-bench/`, SwiftUI iOS + Vapor + JS recipe engine): the phone client. It connects to BeanLog Core over the
  versioned sync contract in `docs/contracts/sync-v1/` and `docs/sync.md`.

`~/Developer/personal/BeanLog` (the parent of this directory) is a separate **workspace repository** for the owner's agent tooling. This directory,
`~/Developer/personal/BeanLog/beanlog`, is the application root. Never commit application changes in the parent.

## Authoritative documents (read in this order when resuming)
1. `docs/beta-readiness.md` — the beta ledger: findings (P0/P1/P2), checkpoints, open items. **Authoritative progress record.**
2. `docs/progress.md`, `docs/roadmap.md` — phase history. 3. `docs/architecture.md` — decisions. 4. `docs/development.md` — tooling,
test tiers, safety rules. 5. `docs/deployment.md`, `docs/postgresql.md`, `docs/sync.md`, `docs/beta/operator-runbook.md`.
Existing Claude guidance stays valid: `CLAUDE.md`, `.claude/rules/`, `.claude/agents/`, `.claude/skills/`. `docs/agent-handover.md` records
recovered decisions, the concurrency rules and the task queue.

## Stack and commands
Python 3.12 (the production image is `python:3.12-slim`), FastAPI, SQLAlchemy 2 (sync), Alembic, Pydantic; React 19, TypeScript, Vite.
Versions come from `mise.toml` and `backend/.python-version`. Python is managed with **uv**; the venv lives at `backend/.venv`.
```bash
cd backend && uv venv --seed --python 3.12 .venv && uv pip install --python .venv/bin/python --require-hashes -r requirements-dev.lock.txt   # setup
scripts/test.sh quick tests/test_x.py -k name      # targeted, SQLite
scripts/test.sh regression                         # full SQLite tier (set BEANLOG_TEST_WORKERS=2 on this Mac)
scripts/pg-dev.sh up 16 && scripts/test.sh postgresql 16; scripts/pg-dev.sh down 16     # PostgreSQL tier, disposable
cd frontend && npm ci && npm run lint && npm run typecheck && npm test
```
Run `cd backend && .venv/bin/python -m pip check` after any dependency change. Report only checks you actually ran.
Refresh the runtime and combined development hash locks from `backend/` with
`uv pip compile requirements.txt --universal --python-version 3.12 --generate-hashes --output-file requirements.lock.txt`
and `uv pip compile requirements-dev.txt --universal --python-version 3.12 --generate-hashes --output-file requirements-dev.lock.txt`.
Review the resolved versions before committing either lock.

## Security boundaries (non-negotiable)
- **Personal data:** `backend/data/` (including `beanlog.db` and photos) is the owner's. Never open, read, migrate, copy or delete it. Tests use
  temporary databases and assert this. Never read `.env*`, `~/.config/beanlog-core/`, `~/.config/atlas/`, or backups under `~/Data/`.
- **Personal alpha is live** and independent of development: Atlas app `beanlog-core`, image `beanlog:0.2.0-d2e8a95`, volume `beanlog-core-data`,
  `127.0.0.1:8012`, a private Tailscale HTTPS endpoint, launchd backup and controller agents. Do not restart, redeploy, stop or inspect its data. The live
  spec is outside Git (`~/.config/beanlog-core/atlas-beanlog-core-tailnet.json`); only the owner redeploys from it. Keep the tailnet host name out of the repo.
- **Docker:** Docker Desktop is the personal runtime — do not use it for tests. The disposable test daemon is Colima profile `atlas-test`;
  `scripts/pg-dev.sh` and the Atlas test runner refuse anything else. Never bypass those guards. No `docker system prune`, no volume deletion.
- **Trusted proxy handling stays fail-closed** (`BEANLOG_FORWARDED_ALLOW_IPS`, `BEANLOG_PUBLIC_BASE_URL`). Do not loosen it.
- Do not accept a privilege risk because the cohort is small: DB-3/DB-4 and the account-purge authorization are launch blockers, not accepted risks.
- Before `npm run build` in `frontend/`, check that no preview serves `frontend/dist` (`lsof -iTCP:5174 -sTCP:LISTEN`); build to another `--outDir`.

## Git workflow and attribution
- The owner is the only contributor. Author and committer are the repository owner, using the identity already configured in Git. **No AI co-author trailers, signatures
  or footers.** Never change Git config; set identity per command (`git -c user.name=… -c user.email=…`). Verify with `git log -1 --format=fuller`.
- Conventional Commits, on a branch — never on `main`. **Never** push, force-push, create remotes or PRs, merge release branches, tag, reset, stash,
  prune or delete worktrees or branches, or rewrite history without explicit owner approval. Local commits are allowed only when the task says so.
- One agent per worktree. Worktrees live in `~/Developer/.worktrees/beanlog/<branch>`. Never touch another agent's worktree or `~/.ao/data/worktrees/`.
- Third-party notices in `docs/third-party/` stay intact.

## Concurrency rules
Max 3 concurrent implementation/QA sessions. Each session needs its own worktree, `TMPDIR`, test database and port, and declared file ownership.
One owner for Alembic migrations and `docs/contracts/`. Do not restart shared test infrastructure (Colima `atlas-test`) without the integration agent. Details: `docs/agent-handover.md`.

## Handover protocol
Start: `git status`, `git log -1`, read the ledger. Finish: update the ledger only if you own it; list changed files, commands run with results, open risks,
and the next task. Mark unapproved decisions **Proposed**. Do not claim visual or device verification you did not perform.
