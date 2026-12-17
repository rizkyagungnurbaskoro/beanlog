# Personal alpha onboarding and operations (Phase 7E.1)

Scope: daily personal use of BeanLog Core + Brew Bench Dev. No Phase 7F features. Reuses the
Phase 7E tooling (`docs/connected-alpha.md`). Address: `https://<MAC>.<TAILNET>.ts.net` (yours is the host in `BEANLOG_ALLOWED_HOSTS` of `~/.config/beanlog-core/atlas-beanlog-core-tailnet.json`; it is kept out of Git).

## 1. Onboarding: your personal account (do these in order)

The synthetic account `core-test@beanlog.test` and its workspace stay as they are, for regression
tests. Nothing is copied from it. Registration stays closed; you create the account as operator.

1. **Create the account** in **Terminal.app** (needs a hidden prompt; the `!` prompt in Claude Code has no TTY):
   ```bash
   cd ~/Developer/personal/BeanLog/beanlog && deploy/core-account.sh YOUR-EMAIL
   ```
   Type the password twice (hidden). Use a password manager. The password is read on stdin, passed
   to the container on stdin, and never printed, logged, put in an argument or written to a file.
   It ends by printing `accounts: 2`.
2. **Sign in on the Mac:** open the address above in the browser and sign in. The workspace is empty.
3. **Sign out of the synthetic account on the phone:** Brew Bench Dev → Akun → BeanLog → **Keluar dari BeanLog**.
   Never tap **Hapus data BeanLog dari HP ini** / **Ya, hapus dari HP ini** for it: sign-out keeps the
   local synthetic copy and any unsent changes, which is what you want for later regression tests.
4. **Sign in with the personal account** (server address above). Expect an empty app: no
   "Tester Beans", no bag, no brews.
5. **Switch check (BeanLog Web and Brew Bench Dev).** On the Mac browser sign out and in again as the
   synthetic account, then back as yours: each shows only its own data. On the phone, repeat with
   *Keluar dari BeanLog* → sign in as the other account: the pending count, coffees and sign-in
   belong to the account you are in; switching back restores the other account's copy untouched.
   Then run `deploy/core-workspaces.sh` (counts only): your workspace shows its own numbers, the
   synthetic one still has 1 coffee, 1 bag, 1 brew, 1 roaster.
6. Create your first real coffee and bag on the Mac, see it on the phone, brew once. Do not add
   fictional data to your workspace.

Isolation (by design, covered by `BeanLogTests`): each store lives in its own directory keyed by
(server, account, workspace), with an owner file that refuses a mismatch; refresh/access tokens
are stored per workspace key in the Keychain; the outbox is part of the workspace store; sign-out
deletes only that account's tokens. Server-side, every request is bound to the caller's workspace.

## 2. Daily use

- The phone works offline and sends its queue when Core is reachable. Sync runs while the app is open.
- Turn Tailscale on, on the phone, when away from home Wi-Fi.
- `deploy/core-status.sh` (read-only) shows everything: Docker, Core, HTTPS, Serve/Funnel, listeners,
  backup age (fails after 36 h), launchd agents.

## 3. Startup, power and shutdown

### 3.1 What starts by itself
| Step | Mechanism | Set up by |
|---|---|---|
| 1 Docker Desktop | login item (**you** switch it on, §3.4) | owner |
| 2 BeanLog Core + Atlas proxy | Docker restart policy `unless-stopped`, as soon as Docker is up | already in place |
| 3 Tailscale + Serve | login item (**you** switch it on, §3.4); the Serve config is stored by Tailscale | owner |
| 4 Atlas controller | launchd agent `local.beanlog.atlas-controller`: waits up to 10 min for Docker, exits quietly if a controller is already listening on 9000 (no duplicates), otherwise starts it | `deploy/install-ops.sh` |
| 5 Scheduled backup | launchd agent `local.beanlog.backup` (§5) | `deploy/install-ops.sh` |
| 6 Keep awake on AC | launchd agent `local.beanlog.keep-awake-on-ac` (§3.2) | `deploy/install-ops.sh` |

