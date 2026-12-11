# Connected private alpha: BeanLog Core × Brew Bench × Atlas (Phase 7E)

Status: authenticated Core **deployed and running** on this Mac (loopback only). Private
connectivity, the physical iPhone and personal-data migration are **prepared but not done**:
each needs an explicit owner approval (§9). The Phase 6 alpha (`beanlog`, unauthenticated,
volume `beanlog-alpha-data`) is untouched and stays unexposed.

## 1. What runs

| Item | Value |
|---|---|
| Atlas app | `beanlog-core` (one container, restart `unless-stopped`) |
| URL (this Mac only) | `http://127.0.0.1:8012` (published on loopback by Atlas) and `http://beanlog-core.localhost:8080` (Atlas proxy, loopback) |
| Image | `beanlog:0.2.0-d2e8a95`, built from source commit `d2e8a95`; revision label on the image; never `latest`, never reused |
| Runtime | non-root uid/gid 10001, 384 MiB, 0.5 CPU, no Docker socket, one volume |
| Volume | `beanlog-core-data` at `/data` (new; Atlas-owned, labels `atlas.managed`, `atlas.app=beanlog-core`) |
| Database | SQLite `/data/beanlog.db`, schema revision `d6a3f8c1e592` (head) |
| Timezone | `Asia/Jakarta` |
| Registration | `closed`. Accounts are created by the operator only |
| Migration mode | **off**: `BEANLOG_MIGRATE` is not in the container. It was on for the first start only |
| Readiness | `/health/ready`: database reachable **and** at the image's Alembic head |
| Specs | `deploy/atlas-beanlog-core.json` (normal), `deploy/atlas-beanlog-core-migrate.json` (initialise or migrate only) |
| Private test account | `~/.config/beanlog-core/test-account.env` (mode 0600, directory 0700, outside the repository and outside synchronized folders). Synthetic account `core-test@beanlog.test` with an empty workspace. The password is never printed or committed |

`BEANLOG_ALLOWED_HOSTS` is `127.0.0.1,localhost,beanlog-core.localhost`: any other `Host`
gets `421 host_not_allowed` on `/api`. Cookies are `Secure` (production); browsers accept
them on `http://127.0.0.1` and `*.localhost` (secure contexts) in Chrome and Firefox; Safari was not verified. The mobile app uses bearer
tokens and needs no cookie.

Names and ports checked before use: `beanlog-core`, `beanlog-core-data` did not exist; 8012
was free; 8002 (alpha), 8080 (proxy) and 9000 (controller) were left alone.

## 2. Operating it

```bash
export ATLAS_API_TOKEN="$(sed -n 's/^ATLAS_API_TOKEN=//p' ~/.config/atlas/controller.env)"
A=~/.atlas/bin/atlas
$A apps list ; $A apps inspect beanlog-core ; $A apps logs beanlog-core
$A apps restart beanlog-core                 # data and accounts persist (verified)
$A apps stop beanlog-core ; $A apps start beanlog-core
curl -s http://127.0.0.1:8012/health/ready   # {"status":"ok","database":"ok"}
```

**Operator account commands** (inside the container; the password goes through stdin):
```bash
docker exec -i beanlog-core python -m app.identity.admin status
read -rs PW; printf '%s\n' "$PW" | docker exec -i beanlog-core python -m app.identity.admin create-account --email you@example --password-stdin
read -rs PW; printf '%s\n' "$PW" | docker exec -i beanlog-core python -m app.identity.admin reset-password --email you@example --password-stdin; unset PW
docker exec beanlog-core python -m app.identity.admin disable-account --email you@example
```

**Backup** (the application must be stopped; the volume is mounted read-only in a helper
container from the same image, no network, no capabilities):
```bash
$A apps stop beanlog-core
deploy/alpha-backup.sh beanlog-core-data beanlog:0.2.0-d2e8a95 ~/beanlog-core-backups
$A apps start beanlog-core
```
The backup contains `beanlog.db`, photographs, `metadata.json` (schema revision, image id,
counts) and `SHA256SUMS`. It rotates the sync epoch in the *copy*, so a device that
restores it re-bootstraps (§5).

