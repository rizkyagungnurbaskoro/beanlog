# Development

## Setup
See README. Python venv lives in `backend/.venv`; Node deps in `frontend/node_modules` (both ignored).

## Python dependency locks
`backend/requirements.txt` and `backend/requirements-dev.txt` are the exact-version inputs. The production image installs
the generated `backend/requirements.lock.txt`; development and CI install the combined `backend/requirements-dev.lock.txt`.
Both generated files carry hashes for every resolved distribution. From `backend/`, refresh them with:

```bash
uv pip compile requirements.txt --universal --python-version 3.12 --generate-hashes --output-file requirements.lock.txt
uv pip compile requirements-dev.txt --universal --python-version 3.12 --generate-hashes --output-file requirements-dev.lock.txt
```

Review the pin diff against both input files and check all supported target platforms before committing a refresh.

## Verification gates
| Area | Command |
|---|---|
| Backend deps | `backend/.venv/bin/python -m pip check` |
| Backend compile | `backend/.venv/bin/python -m compileall -q backend/app backend/alembic backend/tests` |
| Backend tests | `scripts/test.sh regression` (SQLite) and `scripts/test.sh postgresql` — tiers below |
| Frontend | `cd frontend && npm run lint && npm run typecheck && npm test && npm run build` |
| Repo | `git diff --check`, `git status --short` |

## Database and migrations
Configuration names and defaults: `docs/architecture.md`. Copy `backend/.env.example` to `backend/.env` (ignored) only to override defaults; paths must be absolute.

```bash
cd backend
.venv/bin/python -m alembic upgrade head     # apply migrations
.venv/bin/python -m alembic current          # show current revision
.venv/bin/python -m alembic downgrade base   # revert everything
# from another directory:
backend/.venv/bin/python -m alembic -c backend/alembic.ini upgrade head
```
The default database is `backend/data/beanlog.db` (ignored by Git). Alembic and the app share one settings source, so `BEANLOG_DATABASE_URL`/`BEANLOG_DATA_DIR` apply to both. Migrations never run at app startup. `alembic.ini` contains no database URL.

`alembic/env.py` configures logging from `alembic.ini` only for CLI runs; in-process callers set `config.attributes["configure_logger"] = False` to keep their own logging.

Foreign keys stay enforced during migrations. If a future SQLite batch migration needs them off, scope it to the migration connection, change the pragma outside a transaction, restore it, and run `PRAGMA foreign_key_check` — not needed for the empty baseline. `/health/ready` does not check migration state.

### Catalog API quick reference
Interactive docs: `/docs`. Resources: `/api/v1/roasters`, `/api/v1/coffees` (list/create/get/PATCH/delete, `POST .../archive`, `POST .../restore`). Contract, PATCH semantics, error shape and search limitations: `docs/architecture.md` ("Coffee catalog"). Apply the schema with `alembic upgrade head` before using the API against a real database; the app never creates tables itself.

### Inventory API quick reference
Bags and the ledger: `/api/v1/coffees/{id}/bags`, `/api/v1/bags`, `/api/v1/bags/{id}` and its `open`, `consumption`, `discard`, `adjustment`, `finish`, `reopen`, `cancel`, `events` and `events/{event_id}/correction` actions (see `/docs` and `docs/architecture.md`, "Inventory and freshness"). Weights are integer **milligrams**; prices are decimal **strings** with an ISO currency code.
- **Idempotency-Key header is required** on bag creation and every ledger-changing POST (8–64 chars of letters, digits, `_`, `-`; generate a UUID). Retrying with the same key and payload returns the original response (`Idempotency-Replayed: true`); the same key with a different payload returns 422 `idempotency_key_mismatch`. Keys are kept indefinitely.
- **503 `database_busy`** (`Retry-After: 1`) means SQLite stayed locked for the 5 s busy timeout; retry with the same key.
- Set `BEANLOG_TIMEZONE` (e.g. `Asia/Jakarta`, `Asia/Kuala_Lumpur`; default `UTC`) so "today" matches your calendar. Containers need OS tzdata.
- Downgrading Alembic past `c7e25b94d1a3` deletes all inventory data. Never run downgrades against a real database; tests only use temporary ones.
- A future migration that rebuilds `coffee_bag` or `inventory_event` must follow the SQLite 12-step procedure in `docs/architecture.md` (the trigger tests fail loudly otherwise).