Core does not depend on the controller: Docker restarts it. The controller is needed only to stop,
start or redeploy apps and for backups (which stop Core for about 10 s). Docker is a per-user app, so
nothing runs until you have logged in (with FileVault, after the disk password and your login).
Automatic login is not enabled and not recommended.

### 3.2 Power policy
`caffeinate -s` (agent `local.beanlog.keep-awake-on-ac`) prevents **system** sleep only while the Mac is on
AC power. The display still sleeps (your 10 minute setting stays), on battery the Mac sleeps as usual,
and nothing changes in Energy settings, thermal behaviour or security. Closed-lid operation is not
attempted: with the lid closed and no external display the Mac sleeps, and Core is then unreachable until
it wakes. Your current AC setting is "sleep after 1 minute idle", so without this agent the Mac would nap
within a minute of idle time and the phone could not sync.

### 3.3 Owner-coordinated restart check
1. Run `deploy/core-status.sh` (expect `ALL CHECKS PASSED`).
2. Apple menu → **Restart**. Log in (and give the FileVault password first if asked). Do not open anything.
3. Wait about 3-5 minutes, then tell me. I check, read-only: Docker, Core healthy and its uptime, the
   HTTPS address, Serve, a single Atlas controller, the agents, the backup log, and that Core's data is
   unchanged. Manual fallback if something is missing: open Docker Desktop, wait for "running", open
   Tailscale, then `launchctl kickstart -k gui/$(id -u)/local.beanlog.atlas-controller`.

### 3.4 Login items you switch on (one click each)
- **Docker Desktop:** the whale icon → Settings (gear) → General → **Start Docker Desktop when you sign in**.
  (Currently off.)
- **Tailscale:** the menu-bar icon → Settings → **Start at login** (also keep "Connected" on). Tailscale
  keeps the connection and the Serve configuration across restarts.
Reverse: switch the same toggles off.

### 3.5 Safe shutdown or restart
Just shut down or restart the Mac. Docker stops Core gracefully (SIGTERM, SQLite closes) and, because
Core has not been stopped by hand, starts it again when Docker starts. Optional: `deploy/core-backup.sh`
first. **Do not** use `atlas apps stop beanlog-core` before shutting down: a hand-stopped container stays
stopped after the next boot until you run `atlas apps start beanlog-core`. Backups stop and start Core
themselves.

Health commands: `deploy/core-status.sh`, `curl -s http://127.0.0.1:8012/health/ready`,
`curl -s https://<MAC>.<TAILNET>.ts.net/health/ready`, `docker logs --tail 50 beanlog-core`,
`deploy/core-workspaces.sh`.

## 4. Installing, inspecting and removing the launchd agents
```bash
cd ~/Developer/personal/BeanLog/beanlog
deploy/install-ops.sh install all        # or: backup | controller | awake
deploy/install-ops.sh status
deploy/install-ops.sh uninstall all      # or one of them; keeps logs, backups and state
```
Agents are user agents (`~/Library/LaunchAgents/local.beanlog.*.plist`), no sudo. The scripts they run
are copies in `~/.local/share/beanlog-ops` (macOS does not let launchd jobs read `~/Desktop` without a
privacy grant): re-run `install` after changing the repository.

## 5. Backups

**Automatic:** daily at **03:00 Asia/Jakarta**. This Mac is on Kuala Lumpur time (+08), so launchd fires at
04:00 local, and the script itself decides "due" in Jakarta time, so it stays right if the Mac's time zone
changes. Every 15 minutes and at every login the job re-checks: if no backup newer than the latest 03:00
Jakarta exists (Mac asleep or off at 03:00), it runs as soon as the Mac is up. Not due: it exits silently.
- **Consistency:** Core is stopped, database and photographs are copied together, Core is started again
  (about 10 s). A marker file lets the next run start Core if a run was killed in between; the exit
  handler restarts it on any failure. A lock prevents overlapping runs.
- **Verification (every backup):** folder mode 700, database 600; SHA-256 of the database and every photo;
  `metadata.json`; `PRAGMA integrity_check` inside the Core image with no network. A backup that fails is
  renamed `FAILED-beanlog-…`, never counted and never deleted.