**Restore** (never over live data): create a new volume with the labels, restore into it,
point a copy of the spec at it, redeploy.
```bash
docker volume create --label atlas.managed=true --label atlas.app=beanlog-core beanlog-core-restored
deploy/alpha-restore.sh ~/beanlog-core-backups/beanlog-<stamp> beanlog-core-restored beanlog:0.2.0-d2e8a95
# copy deploy/atlas-beanlog-core.json, set volumes[0].name to beanlog-core-restored, then:
$A apps redeploy --file <that copy>
```
**After a restore, the live app runs on the restored volume.** Update `volumes[0].name` in *all* of
`deploy/atlas-beanlog-core.json`, `atlas-beanlog-core-migrate.json` and
`atlas-beanlog-core-tailnet.json.example` (or keep using your edited copy). A spec that still
names the old volume would silently roll the app back to pre-restore data on the next
redeploy (nothing is deleted, but it looks like data loss and phones would resync). Run this
guard before **every** redeploy; it refuses a spec whose volume differs from the running container:
```bash
deploy/core-redeploy-check.sh deploy/atlas-beanlog-core.json && $A apps redeploy --file deploy/atlas-beanlog-core.json
```
Restore ends every session (everyone signs in again) and rotates every sync epoch (every
device gets `410 epoch_changed`, bootstraps again and lists what it had acknowledged but the
server no longer has: §5).

**Schema-changing update**: stop, back up, redeploy the migrate spec with the new tag, check
readiness, redeploy the normal spec, confirm `docker inspect` shows no `BEANLOG_MIGRATE`.

**PostgreSQL** stays supported by the code (tested on 15 and 18) but is not hosted here;
see `docs/postgresql.md` §10. It is a separate milestone.

## 3. What 7E changed in the product

- **Ratings.** Brew Bench's 1–5 stars sync as their own `rating_5` (never converted to or
  from the 1–10 enjoyment). The desktop shows them read-only (brew list and review panel),
  and an edit of the review on the desktop keeps them. The server advertises
  `features: ["review_rating_5"]`; the phone sends stars only to a server that does.
- **Restore evidence and reconciliation.** The phone keeps every acknowledged brew and
  operation. After a restore it flags what the server lost; the user resends per item (§5).
- **No downloaded executable code.** Brew Bench evaluates only its bundled `engine.js`.
- **Explicit proxy trust.** The entrypoint no longer trusts `X-Forwarded-*`; see §6.

## 4. Acceptance evidence

Run on a disposable twin (`beanlog-accept`: same image, its own volume, synthetic accounts)
with the iPhone simulator through a loopback fault proxy; see the final report and
`docs/progress.md` for counts. The real Core received only readiness, login and restart
checks.

## 5. Restore reconciliation (how a missing brew is handled)

1. Backup taken. 2. The phone brews 20 g; the server deducts and acknowledges. 3. The server
is restored from the backup: the bag is whole again and the brew is gone. 4. The phone
signs in again, gets `410` with `reason: epoch_changed`, bootstraps, and flags the brew
*Tidak ditemukan di BeanLog*; nothing is resent. 5. The user chooses **resend with bag**
(one deduction), **resend without stock** (stock corrected by hand) or **keep on the phone**.
Because the resend carries the brew's own id, a brew the server does have answers
`already_exists`; double deduction is impossible. Verified live (bag 250 g → 230 g, one brew,
one consumption event).

## 6. Private connectivity (Tailscale): assessment and plan, **nothing installed**

**Assessment (2026-12-11).** Tailscale is not installed (`tailscale`/`tailscaled` absent,
no app in `/Applications`, no daemon). Core is reachable only on `127.0.0.1:8012`; the
Atlas proxy `127.0.0.1:8080` routes *every* app (including the unauthenticated alpha) and the
controller is `127.0.0.1:9000`. BeanLog needs, from a phone: HTTPS with a valid certificate
(the Release app refuses HTTP), bearer login (`client: "mobile"`), and its `Host` in
`BEANLOG_ALLOWED_HOSTS`.