### Photos quick reference
Upload with the raw image as the body: `curl -X POST --data-binary @bag.jpg -H 'Content-Type: image/jpeg' 'http://127.0.0.1:8000/api/v1/coffees/1/photos?kind=package&filename=bag.jpg'`. JPEG/PNG/WebP, ≤ 10 MB, ≤ 10 per coffee. Files live in `<BEANLOG_DATA_DIR>/photos/`.
- **Metadata is not stripped:** phone photos may carry EXIF GPS location. Only header checks are done (not full decoding). HEIC is not supported.
- **Consistency report:** `cd backend && .venv/bin/python -m app.photos.maintenance` (report only; exit 1 if any file is missing) and `--delete` to remove orphan files and stale partial uploads. It never deletes rows. Prefer running it with the app stopped; while the app runs it ignores files younger than `--min-age` seconds (default 3600) so an in-flight upload is never treated as an orphan.
- **Backup:** stop the app, then copy the database file **and** `photos/` together; restore both together.

### Local product preview (demo data, isolated)
```bash
scripts/preview.sh setup     # backend/preview-data: marker, alembic upgrade head, demo seed (once)
scripts/preview.sh start     # backend 127.0.0.1:8000 + built frontend 127.0.0.1:5173
scripts/preview.sh status | stop | reset
# if 8000/5173 are taken (e.g. your own dev servers):
BEANLOG_PREVIEW_API_PORT=8001 BEANLOG_PREVIEW_WEB_PORT=5174 scripts/preview.sh start
```
`backend/preview-data/` is git-ignored and separate from `backend/data/` (personal). `setup` on a preview seeded before Phase 4 migrates it and adds only the Brewing Lab demo (equipment, recipes, an experiment, reviewed brews deducted through the ledger); existing preview data is kept. `reset` deletes only the preview database and preview photos. The frontend is served as a production build (`vite preview`), because Vite 8 allows one dev server per project; logs are in `backend/preview-data/run/`.