- **Retention (scheduled folder only):** newest backup of each of the last 7 days, 4 weeks and 3 months
  (Jakarta calendar, at most 14 kept). Only verified backups are ever deleted, the newest verified
  backup is always kept, nothing is pruned after a failed run, and only directories named
  `beanlog-YYYYMMDDTHHMMSSZ` inside `scheduled/` are considered.
- **Where:** `~/beanlog-core-backups/scheduled/` (mode 700). Your earlier manual backups in
  `~/beanlog-core-backups/` and `~/beanlog-backups/` are never touched by retention.
- **Log:** `~/Library/Logs/beanlog-core-backup.log` (rotated at 1 MB, 3 kept), `…launchd.log` for launchd
  output. No credentials are written; the Atlas token is read from its 0600 file and never printed.
- **Not configured:** any cloud or off-machine copy. Copy a backup to an encrypted disk yourself; one
  copy on the same Mac does not survive losing the Mac. Time Machine includes the folder.

**Manual:** `deploy/core-backup.sh` (folder `~/beanlog-core-backups`, no pruning),
`deploy/core-backup.sh --scheduled` (acts as the job; does nothing unless due),
`launchctl kickstart gui/$(id -u)/local.beanlog.backup`.
**Verify any backup:** `deploy/core-backup-verify.sh <dir>`.
**Prove it restores** (isolated scratch volume, removed afterwards; never the live volume):
`deploy/core-restore-test.sh <backup dir>`.
**Failure recovery:** read the log tail. Core stopped and not coming back: `atlas apps start beanlog-core`
(the next backup run does this itself), then `deploy/core-status.sh`. "Docker/controller not running" at
login is only a warning and retried. A `FAILED-…` folder means the copy did not verify: the live data is
unaffected; run `deploy/core-backup.sh` again and look at the reason in the log.
**Restore a backup into service** (never over live data): `docs/connected-alpha.md` §2 and §5:
`docker volume create --label atlas.managed=true --label atlas.app=beanlog-core <new>`,
`deploy/alpha-restore.sh <backup> <new> beanlog:0.2.0-d2e8a95`, point a copy of
`~/.config/beanlog-core/atlas-beanlog-core-tailnet.json` at `<new>`, `deploy/core-redeploy-check.sh <spec>`,
`atlas apps redeploy --file <spec>`. Everyone signs in again and phones re-bootstrap.

## 6. Renewing Brew Bench Dev (Personal Team, every 7 days)

The installed profile expires **2026-12-18 23:20 UTC**. After that the app will not launch; its data stays.
Renewal installs the same bundle id and team **over** the app (SwiftData, Keychain and credentials are kept).
It never uninstalls. Never delete the app to "fix" signing.
```bash
cd ~/Developer/personal/brew-bench   # main checkout or ~/Developer/personal/brew-bench-worktrees/phase-7e
export DEVELOPMENT_TEAM=<your Apple team id>   # Xcode > Settings > Accounts; keep it in your shell profile, not in Git
iOS/Tools/renew-dev-app.sh --check   # phone found? app installed? profile expiry of the last build
iOS/Tools/renew-dev-app.sh           # phone plugged in and unlocked: build, verify ids, install over
```
Xcode keeps the existing profile until it is near expiry: renew on the last day or two, or after expiry
(calendar reminder on 2026-12-17). Afterwards open the app: you must still be signed in with your data. If it
says *Untrusted Developer*: Settings → General → VPN & Device Management → Trust. If Xcode asks for a new
sign-in or the team differs, stop and ask: a different team is a different app identity.

## 7. Phase 6 alpha: retired (2026-12-12)
The unauthenticated `beanlog` app (image `beanlog:0.1.0-6443f3c`, port 8002, route `beanlog.localhost`) held
only fictional data (one "Fictional Alpha Lot", 1 roaster, 1 bag, 1 brew, 1 photo). It was **stopped** (Atlas
removed its route: `beanlog.localhost` now answers 404, port 8002 is closed) after a verified archival backup
`~/beanlog-backups/beanlog-20261211T235252Z` (database and photo checksums verified). Nothing depends on it.
The Atlas app record and the volume remain. Restart it only if ever needed: `atlas apps start beanlog`
(never expose it). Nothing was deleted.