**Design.** Tailscale Serve on the Mac terminates HTTPS on the tailnet name and proxies to
**one** upstream: `http://127.0.0.1:8012` (the dedicated Core host port), never `:8080`,
`:9000` or `:8002`. No Funnel, no port forwarding, no listening on a LAN or public address.

```
iPhone (tailnet) ──HTTPS 443──▶ <mac>.<tailnet>.ts.net  [Tailscale Serve]
                                   └──▶ http://127.0.0.1:8012  ──▶ container beanlog-core:8000
```

**Trusted proxy.** From inside the container, traffic that arrives through the published
host port has source `172.18.0.1` (the `atlas-network` gateway); the Atlas proxy appears as
`172.18.0.2`. Trusting only `172.18.0.1` therefore lets Tailscale Serve (via the host port)
set the client address and scheme, and does **not** trust the Atlas route. Re-measure before
use (`docker logs beanlog-core | tail`, or `docker network inspect atlas-network`) and never
use `*`: the entrypoint refuses it. With Serve in front, rate limits and lockouts are keyed
on the real tailnet client address instead of one shared address. (Anything on this Mac that
can reach `127.0.0.1:8012` can also set those headers; that is acceptable on a single-user
Mac and is the reason `Funnel` and LAN binding stay off.)

**Cookies and tokens.** Production cookies are `Secure`; over Serve's HTTPS they work in a
browser. The phone uses bearer tokens (15-minute access, rotating refresh with a 30 s grace)
stored in its Keychain; no cookie is involved.

**Exact commands (run only after approval; each marked step changes something outside this repo):**
```bash
# 0. Install the macOS app (needs your approval), then sign in (external account: yours).
# install the Tailscale macOS app from the Mac App Store or tailscale.com (not the CLI-only formula)
open -a Tailscale
TS=/Applications/Tailscale.app/Contents/MacOS/Tailscale
$TS status                           # note the MagicDNS name: <mac>.<tailnet>.ts.net

# 1. Admin console (tailnet settings, your approval): enable MagicDNS and HTTPS Certificates.
#    Put the ACL below in the policy file. Do not add a `funnel` node attribute.

# 2. Allow Core to answer on the tailnet name and trust only the host-port gateway.
cp deploy/atlas-beanlog-core-tailnet.json.example /tmp/core-tailnet.json     # edit the host name
# set volumes[0].name to the volume the running Core uses (see the guard in §2), then:
deploy/core-redeploy-check.sh /tmp/core-tailnet.json && $A apps redeploy --file /tmp/core-tailnet.json

# 3. Publish exactly one upstream on the tailnet (no --bg=false, no funnel).
$TS serve --bg --https=443 http://127.0.0.1:8012
$TS serve status                                      # must list only 443 -> 127.0.0.1:8012
$TS funnel status                                     # must say Funnel is off / empty
```

**Access-control plan (policy file).** Only your own devices may reach the Mac, only on 443:
```json
{
  "acls": [
    {"action": "accept", "src": ["autogroup:member"], "dst": ["autogroup:self:443"]}
  ]
}
```
(Remove the default allow-all rule. Other devices, other users and every other port are denied.
Enable device approval or key expiry if you want a bound on a lost phone.)

**Verification after approval** (all from the Mac unless noted):
```bash
curl -sS https://<mac>.<tailnet>.ts.net/health/ready            # valid certificate, no -k
curl -sS -o /dev/null -w '%{http_code}\n' https://<mac>.<tailnet>.ts.net/api/v1/coffees   # 401
curl -sS --max-time 3 http://<mac-lan-ip>:8012/ ; echo $?                                  # refused
for p in 8012 8002 8080 9000; do lsof -nP -iTCP:$p -sTCP:LISTEN; done   # every one: 127.0.0.1 only
$TS serve status ; $TS funnel status
# From the iPhone on cellular + Tailscale: open https://<mac>.<tailnet>.ts.net/ (sign-in page);
# with Tailscale off it must not load.
```
Things to know before approving: enabling HTTPS certificates publishes `<mac>.<tailnet>.ts.net`
in public Certificate Transparency logs (the name, not any content); `autogroup:self` covers
only devices signed in as you and not tagged devices; and the ACL is the second line of
defence, the first being that nothing but `127.0.0.1:8012` is ever published.

