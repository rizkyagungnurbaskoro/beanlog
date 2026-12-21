# Still unverified before inviting friends: what I could not run, and what the owner runs

Written 2026-12-21 against local `main` `5b2ed41` plus uncommitted work. This page does not replace the ledger
(`docs/beta-readiness.md`) or the runbook's own "Not verified" and "Acceptance on the real server" lists
(`docs/beta/operator-runbook.md` sections 3 and 10). It adds one thing: for each open item, **why the agent session could not run it**
and **the exact commands for you**. Record each result in the ledger, with the date and the head SHA.

## Why the agent session was blocked (observed 2026-12-21)
| Limit | Evidence |
|---|---|
| No local TCP port can be bound | a loopback `bind` failed with `PermissionError: Operation not permitted`; connecting to ports 55415-55419 and 5432 failed the same way |
| The `atlas-test` Docker socket is denied | `docker --host unix://~/.colima/atlas-test/docker.sock info` returned "permission denied" although the daemon was running |
| No browser or UI control | the orchestrator's local report and browser endpoints are unreachable, so no page could be opened or screenshotted |
| This worktree has no `backend/.venv` and no frontend dependencies | tests ran with the main checkout's interpreter; frontend lint, typecheck, unit tests and build were **not** run in this session |
| No real server, domain, Apple account or personal data, by instruction and by rule | |

## 1. Linux rehearsal rerun on the current head
- **Open item:** ledger checkpoint 5a. The proxy-address validation (`ATLAS_PROXY_ADDR`, commits `cfcb3b4` and `756500a`) was checked with `bash -n`, a
  temporary shell harness and a 6/6 stub probe, **not** with the full rehearsal. The last recorded full run (158 checks, 0 failing, checkpoint 3) predates it.
- **Cannot run here:** needs the `atlas-test` daemon socket and the Atlas Linux binaries.
- **Owner runs** (the guard refuses anything but the `atlas-test` profile with the `atlas.test.disposable=true` label):
  ```bash
  colima start --profile atlas-test                      # if it is not already running
  deploy/beta/rehearsal/sync.sh <dir with atlas and atlas-controller built for linux/arm64>
  #   optional: PREV_REF=<commit one schema revision behind> deploy/beta/rehearsal/sync.sh <dir>   (for the forward-migration stage)
  colima ssh -p atlas-test -- sudo /opt/beanlog/deploy/beta/rehearsal/guest.sh all
  ```
  Pass condition: the last lines read `TOTAL FAILURES: 0` (the harness prints that line). `ATLAS_PROXY_ADDR` selects the Atlas proxy address
  (`deploy/beta/lib.sh`, `atlas_proxy_addr`: the environment variable, else the line in `/etc/atlas/controller.env`, else `127.0.0.1:8080`; it must be
  loopback with a port from 1 to 65535, and 8012, 9000 and 5432 are refused); set it if 8080 is taken in the VM. I did not confirm that any rehearsal stage
  asserts the "invalid `ATLAS_PROXY_ADDR` is refused before anything happens" behaviour; if none does, check it by hand in the VM by running `deploy.sh`
  with a bad value and expecting a refusal before any action.
- **Never** run the rehearsal anywhere but the disposable VM: its `cleanup` stage removes the stack it installed (`deploy/beta/README.md`).

## 2. amd64
- **Open item:** ledger checkpoint 3, "Open, by severity": the hash-lock image was verified on arm64 only ("amd64 pending") and "amd64 images remain
  untested". A rented server may well be amd64 (an assumption; check the plan you buy).
- **Cannot run here:** no Docker access, no amd64 host.
- **Why it matters:** the `Dockerfile` (lines 37-38) installs `backend/requirements.lock.txt` with `--require-hashes --only-binary=:all:` and then runs
  `pip check`. I counted 31 pinned packages and 746 hashes in that file on 2026-12-21 (`grep -c`). If any pinned version lacks an amd64 wheel, the build
  fails; nothing in the repository has proved it does not. The runbook's 2 GB memory plan (section 10) and the sizing table in
  `docs/beta/hosting-options.md` are arm64 numbers.
- **Owner runs, on the real server (the package builds the image there) or any amd64 Docker host:**
  ```bash
  deploy/beta/build-image.sh beanlog:beta-<date>-<shortsha>     # native build; watch the pip install and `pip check` steps
  docker stats --no-stream                                      # after traffic: compare with the arm64 table
  # Atlas binaries for the server's CPU, from the Atlas repository (runbook section 3, step 2):
  CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -o dist/atlas ./cmd/atlas   # and ./cmd/controller
  ```
  Then do the whole of runbook section 3 "Acceptance on the real server", and compare `docker stats` under real use with the arm64 table before you rely on the 2 GB plan.

