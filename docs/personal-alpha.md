# Personal alpha onboarding and operations (Phase 7E.1)

Scope: daily personal use of BeanLog Core + Brew Bench Dev. No Phase 7F features. Reuses the
Phase 7E tooling (`docs/connected-alpha.md`). Address: `https://rizkys-macbook-pro.tail382259.ts.net`.

## 1. Onboarding: your personal account (do these in order)

The synthetic account `core-test@beanlog.test` and its workspace stay as they are, for regression
tests. Nothing is copied from it. Registration stays closed; you create the account as operator.

1. **Create the account** in **Terminal.app** (needs a hidden prompt; the `!` prompt in Claude Code has no TTY):
   ```bash
   cd ~/Desktop/BeanLog/beanlog && deploy/core-account.sh YOUR-EMAIL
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
5. Create a first real coffee and bag on the Mac, see it on the phone, brew once.

Isolation (by design, covered by `BeanLogTests`): each store lives in its own directory keyed by
(server, account, workspace), with an owner file that refuses a mismatch; refresh/access tokens
are stored per workspace key in the Keychain; the outbox is part of the workspace store; sign-out
deletes only that account's tokens. Server-side, every request is bound to the caller's workspace.

## 2. Daily use

- Keep the Mac awake and plugged in while you want phone sync (sleep stops Core, §3). The phone
  works offline and sends its queue when Core is reachable. Sync runs while the app is open.
- Turn Tailscale on, on the phone, when away from home Wi-Fi.
- Run `deploy/core-status.sh` any time something looks wrong (read-only).

## 3. Start, check, stop

**Start after a Mac restart** (the order matters):
1. Log in. Open **Docker Desktop** and wait until it says running. `beanlog-core` and the Atlas proxy
   restart themselves (`restart: unless-stopped`).
2. **Tailscale**: the menu-bar icon must show connected. Serve persists across restarts.
3. **Atlas controller** (only needed to stop, start, redeploy or back up; Core serves without it).
   It is started by hand:
   ```bash
   set -a; . ~/.config/atlas/controller.env; set +a
   nohup ~/.atlas/bin/atlas-controller >> ~/.atlas/controller.log 2>&1 &
   ```
4. `cd ~/Desktop/BeanLog/beanlog && deploy/core-status.sh` → expect `ALL CHECKS PASSED`.

Optional, **your decision** (changes your Mac's settings; not done): Docker Desktop → Settings →
General → *Start Docker Desktop when you sign in* (currently off); Tailscale → *Launch at login*;
System Settings → Battery/Energy → keep the Mac awake on power.

**Safe shutdown:**
```bash
cd ~/Desktop/BeanLog/beanlog
deploy/core-backup.sh                      # optional but recommended; stops and restarts Core itself
set -a; . ~/.config/atlas/controller.env; set +a
~/.atlas/bin/atlas apps stop beanlog-core  # graceful stop; the database is closed cleanly
```
then quit Docker Desktop and shut the Mac down. Do not power off with Core running unless you
must; SQLite recovers, but a stop is cleaner. Stopping Tailscale is not needed.

**Health commands:** `deploy/core-status.sh` (everything), `curl -s http://127.0.0.1:8012/health/ready`,
`curl -s https://rizkys-macbook-pro.tail382259.ts.net/health/ready`,
`docker logs --tail 50 beanlog-core`, `docker exec beanlog-core python -m app.identity.admin status`.

## 4. Backup and recovery

```bash
deploy/core-backup.sh                       # ~10 s of downtime; always restarts Core
deploy/core-backup-verify.sh ~/beanlog-core-backups/beanlog-<stamp>   # re-check any backup later
```
- Covers the database **and photographs** (`photos/`), schema revision and image id (`metadata.json`).
- Reads the volume and image from the running container, so a restored volume is honoured.
- Access: `~/beanlog-core-backups` and each backup are mode 700, the database 600; the verify script
  fails if not. Checksums: SHA-256 in `SHA256SUMS`, checked after every backup.
- Outside Git and outside iCloud/Documents. Time Machine includes the folder (encrypted if your
  Time Machine disk is). Copy a backup to a second disk or encrypted storage yourself; one copy on
  the same Mac is not a disaster plan.