Never expose: the Atlas proxy (`:8080`), the controller (`:9000`), the alpha (`:8002`), any
database or the Docker socket.

## 7. Physical iPhone: installation procedure (**not performed**)

State found (read-only): Xcode 26.3; one valid *Apple Development* identity; a **free
Personal Team** (provisioning profiles last 7 days; 10 new App IDs per 7 days); the phone is
known to Xcode but was not connected. Nothing was installed, read or changed on it.

**Isolation.** Keep the production bundle id `com.kiigung.brewbench` for the real app and
install the first connectivity test as a **separate development build**:
`com.kiigung.brewbench.dev`, display name **Brew Bench Dev**. A different bundle id gives it its own
sandbox (Application Support, UserDefaults, SwiftData stores) and its own Keychain access
group (`<TeamID>.com.kiigung.brewbench.dev`), so it cannot read the real app's data or
tokens, and the real app cannot read its. The real app is not uninstalled or overwritten.
Preserving the bundle id alone does **not** preserve data if the signing identity or team
changes, which is why the migration (§8) is an export/import, never an in-place upgrade.

```bash
cd ~/brew-bench/iOS            # after the owner merges feature/phase-7e-connected-alpha
xcodegen generate
# 1. Plug in the phone, unlock it, trust this Mac, enable Developer Mode (Settings > Privacy & Security).
# 2. Open Xcode > Settings > Accounts: confirm the Personal Team. Then:
open BrewBench.xcodeproj
#    Target BrewBench > Signing & Capabilities: Automatically manage signing, Team = Personal Team.
#    Edit scheme > Run > Build Configuration = Release (no debug hooks; https only).
#    Build Settings (or the command line below): PRODUCT_BUNDLE_IDENTIFIER = com.kiigung.brewbench.dev,
#    BB_DISPLAY_NAME = "Brew Bench Dev".
# Command line equivalent (-allowProvisioningUpdates lets Xcode register the dev App ID on your account):
xcodebuild -project BrewBench.xcodeproj -scheme BrewBench -configuration Release \
  -destination 'platform=iOS,name=<your phone name>' \
  PRODUCT_BUNDLE_IDENTIFIER=com.kiigung.brewbench.dev BB_DISPLAY_NAME="Brew Bench Dev" \
  -allowProvisioningUpdates build
```
**Verify before running anything:**
```bash
APP=$(find ~/Library/Developer/Xcode/DerivedData -path '*Release-iphoneos/BrewBench.app' -maxdepth 6 | head -1)
codesign -dv --entitlements - "$APP" 2>&1 | grep -E 'Identifier|TeamIdentifier|application-identifier|keychain-access-groups'
# expect application-identifier <TeamID>.com.kiigung.brewbench.dev and a keychain group with that id only
```
Then on the phone: trust the developer profile (Settings > General > VPN & Device
Management), open **Brew Bench Dev**, Akun → BeanLog → server `https://<mac>.<tailnet>.ts.net`
(only after §6 is approved and verified), sign in with the *test* account, and exercise:
register a coffee and bag on the desktop, see it on the phone, brew offline with the phone
in airplane mode, reconnect, check 230 g remaining (for a 250 g bag, 20 g dose). The 7-day
profile limit means the dev build stops launching after a week until rebuilt; it holds only
test data. Removing it (long-press → Remove App) deletes only its own container and Keychain
items.

Not done on purpose: no TestFlight, no App Store, no install, no read of existing data.

## 8. Migrating your existing Brew Bench history (**not performed**)

Goal: the history in your real app (`com.kiigung.brewbench`, legacy store) becomes BeanLog
*historical observations*: original ids, ratings, notes, tags and times preserved; never a
bag, a quantity, a price or a stock deduction. The tool is `scripts/bb_migration.py`
(standard library only; rehearsed on the synthetic fixture only).

1. **Export, by you.** In the real app: Akun → Cadangan (backup export) → AirDrop/Files to this
   Mac, into a private folder outside synchronized folders (for example `~/beanlog-migration/`).
   The tool never touches the phone.
