# Capacity and scaling: a closed beta for 3-4 people

Scope: one Linux server running the closed-beta package in `deploy/beta/` (Caddy, Atlas, the BeanLog container, PostgreSQL 18).
Every number below is either **recorded** (measured in the rehearsal or written in the repo, with its source) or marked
**Proposed**. Nothing here was measured on a real server, on amd64, or with real users. Prices live in
`docs/beta/hosting-options.md` and are unverified there too.

## 1. Sizing for 3-4 people
**Recorded** (`docs/beta/hosting-options.md`, "Sizing"): on a disposable 2 vCPU / 4 GiB **arm64** VM with synthetic accounts, the
whole stack used about 165 MiB idle and about 250 MiB at peak under a light load of 330 requests (300 authenticated reads,
20 photo reads, 10 Argon2id sign-ins) at 4 in parallel. All 330 succeeded in 4.7 s. Peak CPU was 46% of one core for the app
and 13% for PostgreSQL. The multi-user acceptance run used 3 concurrent users and 78 cross-account routes (112/112 on SQLite and
on PostgreSQL 16; ledger checkpoint 3).

**Configured limits** (`deploy/beta/beta.env.example`, `atlas-beanlog-beta.json`): BeanLog container 384 MiB and 1.0 CPU,
PostgreSQL 512 MiB and 1.0 CPU, one `uvicorn` process (`deploy/entrypoint.sh` passes no `--workers`), database pool 5 plus 5
overflow, statement timeout 30 s and lock timeout 5 s (`backend/app/core/config.py`).

**Proposed server:** 2 vCPU / 4 GB RAM / 40 GB disk, Ubuntu 24.04, one region close to the users. `hosting-options.md` says 2 GB
is enough on paper (about 250 MiB peak) but recommends 4 GB so that `apt`, Docker builds and a restore drill do not compete with the
app; I agree for a 3-4 person beta where the price difference is small. Add 1-2 GB swap or build the image off the server.
The ledger records the hash-lock image as verified on arm64 only ("amd64 pending") and "amd64 images remain untested"
(checkpoint 3, "Open, by severity"), so repeat `docker stats` on the real server before trusting the table above.

**What 3-4 people actually generate** (Proposed reading of the recorded numbers): a coffee journal is a few writes per brew and
photo uploads (10 MB cap, 10 per coffee). The limiting resource at this size is not CPU or memory but **disk for photos and
backups**. Plan the 40 GB around photos: the rehearsal's encrypted backup of a nearly empty database was 348 KB and "grows with photos".

**Request limits already in the code** (so a runaway client cannot take the server down): 16 KiB JSON bodies on `/api/v1/auth/*`,
256 KiB on other JSON writes, photos 10 MB, the proxy 12 MiB, account export 2 at once and 200 MB zip, 5 failed sign-ins lock an
account for 15 minutes (ledger S-3, S-6, checkpoint 2 and 4).

## 2. Backups
Source: `docs/beta/operator-runbook.md` section 6, `deploy/beta/backup.sh`, `deploy/backup_retention.py`.
| Item | Value |
|---|---|
| Schedule | nightly timer `beanlog-backup.timer`, 03:30 in `BETA_TIMEZONE` (example file: `Asia/Singapore`; set your own) |
| Content | `pg_dump -Fc` plus photo and feedback files, each streamed into `age`; `metadata.json` with row counts; `SHA256SUMS`; no plaintext on disk |
| Local retention | unlabelled backups: newest of each of the last **7 days, 4 ISO weeks, 3 months**; only verified backups count |
| Labelled backups | `pre-deploy`, `pre-rollback`, `incident`, `disaster` are never pruned by the nightly run; only `pre-deploy` beyond the newest 10 are removed |
| Off-server copy | `BETA_BACKUP_RSYNC_DEST` (rsync over ssh to another machine). The runbook suggests keeping 14 daily and 8 weekly there |
| Restore drill | monthly, and after every schema change: `restore.sh drill DIR --identity KEY`; the health check warns after 35 days without one |
| Recovery point / time | up to 24 h of data (no WAL archiving). About 15 s on a tiny database in the rehearsal; the runbook budgets 30 minutes on a real server |

**Proposed:** keep the defaults for 3-4 people. Before the first friend signs in, do one backup, one off-server copy and one restore
drill on the real server and write the date down. The backup set is under 1 GB at first (`hosting-options.md`), so the off-server
target can be a second machine you already own. Keep the private `age` key off the server, in two places; losing it makes every
backup unreadable (runbook section 6).