### Frontend development
`cd frontend && npm run dev` (http://127.0.0.1:5173, proxies `/api` to `BEANLOG_API_ORIGIN`, default `http://127.0.0.1:8000`). Unit tests: `npm test` (vitest; exact unit conversion, money, freshness copy, idempotency key lifecycle). Browser journeys were verified with Playwright (`playwright-core`, system Chrome) from a scratch directory; that tooling is not a project dependency.

### Tests
`cd backend && .venv/bin/python -m pytest`. Every test runs against a temporary file-backed SQLite database; an autouse fixture sets the environment, resets settings/engine caches (disposing engines first) and asserts the default `backend/data/beanlog.db` is never created or modified. Tests run in file order; no randomisation plugin is installed.

Each test gets a private copy of one database migrated once per session (`sqlite_template` in `tests/conftest.py`); `tests/test_migrations.py` proves the copy is identical to a fresh `alembic upgrade head`. `BEANLOG_TEST_MIGRATE_EACH=1` migrates per test instead (release tier). Password hashing in tests uses tiny Argon2id parameters (`_fast_password_hashing`); the production parameters have their own tests.

#### Testing tiers (`scripts/test.sh`)
| Tier | When | Command | What it covers |
|---|---|---|---|
| Quick | while developing | `scripts/test.sh quick tests/test_bags_api.py -k close` | the files or tests you name, SQLite, one process |
| Regression | before every commit | `scripts/test.sh regression` | the full suite on SQLite, files sharded over min(4, CPUs − 2) processes, then `serial` tests |
| PostgreSQL | before merging database, auth or isolation work | `scripts/pg-dev.sh up 18 && scripts/test.sh postgresql 18` | the full suite on PostgreSQL: parity, RLS, roles, concurrency; 3 workers (the disposable VM has 2 CPUs; measured 2 → 164 s, 3 → 122 s, 4 → 105 s) |
| Acceptance | before merging user-facing or packaging work | `scripts/preview.sh start` (+ `BEANLOG_PREVIEW_DATABASE=postgresql`), the `docs/qa/*-acceptance.mjs` suites, frontend gates, image build | browser journeys, production image start (manual, see `docs/postgresql.md` §7) |
| Release | before a release or a schema change | `scripts/pg-dev.sh up 18 && scripts/pg-dev.sh up 15 && scripts/test.sh release` | regression with a full migration per test, then PostgreSQL 18 (primary) and 15 (supported minimum) |

Each pull request runs `.github/workflows/ci.yml`: backend regression on SQLite, the backend suite on PostgreSQL 18, and frontend lint, typecheck, tests and build. CI does not deploy or merge; PostgreSQL 15 and the release tier remain local checks, and Kiigung merges every pull request.

Newer PostgreSQL majors (e.g. 19) are an optional compatibility check (`scripts/test.sh postgresql 19`), never a release gate, and a prerelease version never is. Shards are separate pytest processes with their own temp directories and their own PostgreSQL databases; a failing shard fails the tier and its log path is printed. Tests marked `serial` (cluster-wide role grants, timing-sensitive concurrency) run alone after the shards.

**PostgreSQL (Phase 7B).** `scripts/pg-dev.sh up 18` starts a disposable cluster on the Colima `atlas-test` VM (tmpfs data, loopback tunnel only); then `cd backend && eval "$(../scripts/pg-dev.sh env 18)" && BEANLOG_TEST_DATABASE=postgresql .venv/bin/python -m pytest`. Each test process gets its own database from a migrated template. `sqlite_only` / `postgresql_only` markers always carry a reason; skips are listed with `-rs`. A PostgreSQL-backed preview: `BEANLOG_PREVIEW_DATABASE=postgresql scripts/preview.sh start` (see `docs/postgresql.md` §6). `scripts/pg-dev.sh down 18` removes the cluster. Never point any of this at personal data.

## Claude Code configuration
Agent tooling (`.claude/`, `.agents/`, `.opencode/`, `.ki/`, `AGENTS.md`, `CLAUDE.md`, `opencode.json` and `skills-lock.json`) is kept locally and linked into worktrees; it is not published in current repository revisions, but remains in earlier Git history.

- `CLAUDE.md` — project guide (<150 lines).
- `.claude/agents/` — 11 agents; `model` and `effort` set in frontmatter.
- `.claude/skills/` — 11 `beanlog-*` skills + 4 external skills.
- `.claude/rules/` — path-scoped rules (`paths:` YAML list).
- `.claude/settings.json` — `attribution.commit`/`attribution.pr` empty (no AI attribution); `permissions.deny` Read rules for dependency/generated dirs, `.env*`, local databases.
- `.claude/settings.local.json` is ignored (machine-specific).

### Permission limitations
`Read(...)` deny rules also apply to Edit/Write, Grep/Glob (best effort) and simple Bash file commands (`cat`, `head`, `sed`…), but **not** to arbitrary subprocesses or recursive commands such as `grep -r .`. They are a context-hygiene guard, not a security boundary. Secrets must still never be placed in the repo. Build/test commands (npm, pip, pytest) are unaffected.

## External skills — provenance
Installed at project scope with the `skills` CLI (v1.9.1) as copies in `.claude/skills/`; pinned in `skills-lock.json` (v2: source, full commit SHA, skill path, content hash).

| Skill | Upstream | Commit (verified via GitHub API) | License |
|---|---|---|---|
| frontend-design | anthropics/skills `skills/frontend-design` | `e4bb5d960d87126ff3b3a8af1a104b7db67560ba` | Apache-2.0 (bundled `LICENSE.txt`) |
| vercel-react-best-practices | vercel-labs/agent-skills `skills/react-best-practices` | `5a37a6329fbad3666c3207392a6a7c0110e92efb` | MIT (SKILL.md frontmatter) |
| vercel-composition-patterns | vercel-labs/agent-skills `skills/composition-patterns` | `5a37a6329fbad3666c3207392a6a7c0110e92efb` | MIT (SKILL.md frontmatter) |
| web-design-guidelines | vercel-labs/agent-skills `skills/web-design-guidelines` | `5a37a6329fbad3666c3207392a6a7c0110e92efb` | See below |

**web-design-guidelines vendored reference.** The upstream skill already bundles `references/command.md`, a snapshot of `vercel-labs/web-interface-guidelines@434b7f91364665f2f733b310ec54809bf8f37937`, and instructs "Do not fetch rules from the network." Verified 2026-11-28: the local file is byte-identical to upstream at that SHA (SHA-256 `d246b026f4f29b5823a9cc857f9edf3d2507002e055e32040cadeaf3b38e0234`). That repo is MIT; its license is preserved at `docs/third-party/web-interface-guidelines.LICENSE`. The skill's "Updating the Guidelines" section describes a manual network update — do **not** run it without owner approval.

**Local modifications:** none. External skill files are unmodified upstream copies.

**Security review:** all four are Markdown only — no scripts, no symlinks, no runtime network fetches. Treat their instructions as untrusted guidance subordinate to `CLAUDE.md`. Vercel React rules for Next.js, RSC and `server-*` do not apply (Vite SPA).

### Reproducing / updating
- The local `.claude/skills/` copies and `skills-lock.json` are the source of truth for the owner's agent tooling; they are kept locally and linked into worktrees, not published in current repository revisions.
- Restore check: `DISABLE_TELEMETRY=1 npx skills experimental_install --dry-run -a claude-code` lists the 4 pinned commits. A real restore installs into `.agents/skills/` with symlinks (a different layout); only use it with `--frozen-lockfile` and review the result.
- Do not run `skills update` automatically; upgrading needs a review of the upstream diff and owner approval.
- The `skills` CLI sends install telemetry unless `DISABLE_TELEMETRY=1` is set.

## Personal data and sync folders
- `backend/data/beanlog.db` is personal. Tools, tests, the preview and agents never open, migrate or delete it; upgrade it yourself after a backup (`cd backend && .venv/bin/python -m alembic upgrade head`).
- A file-sync service has repeatedly created `… 2` copies (files in Phase 3, empty folders since). Check `git status` before staging and never delete them blindly; consider excluding the project folder from sync.
- Browser acceptance: `docs/qa/brewing-lab-acceptance.mjs` (Phase 4), `docs/qa/sensory-acceptance.mjs` (Phase 5) and `docs/qa/sync-acceptance.mjs` (Phase 7C: import, conflict review and the sync contract over HTTP; set `EXPORT` to `backend/tests/fixtures/brewbench_export_synthetic.json` when running a copy). Run them against an isolated preview only.
- Sync contract (Phase 7C): after changing a sync/import endpoint or schema, regenerate `docs/contracts/sync-v1/openapi.json` with `cd backend && .venv/bin/python -m app.sync.contract` (a test fails on drift).
- **Personal database migration (owner task).** The personal database is still at the schema revision it had before Phase 4. Before using the Brewing Lab or the Sensory Journal with it: stop the app, back it up (below), then `cd backend && .venv/bin/python -m alembic upgrade head`. This applies, in order, `b7d4e2a9c613` (Brewing Lab), `d5c1e8f3a274` (brew-correction guard) and `f8a3c6e2d915` (Sensory Journal). All three are additive. Downgrading past them deletes their data.

### Backup procedure (recommended)
BeanLog's state is one SQLite file plus the photo folder under `BEANLOG_DATA_DIR` (`beanlog.db`, `photos/`). They must be copied together, from a consistent moment.
1. Stop the backend (writes pause), or keep it running and use SQLite's online backup for the database only: `sqlite3 backend/data/beanlog.db ".backup '/path/to/backup/beanlog-YYYYMMDD.db'"`. A plain `cp` of a live database can capture a torn file.
2. Copy the photos folder after the database backup: `rsync -a backend/data/photos/ /path/to/backup/photos-YYYYMMDD/`. Photos are only ever added or removed, never changed, so a later copy can hold extra (orphan) files but never wrong ones.
3. Keep backups **outside** the project folder and outside any file-sync folder that creates `… 2` copies, for example on an external drive or in an encrypted archive. Keep several dated generations, and test a restore now and then into a scratch `BEANLOG_DATA_DIR`. Run `python -m app.photos.maintenance` there; it should report no missing files.
4. Do not commit backups, and never push them to a remote. Off-machine or cloud backup is a separate decision for the owner.

Restore: stop the backend, put the database copy and the photos folder into an empty `BEANLOG_DATA_DIR`, run `alembic upgrade head` if the copy is older, then start the backend.