2. **Backup verification.**
   `python3 scripts/bb_migration.py inspect ~/beanlog-migration/export.json` prints record
   counts (beans, brews, deleted brews, favourites), rating distribution, first/last brew,
   duplicate or missing ids, roaster texts, and the file and content SHA-256, and writes
   `export.manifest.json`. Compare the counts with what the app shows. Copy the export and
   manifest to a second place (external disk): that is your rollback evidence. The original
   data on the phone is never modified by any step.
3. **Matching decisions.** Nothing is matched automatically. For a bean that already exists
   in BeanLog, list `"<bean id>": "<existing coffee id>"` in a `matches.json` (`coffee_matches`);
   for a roaster text that already exists, `"<text>": "<roaster id>"` (or `"new"`) in
   `roaster_matches`. The dry run prints `roaster_match_suggested` warnings to help you decide.
4. **Dry run.** `bb_migration.py dry-run export.json --server https://… --email … [--matches matches.json]`
   prints the full report (counts, errors, warnings) and writes nothing.
5. **Commit.** `bb_migration.py commit … --confirm <first 12 chars of content_sha256>` repeats the
   dry run, refuses on errors (unless you pass `--skip-invalid` deliberately) and imports in one
   atomic transaction. Cancel before this step and nothing exists on the server. A second run
   reports `no_changes` (idempotent on the source ids); a record changed in the source since
   is reported `changed_in_source` and left as first imported.
6. **Verification.** `bb_migration.py verify …` checks that every non-deleted brew is present
   exactly once as a historical observation (original id kept in `source.source_id`), that every
   rating equals the original 1–5 value (0 = unrated), and that nothing is `pending` or deducted.
   Also compare Inventory: no bag appeared, no stock changed.
7. **Recovery.** Before step 5 take a Core backup (§2). If something is wrong: restore it into
   a new volume (§2). Imported rows cannot be edited or deleted through the app by design, so
   restore is the rollback.
8. **After.** Only then connect the real app (not the dev build) to BeanLog; sign-in uploads
   nothing, and its in-app import is the same atomic, idempotent endpoint (duplicates detected
   by source id).

Historical brews never deduct inventory; coffees from an export have no bag until *you*
register a real one.

## 9. Owner approvals still required

1. Install Tailscale, sign in, change tailnet settings (MagicDNS, HTTPS certificates, ACL),
   then publish `tailscale serve` (§6). The tailnet host name goes into the Core spec.
2. Install anything on the physical iPhone, including the dev build (§7).
3. Read or export your real Brew Bench data, and run the migration against Core (§8).
4. Merge the Phase 7E branches into the main branches (BeanLog `main`, Brew Bench `main` is
   already merged for the Phase 7D line; the 7E branch is not).
5. Any push, remote, TestFlight or App Store step. None was taken.

## 10. Known limitations

- Core listens on loopback only; it is reachable from the phone only after §6.
- SQLite single-writer; one Core container. PostgreSQL hosting is deferred.
- Argon2/lockout: five failed sign-ins per 15 minutes lock an account (per-client limits
  need the trusted proxy of §6 to be per device).
- No background sync on the phone; sync runs while the app is open.
- Brew Bench's legacy Vapor server still serves `/v1/engine`; no client uses it.
- Stock resolution of conflicts happens on the desktop (Brewing Lab → Mobile & import).
- The phone's restore-review sheet was verified by hermetic tests and by the live restore
  round trip at the data level; its screen was not inspected visually on a device.
- Personal Team signing: the dev build expires after 7 days.
- A phone star edit on a brew whose stock conflict was later resolved updates the observation,
  not the new brew's review the desktop shows; deleting a review on the desktop also removes
  the phone's stars (same behaviour as every other review field).
- Restore reconciliation flags only after `epoch_changed` / `ahead_of_server` rebuilds (an
  older server with no reason counts as a restore). After compaction (`below_floor`) a brew
  deleted on the desktop is never offered for resending. A resend leaves out a saved recipe
  version, grinder or brewer created after the backup.
- Not verified: a Phase 7D workspace store opened by the 7E build (all new properties are
  optional or defaulted, i.e. a lightweight SwiftData migration, but no on-disk 7D store was
  opened). Only synthetic simulator stores exist from 7D; the real device has none.