## 3. Day-to-day operator tasks
All run through `deploy/beta/ops.sh` on the server (one-shot container, maintenance role, passwords read from a hidden prompt).
Full list and the identity-check rules: `docs/beta/operator-runbook.md` section 5. Incidents: `docs/beta/incident-response.md`.
| Task | Command (from the runbook) | Notes |
|---|---|---|
| Invite a friend | `ops.sh invite --email EMAIL --days 7 --note NAME` | bound to one address, code shown once; send it over a different channel than the web address |
| See or cancel invites | `ops.sh invites`, `ops.sh revoke-invite ID` | |
| Unlock an account | `ops.sh unlock EMAIL` | 5 wrong passwords lock for 15 minutes; verify the person out of band first |
| "Forgot password" | `ops.sh recovery EMAIL --minutes 30` | one-time token, no e-mail is sent; the friend redeems it in the app |
| Emergency | `ops.sh disable EMAIL`, `ops.sh revoke-all-sessions` | ends sessions, keeps data |
| Export or delete an account | `ops.sh export EMAIL`, `ops.sh delete EMAIL` | delete is irreversible; backups keep the data until they rotate (say so in the privacy notice) |
| Read feedback | `ops.sh feedback` | |
| Is it healthy | `ops.sh status`; `beanlog-healthcheck.timer` runs every 5 minutes | alerts to the journal after two consecutive failures; add an outside uptime monitor on `/health/ready` |
| Update the app | `deploy.sh IMAGE`; `rollback.sh` | takes a `pre-deploy` backup; one operation at a time (host lock) |

**Proposed weekly routine (15 minutes):** `ops.sh status`, check that last night's backup and the off-server copy are recent,
check disk use (the health check fails at 85%), skim `ops.sh feedback`. **Monthly:** restore drill, apply OS security updates, check
certificate expiry in the health output.

## 4. When you grow
Only facts from the repository and the ledger. "Not measured" means nobody has measured it.

**Where the beta already stands.** The beta runs PostgreSQL, not SQLite. SQLite is the personal alpha and the development default.
Sign-in throttles and per-account budgets are stored in the database (`backend/app/identity/service.py`: the `bl_budget` function
on PostgreSQL, the `AuthThrottle` table on SQLite), so they are already shared by anything that talks to the same database.

**SQLite to PostgreSQL.** `python -m app.ops.pg_import` copies a SQLite database to PostgreSQL with a dry run, verification and a
manifest (`docs/postgresql.md`; ledger Phase 7B). It was tested on synthetic data. Running it on a realistic copy of real data is
open (see `docs/beta/unverified-and-owner-steps.md`).

**More than one app container or more than one worker.** Not built or tested; everything in the deploy package assumes one app.
Things to know before trying:
- Some limits are per process, not shared: the Argon2 concurrency slots (2) in `app/identity/passwords.py` and the export
  concurrency slot (2) in `app/account/router.py` are thread semaphores. Two processes double them.
- The throttles above are in the database, so they would still be shared. The ledger lists a global identity advisory lock that
  serialises sign-in and refresh (DB-7, P2) and a suspected lock-order deadlock between library and ledger writes; both are
  documented, not fixed. That is the first thing that limits concurrent sign-ins.
- Atlas is a one-host orchestrator with one published port per app (ledger A-4 and A-10); a second container means a second spec,
  or a load balancer in front, neither of which exists in the package.
- `docs/postgresql.md` lists what PostgreSQL mode does not support: PgBouncer, a non-`C` collation, point-in-time recovery. The
  pool is 5 plus 5 per process by default; no per-role connection limits are set (DB-7).

**A "shared rate-limit store".** Not needed for the numbers above because the counters are already in PostgreSQL. A separate store
(Redis or similar) would be a new service and a new dependency, which needs the owner's approval, and the repository gives no
measurement that says it is needed. **Proposed trigger:** revisit only if the database becomes the bottleneck for sign-ins.

**Bigger server or second server.** Beyond a resize, the repository has no multi-host design: Atlas is single-host, the backup
and restore tools assume one database, and recovery means restoring onto a new host (runbook section 6, "Disaster recovery").

**Not measured anywhere:** more than 3 concurrent users, a realistic photo library size, query cost with years of data, and the
amd64 build. Do not publish a "supports N users" claim from this document.