Volumes: `beanlog-core-data` (live Core), `beanlog-alpha-data` (retired alpha, preserved),
`atlas-persist-test-data` (older Atlas test volume, untouched). Backups: `~/beanlog-core-backups/`
(manual and `scheduled/`), `~/beanlog-backups/` (Phase 6 alpha: 2026-12-09 and the archival one above).

## 8. macOS changes made and how to reverse them
| Change | Reverse |
|---|---|
| Tailscale installed; Serve on 443 → 127.0.0.1:8012; tailnet ACL rule (7E) | `tailscale serve --https=443 off`; remove the ACL rule; uninstall Tailscale |
| LaunchAgent `local.beanlog.backup` | `deploy/install-ops.sh uninstall backup` |
| LaunchAgent `local.beanlog.atlas-controller` | `deploy/install-ops.sh uninstall controller` |
| LaunchAgent `local.beanlog.keep-awake-on-ac` | `deploy/install-ops.sh uninstall awake` |
| Files: `~/.local/share/beanlog-ops`, `~/.local/state/beanlog-backup`, logs in `~/Library/Logs/beanlog-core-backup*.log`, `~/.atlas/controller-launchd.log` | removed or left by `uninstall all` (state and logs stay; delete by hand if wanted) |
| Docker Desktop and Tailscale "start at login" | you switch them (§3.4); switch off to reverse |
| **Not changed:** Energy/pmset settings, login items other than the above, Docker settings, firewall, automatic login | – |

## 9. Limitations and deferred issues

**Phase 7F blocker (iOS 17 failed-save rollback).** On an iOS 17.4 simulator two hermetic tests fail:
`BeanLogOutboxTests.testFailedSaveLeavesNothingBehind` and
`BeanLogSyncTests.testPersistenceFailureNeitherAppliesPageNorAdvancesCursor`: after an injected save failure
`ModelContext.rollback()` leaves the unsaved inserts visible (pending outbox rows and a sync page that
should not have applied). They pass on iOS 18.2 and 26.3. The deployment target stays at iOS 17.0; the tests
are **not** skipped or weakened and the target is not raised. Your phone runs 18.3.1 and is not affected.
Phase 7F must first establish the cause (an iOS 17 SwiftData behaviour difference or a defect in the
writer/coordinator rollback) and fix it, or decide the minimum OS with evidence, before any feature work.

| Issue | Impact |
|---|---|
| Phone sync only while the app is open | An offline brew sends when you next open the app online. |
| Stock conflicts are resolved on the desktop (Brewing Lab → Mobile & import) | Rare. |
| Star edit after a stock conflict resolution updates the observation, not the new brew's review | Cosmetic. |
| Restore reconciliation: after compaction a deleted brew is never offered for resending; a resend omits a recipe version/grinder/brewer made after the backup | Only after a restore. |
| First real brew showed a 2 s brew time when the timer was barely used | Look again with a real timer (feedback template). |
| iPhone Safari (not the Mac browser) not exercised | Use the Mac browser for the desktop UI. |
| Weekly Personal Team renewal | §6. |
| SQLite, one container; PostgreSQL deferred | Fine for one user. |
| Legacy Brew Bench Vapor `/v1/engine` still served, unused | None. |
| Backups live on this Mac only; the Mac must be awake and logged in | Copy backups off-machine yourself. |
| Controller probes show as "rejected request" lines in `~/.atlas/controller.log` | Harmless: unauthenticated health pings. |
| Old Brew Bench on-device history was abandoned by decision (2026-12-12) | Fresh start; nothing is migrated. |

## 10. Outstanding owner actions and decisions
1. **Create your personal account** (§1) and run the switch check; I cannot do this for you.
2. **Switch on** Docker Desktop and Tailscale "start at login" (§3.4), then the coordinated restart (§3.3).
3. **Renew Brew Bench Dev** before 2026-12-18 (§6).
4. Copy backups somewhere off this Mac (no cloud is configured).
5. Deferred by decision: paid Apple Developer account; GitHub push and historical-attribution cleanup (a
   separate publication-readiness and security review); Phase 7F including the iOS 17 blocker.

Feedback: `docs/personal-alpha-feedback.md`.