- Take one before every redeploy, schema update, restore, and the future data migration.
- **Not scheduled.** A scheduled job (launchd) needs your approval (§7).
- **Recover** (never over live data; verified on 2026-12-12 with a scratch volume, integrity ok, then removed):
  `docs/connected-alpha.md` §2 (Restore) and §5. In short: `docker volume create --label atlas.managed=true --label atlas.app=beanlog-core <new>`,
  `deploy/alpha-restore.sh <backup> <new> beanlog:0.2.0-d2e8a95`, point a copy of the live spec
  (`~/.config/beanlog-core/atlas-beanlog-core-tailnet.json`) at `<new>`, run
  `deploy/core-redeploy-check.sh <spec>`, then `atlas apps redeploy --file <spec>`. Everyone signs in
  again; phones re-bootstrap and list brews they had sent that the backup lacks (§5).

## 5. Renewing Brew Bench Dev (Personal Team, every 7 days)

The profile of the installed build expires **2026-12-18 23:20 UTC**. After that the app will not
launch; its data stays on the phone. Renewal installs the same bundle id and team **over** the app,
so SwiftData and the Keychain are kept. It never uninstalls. Never delete the app to "fix" signing.

1. Plug the phone in by cable, unlock it, keep it on the Home Screen.
2. ```bash
   cd ~/brew-bench && git switch main      # or the worktree that holds the merged Phase 7E code
   iOS/Tools/renew-dev-app.sh --check      # shows the phone, the installed app and the profile expiry
   iOS/Tools/renew-dev-app.sh              # builds Release, verifies ids, installs over
   ```
3. Open the app: you must still be signed in, with your coffees and any pending count unchanged.
- Xcode keeps the existing profile until it is near expiry, so renew on the last day or two
  (put a calendar reminder 1 day before), or any time after it expired. If it says *Untrusted
  Developer*: Settings → General → VPN & Device Management → Trust.
- If Xcode asks you to sign in or the team changes, stop: a different team means a different
  Keychain group and a different app identity; do not proceed without checking.
- A paid Apple Developer account (decision §7) lifts the 7-day limit.

## 6. Deferred issues (known, not fixed in 7E.1)

| Issue | Impact |
|---|---|
| iOS 17.x: `testFailedSaveLeavesNothingBehind` and `testPersistenceFailureNeitherAppliesPageNorAdvancesCursor` fail on an iOS 17.4 simulator (`ModelContext.rollback()` leaves unsaved inserts visible). Pass on 18.2 and 26.3. Deployment target is 17.0. | Your phone is iOS 18.3.1, so unaffected. Failed-save recovery on iOS 17 is unverified. Fix later: raise the target to 18 or rework the rollback. |
| Phone sync only while the app is open | An offline brew sends when you next open the app online. |
| Stock conflicts are resolved on the desktop (Brewing Lab → Mobile & import) | Rare; the phone shows the brew as pending a decision. |
| Star edit after a stock conflict resolution updates the observation, not the new brew's review | Cosmetic mismatch. |
| Restore reconciliation: after compaction a deleted brew is never offered for resending; a resend omits a recipe version/grinder/brewer made after the backup | Only after a restore. |
| First real brew showed a 2 s brew time when the timer was barely used | Needs a look if it recurs with a real timer (feedback template). |
| iPhone Safari (as opposed to the Mac browser) was not exercised | Use the Mac browser for the desktop UI. |
| SQLite, one container, one writer; PostgreSQL deferred | Fine for one user. |
| Legacy Brew Bench Vapor `/v1/engine` still served, unused | None. |
| Phase 6 unauthenticated alpha (`beanlog`, port 8002, loopback) still running | Loopback only; retire it when you decide (§7). |
| The original Brew Bench app was uninstalled by you on 2026-12-12 | Its on-device history is gone unless you have a phone backup (§7). |

## 7. Decisions for you

1. **Old Brew Bench history:** restore it from a phone backup taken before the uninstall (a full restore
   overwrites the phone's current state) or abandon it. Migration into Core (`docs/connected-alpha.md` §8)
   needs an export file, and your explicit approval before anything is read.
2. **Scheduled backups:** approve a launchd job (for example daily at 03:00, Mac must be awake) or keep manual.
3. **Auto-start** of Docker Desktop and Tailscale at login, and Mac sleep settings (§3).
4. **Retire** the Phase 6 alpha app and its `beanlog-alpha-data` volume (stop only; the volume is kept until you say).
5. **Paid Apple Developer account / TestFlight** to remove the weekly renewal.
6. **Git:** push to a remote, and cleanup of the historical Claude author/co-author commits in Brew Bench
   (`docs/git-attribution-audit.md`); neither is done.
7. **iOS 17** support: raise the deployment target or fix the rollback behaviour.

Feedback: `docs/personal-alpha-feedback.md`.
