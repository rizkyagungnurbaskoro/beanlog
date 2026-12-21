# Agent handover: recovered decisions, concurrency rules, release-freeze task queue

Written 2026-12-18 after the Mac development environment was reorganised. `AGENTS.md` is the entry point; `docs/beta-readiness.md` stays the
authoritative ledger. This file holds what neither of them says: decisions that lived only in Claude auto-memory, how several agents may work
at once, and the ordered task queue for the closed-beta freeze. It contains no conversation content, credentials or personal records.

## Recovered engineering decisions
- **Owner policy (2026-11-28, permanent):** no AI attribution of any kind in commits or PRs; the owner's Git identity is preserved; nothing is pushed,
  published or merged without separate approval. Owner policy overrides harness attribution reminders.
- **Preview hazard:** `npm run build` in `frontend/` replaces files a running owner preview may be serving. Check for a listener on the preview port
  first and build to another `--outDir` (`scripts/preview.sh` already builds into the preview's own `run/dist`).
- **Phase 7E / 7E.1 (done 2026-12-12):** Core runs as the Atlas app `beanlog-core` (image `beanlog:0.2.0-d2e8a95`, volume `beanlog-core-data`,
  `127.0.0.1:8012`), served privately through Tailscale Serve with no public Funnel. The live Atlas spec is outside Git. launchd agents run the scheduled
  backup (03:00 Asia/Jakarta, retention 7/4/3), the Atlas controller and a keep-awake-on-AC helper. The Mac time zone is Asia/Kuala_Lumpur, not Jakarta.
  The Phase 6 alpha is stopped; its volume and archival backup are kept. Owner decisions: the old iPhone history was abandoned, no paid Apple account yet.
- **Phase 8A (ledger checkpoint 3, 2026-12-17):** the beta release candidate is integrated locally on `feat/beta-readiness`, unmerged and unpushed.
- **Reversed decision (2026-12-18):** the ledger's "DB-3/DB-4 accepted as residual risk for a 3-5 person cohort" is **withdrawn**. Identity-secret privilege
  separation and cross-workspace purge authorization are launch blockers.
- **Brew Bench Dev app expiry:** the free Personal Team profile lasts 7 days; the installed dev build expires **2026-12-18 23:20 UTC**. Renewal needs the owner's
  physical iPhone (`iOS/Tools/renew-dev-app.sh`), so it is an owner action; agents never touch the device.

## Environment facts that surprised people
- The Python virtualenv is `backend/.venv`, Python 3.12.16 via mise/uv. The pre-move Python 3.10 venv is kept as `backend/.venv-recovery-py310-20261218`
  (locally excluded from Git; the owner may delete it once satisfied). Python 3.12 results match the ledger: SQLite 1461 passed / 256 skipped; PostgreSQL 16
  1448 passed / 269 skipped.
- The Docker context is Docker Desktop (the personal runtime). Colima profile `atlas-test` is the disposable test daemon. Both are intended.
- Node: only Node 26 is installed locally, the image builds the frontend with Node 24 (task BL-T4 checks the gap).
- `~/Developer/personal/BeanLog` (parent) is the workspace root of the owner's agent tooling; this directory is the application repository.

## Concurrency controls (start with at most 3 implementation or QA sessions)
| Resource | Rule |
|---|---|
| Worktree | One implementation agent per worktree: `~/Developer/.worktrees/<repo>/<branch>`. AO-managed worktrees under `~/.ao/data/worktrees/` belong to AO. |
| File ownership | Declared per task (below). Do not edit files another running task owns; ask the integration agent. |
| Migrations and contracts | One owner at a time for `backend/alembic*/versions/` and `docs/contracts/`. T1 and T2 are sequential for this reason. |
| Temp and test data | Set a per-task `TMPDIR`. Tests use their own SQLite files or per-process PostgreSQL databases. Never use `backend/data/` or `backend/preview-data` of another task. |
| Ports | Task N uses 18000+N*10 for preview/API and 55400+N for disposable PostgreSQL. 8012, 8080, 9000, 5174 and 8001 are reserved for live or owner use. |
| Simulators | Create one named simulator per task (`xcrun simctl create "BB-<task>" …`); never use the owner's "BrewBench 7D" or a physical device. |
| Shared infrastructure | Only the integration agent starts, stops or recreates Colima `atlas-test`. Others use `scripts/pg-dev.sh up/down <major>` for their own cluster. |
| Resource pressure | If the personal alpha shows `unhealthy` or load stays high, drop to one session. Run tests with `BEANLOG_TEST_WORKERS=2`. |

## Release-freeze task queue
Bases are the verified checkpoints plus the `chore/agent-interop` commit that adds these instructions (docs/config only):
BeanLog `feat/beta-readiness` 0b5ed2b, Brew Bench `feature/phase-7f-reliability` 4a32af0, Atlas `main` a746107.
Nothing here pushes, merges to `main`, tags, deploys externally or touches the physical iPhone.

| ID | Repo | Task | Agent | Owns | Depends | Acceptance | Deliverables |
|---|---|---|---|---|---|---|---|
| BL-T1 | BeanLog | DB-3/DB-4: identity-secret privilege separation (SECURITY DEFINER auth functions, revoke direct table rights, identity-table RLS) | backend-engineer | `backend/app/identity*`, new PostgreSQL migration, `docs/postgresql.md` | — | runtime role cannot read secret columns or insert sessions directly (new tests, mutation-checked); PG16 tier green; SQLite unchanged | branch `fix/db-identity-privileges`, tests, ledger text proposal |
| BL-T2 | BeanLog | Close cross-workspace `beanlog_purge_account` authorization | backend-engineer | purge function and its migration, `tests/test_pg_account_purge.py` | BL-T1 | purge refused for any workspace the session does not own, proven by test; account deletion API unchanged | branch `fix/purge-authorization` on top of BL-T1 |
| BB-T3 | Brew Bench | Final affected iOS UI confirmation | ios-engineer + qa | `iOS/BrewBenchUITests/` only | — | hermetic suite and the affected UI tests pass on iOS 17.4, 18.2, 26.3 simulators against an isolated loopback BeanLog | evidence block for `docs/testflight-beta.md`; no source change unless a bug is found (then a separate commit) |
| BL-T4 | BeanLog + Brew Bench | Dependency reproducibility review | platform-engineer | `backend/requirements*.txt`, Dockerfiles, `Server/Package.resolved`, a new review doc | — | hashes/digests/lockfile decisions listed; Node 24 vs 26 checked; no version changed without a recorded reason | review doc and proposed commits |
| BL-T5 | BeanLog + Atlas | Production deployment regression (Linux rehearsal on Colima `atlas-test`) | platform-engineer | `deploy/`, `scripts/` only if a defect is found | BL-T1, BL-T2 | the 158-check rehearsal and failed-deploy rollback pass on the merged T1+T2 code | rehearsal log, ledger evidence |
| BL-T6 | all | Independent security review | security-reviewer (different agent than the authors) | read-only | BL-T1, BL-T2, BB-T3, BL-T5 | no open P0; findings fixed or recorded with severity | review report |
| BL-T7 | all | Final integration and regression gates | integration agent | integration worktree | BL-T1 … BL-T6 | SQLite + PG16 (+PG15 minimum) tiers, frontend lint/typecheck/tests, browser and multi-user acceptance, iOS hermetic suite | one local integration branch, gate table |
| BL-T8 | BeanLog + Brew Bench | Closed-beta release freeze record | release-engineer | `docs/beta-readiness.md` ledger checkpoint 4 | BL-T7 | ledger updated with evidence; owner approval list current | freeze record; merges, pushes, TestFlight and servers stay owner decisions |

Parallel start: BL-T1, BB-T3, BL-T4 (three sessions, disjoint files). Then BL-T2, BL-T5, BL-T6, BL-T7, BL-T8 in order.

## Task and handover protocol
1. The orchestrator creates the worktree from the stated base, names the owner and file list, and records the task ID in the branch name or session title.
2. The agent works only inside its worktree, commits locally only when the task allows it, and never pushes.
3. The report lists: base and head SHAs, files changed, commands run with exit status, test counts, open risks, next task.
4. The integration agent reviews each branch diff before combining; a different agent performs the security review than wrote the code.
5. Owner approval is required for: merging to `main` or the beta branches, pushing, publishing, tagging, Apple membership or TestFlight, any server or domain,
   migrating personal data, renewing or installing on the physical iPhone.