## 3. PostgreSQL migrations on a realistic copy
- **Open item:** `docs/postgresql.md` section 9 says the SQLite to PostgreSQL importer was tested with synthetic data only, and that no personal, preview or
  alpha database has been transferred. The rehearsal's forward-migration stage also used synthetic rows.
- **Cannot run here, and must not:** the data belongs to the owner. Agents are forbidden to read, copy or migrate `backend/data/` or the
  Atlas volumes (`AGENTS.md`, security boundaries). The PostgreSQL daemon is also unreachable from the sandbox.
- **Owner runs, on a copy, against a disposable cluster** (from `docs/postgresql.md` section 9; stop the app and back up first; keep the manifest):
  ```bash
  cp backend/data/beanlog.db "$HOME/Data/beanlog-import-copy/beanlog.db"   # a copy; never point the tool at the live file
  scripts/pg-dev.sh up 18 && eval "$(scripts/pg-dev.sh env 18)"
  # create the roles and an empty database as in docs/postgresql.md section 3, then:
  BEANLOG_MIGRATION_DATABASE_URL=... alembic -n postgresql upgrade head
  BEANLOG_MIGRATION_DATABASE_URL=... python -m app.ops.pg_import --source "$HOME/Data/beanlog-import-copy/beanlog.db" \
      --photos-from <copy of photos> --photos-to <scratch dir> --manifest dry.json --dry-run
  ```
  Pass condition: the dry run completes with every verification passing and the SQLite file's SHA-256 unchanged. Write only counts and the
  result in the ledger, never content. Remove the copy and `scripts/pg-dev.sh down 18` afterwards.
- **Proposed, not in the repository today:** once a first real beta backup exists, restore it into a scratch database with
  `restore.sh drill`, then run the next release's migration against that scratch copy before deploying it. The drill checks row counts and the
  schema, but it does not apply a newer migration.

## 4. The sync_compact timeout change (this branch)
- **Open item:** the PostgreSQL lock-contention test was reported as passing by the owner on PostgreSQL 18 (7 passed, 1 skipped, inferred from the counts); a PostgreSQL
  mutation check and the full tier have not run. An independent reviewer was assigned to rerun it.
- **Owner or reviewer runs:** `scripts/test.sh postgresql 18` from a checkout with `backend/.venv`, and, for the mutation check, temporarily remove
  `-c lock_timeout=...` from `_pg_options` in `backend/app/ops/sync_compact.py` and confirm the PostgreSQL test fails; then restore the line.

## 5. Other gates from the ledger that no agent can close
| Item | Source | Why only you | Command or step |
|---|---|---|---|
| PostgreSQL 15 tier | ledger checkpoint 3: "PG 15/18 not run"; checkpoint 4 adds the full PG16 tier and a targeted PG18 run (275 tests); no PG15 run is recorded | needs a PostgreSQL 15 daemon the sandbox cannot reach | `scripts/pg-dev.sh up 15 && scripts/test.sh postgresql 15` |
| Frontend gates on today's head | ledger checkpoint 3: lint and `tsc -b` clean, 46 unit tests pass (integrator re-run; not re-run in this session) | no frontend dependencies in this worktree | `cd frontend && npm ci && npm run lint && npm run typecheck && npm test` (build to a scratch `--outDir`; check port 5174 first) |
| Browser and multi-user acceptance on today's head | ledger checkpoint 3: browser 23/23; multi-user 112/112 on SQLite and PostgreSQL 16 (neither re-run in this session) | need a bound port and Chrome | the two commands in `docs/qa/beta-acceptance.md`; PostgreSQL variant with `--backend postgresql` |
| Real ACME, DNS, reboot, port scan, off-server backup over a real link | runbook section 10 | need your server, domain and backup target | runbook section 3 "Acceptance on the real server" (5 steps) |
| Real concurrent users | runbook section 10; ledger M7 | needs real people | invite the first two friends and watch `ops.sh status` and `docker stats` |
| TestFlight, Apple membership, public beta hostname, privacy-notice URL | ledger checkpoint 3, "Open, by severity" (P0, owner-only) | your accounts and spending | `docs/testflight-beta.md` in the Brew Bench repository |
| Licence, `NOTICE`, and the publication findings | `docs/beta/public-repo-scan.md` | legal and personal decisions | choose a licence; decide on the e-mail address in two docs |
