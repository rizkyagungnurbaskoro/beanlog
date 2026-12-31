# BeanLog invited beta on the owner Mac (phase 1)

**Status: Proposed operating runbook.** Phase 1 hosts up to six invited people on the owner's Mac, reachable only
through a private Tailscale tailnet. Phase 2, a paid VPS, is separate. This guide uses the existing Atlas Core,
Tailscale Serve, launchd and backup tooling; it does not deploy anything or change the live personal-alpha spec.

Repository evidence for the single-user Core setup is in `docs/connected-alpha.md` and `docs/personal-alpha.md`.
**Not verified for this runbook:** six-person use, the invited-user tailnet policy below, an off-Mac copy, a real
invited phone/laptop, and a full reboot. Those steps are marked **Proposed** and must be rehearsed before invitations.
No command in this document was run while writing it.

## 1. Boundary and names

```text
invited phone/laptop -- HTTPS 443, tailnet only --> Tailscale Serve on the Mac
                                                    `--> http://127.0.0.1:8012
                                                          `--> beanlog-core:8000 --> /data (SQLite + photos)
```

- **Tailscale Serve only. Never enable Funnel.** Funnel exposes a service to the public internet and is not an
  approved phase-1 access path. Do not add router port forwarding, LAN listeners, a public DNS record, or a cloud
  tunnel. Serve only the dedicated Core port, never Atlas proxy `:8080`, controller `:9000`, old alpha `:8002`, a
  database, or the Docker socket.
- Each person gets a distinct Tailscale identity and a distinct BeanLog account. Do not share the owner's Tailscale
  login or BeanLog password. BeanLog registration is invite-only; an invite creates a separate, initially empty
  workspace. Six is an **operator-enforced cap**, not a limit enforced by the application.
- Keep the real tailnet host name out of Git. Below, `<HOST>` means `MAC-NAME.TAILNET-NAME.ts.net`, without brackets
  when it appears inside a URL or JSON value. The live spec remains
  `~/.config/beanlog-core/atlas-beanlog-core-tailnet.json` (private, outside the repository).
- Enabling Tailscale HTTPS certificates publishes the host name in public Certificate Transparency logs. This reveals
  the name, not BeanLog content. See the residual local-proxy trust warning in `docs/connected-alpha.md` §6.

From the repository root on the Mac, set shorthand without printing the Atlas token:

```bash
export ATLAS_API_TOKEN="$(sed -n 's/^ATLAS_API_TOKEN=//p' ~/.config/atlas/controller.env)"
A="$HOME/.atlas/bin/atlas"
TS=/Applications/Tailscale.app/Contents/MacOS/Tailscale
SPEC="$HOME/.config/beanlog-core/atlas-beanlog-core-tailnet.json"
"$A" apps list
"$TS" status                         # note this Mac's MagicDNS name, <HOST>
```

The Atlas controller must be running for management commands and backups. Core itself keeps serving without it.

## 2. Build and configure the image

Use a reviewed source revision and a unique tag. Never use `latest` or reuse a tag; retain the previous image for
rollback. Building on the Mac uses its Docker Desktop daemon, not the disposable Colima test daemon.

```bash
IMAGE="beanlog:beta1-$(git rev-parse --short HEAD)"
docker build -t "$IMAGE" .
```

For an existing Core installation, edit the **live tailnet spec**, not `deploy/atlas-beanlog-core.json`: the latter
would drop the tailnet host and forwarded-address setting. If starting from the example, copy it to the private path,
set the real host and existing volume, and restrict its permissions:

```bash
install -d -m 700 "$HOME/.config/beanlog-core"
cp deploy/atlas-beanlog-core-tailnet.json.example "$SPEC"
chmod 600 "$SPEC"
```

Set `image` to `$IMAGE`, preserve `volumes[0].name` as the volume actually used by Core (normally
`beanlog-core-data`), and check every value below against `backend/app/core/config.py` and `deploy/entrypoint.sh`:

| JSON environment name | Required value / reason |
|---|---|
| `BEANLOG_ENV` | `production`: production validation and Secure cookies. Do not disable cookie security on HTTPS. |
| `BEANLOG_DATA_DIR` | `/data`: the mounted persistent volume. |
| `BEANLOG_DATABASE_URL` | `sqlite:////data/beanlog.db`: the phase-1 SQLite database. |
| `BEANLOG_TIMEZONE` | `Asia/Jakarta`, or another valid IANA zone deliberately chosen by the owner. |
| `BEANLOG_REGISTRATION` | `invite`: no open sign-up; registration requires a single-use operator invite. |
| `BEANLOG_PUBLIC_BASE_URL` | `https://<HOST>`: fixed HTTPS origin, with no path; enables HSTS and the browser Origin check. |
| `BEANLOG_ALLOWED_HOSTS` | `127.0.0.1,localhost,beanlog-core.localhost,<HOST>`: comma-separated API Host allowlist. |
| `BEANLOG_FORWARDED_ALLOW_IPS` | Normally `172.18.0.1`: only the Atlas host-port gateway may supply forwarded client addresses. |

Re-measure the gateway instead of assuming it after a Docker/Atlas network change:

```bash
docker network inspect atlas-network --format '{{(index .IPAM.Config 0).Gateway}}'
```

Use that single address, not `*`, a host name, or a broad network. This setting is what lets Serve-supplied
`X-Forwarded-*` headers identify individual tailnet clients for throttling; the entrypoint refuses unsafe values.
Do not put `BEANLOG_MIGRATE` in the normal spec.

Deploy only after the volume guard agrees with the running container:

```bash
deploy/core-redeploy-check.sh "$SPEC" && \
  "$A" apps redeploy --file "$SPEC"
curl -fsS http://127.0.0.1:8012/health/ready
curl -fsS "https://<HOST>/health/ready"
deploy/core-status.sh
```

For a genuinely new, empty volume only, initialise with a temporary copy of the same spec containing
`BEANLOG_MIGRATE=1`, verify readiness, then immediately redeploy the normal spec without that variable. For an
existing schema-changing update, follow §8. Never initialise or migrate the owner's data as a side effect of a normal
redeploy.

## 3. Private tailnet access

1. Install the Tailscale macOS app, sign in as the owner, and confirm the Mac is connected. In the Tailscale admin
   console enable MagicDNS and HTTPS certificates if they are not already enabled.
2. **Proposed:** invite each tester from the admin console's user-management page. Each accepts with their own
   identity. Check the current Tailscale documentation and plan limits before doing this; see §10.
3. **Proposed — review against current Tailscale ACL syntax and merge, do not blindly replace, the existing policy:**
   replace the old owner-device-only `autogroup:self` allowance for this service with a named tester group and a
   443-only destination. For example, using the Mac's Tailscale IP in `hosts`:

   ```json
   {
     "groups": {
       "group:beanlog-testers": ["owner@example.com", "tester1@example.com"]
     },
     "hosts": {
       "beanlog-mac": "100.x.y.z"
     },
     "acls": [
       {"action": "accept", "src": ["group:beanlog-testers"], "dst": ["beanlog-mac:443"]}
     ]
   }
   ```

   Add all six testers explicitly, remove any broad/default allow-all rule that defeats this boundary, and do not add a
   `funnel` node attribute. Preserve unrelated existing tailnet rules. Removing a tester from this group does not delete
   their BeanLog account; disable that separately when needed.
4. Before publishing Serve, check for active public listeners. If `funnel status` lists any, replace `PORT` with each
   listed HTTPS port and run the `off` command. Do not continue until the second status check is empty; then publish
   exactly one upstream and verify that Funnel remains off:

   ```bash
   "$TS" funnel status
   "$TS" funnel --https=PORT off       # repeat for every active public listener
   "$TS" funnel status                 # must be off / empty before continuing
   "$TS" serve --bg --https=443 http://127.0.0.1:8012
   "$TS" serve status                  # only HTTPS 443 -> http://127.0.0.1:8012
   "$TS" funnel status                 # still off / empty
   ```

5. Verify a valid certificate without `curl -k`, an unauthenticated API request returns 401, and ports
   8012/8002/8080/9000 still listen on loopback only. `deploy/core-status.sh` performs these checks. From an invited
   device, the site must load with Tailscale connected and fail with Tailscale disconnected. **Proposed:** also test a
   non-member device/account; it must not connect.

Emergency access stop: `"$TS" serve --https=443 off`. Core remains available on the Mac's loopback address. Removing a
lost device in the Tailscale admin console cuts off that device; it does not end BeanLog sessions, so also use the
account/session operator commands when appropriate.

## 4. Create and manage BeanLog invites

First confirm the running container reports the expected account count:

```bash
docker exec beanlog-core python -m app.identity.admin status
```

Create one email-bound, single-use invite per person. The code is printed once; only its digest is stored. The owner
may keep using `deploy/core-account.sh OWNER-EMAIL` for their own account, but testers should register through invites.

```bash
docker exec beanlog-core python -m app.identity.admin create-invite \
  --email tester@example.com --days 7 --note "Tester's name"
docker exec beanlog-core python -m app.identity.admin list-invites
docker exec beanlog-core python -m app.identity.admin revoke-invite --id INVITE-ID
```

Use the same spelling of the email address when the tester registers. Prefer email-bound invites; `--any-email` exists
but is not recommended for this beta. Send the HTTPS address and invite code through **different channels**. Nothing
sends email automatically. Do not put codes in tickets, screenshots, logs, or group chats. Keep at most six invited
people, track invitations and Tailscale membership together, and revoke unused/expired invitations rather than sharing
one code.

## 5. What an invited tester does

### Laptop

1. Accept the Tailscale invitation and install Tailscale from the official source. Sign in with the invited identity,
   not the owner's credentials, and connect.
2. Open `https://<HOST>` in a current browser. If it does not load, confirm Tailscale is connected; do not disable TLS
   verification or use an HTTP/IP address instead.
3. Choose **I have an invite code**. Enter the invited email, the single-use code, a display name, and a unique password
   meeting the on-screen rules. Select **Create account**. The new archive starts empty and is private to that account.
4. Add one coffee and bag as a smoke test, sign out and back in, and confirm the entries remain. Do not enter sensitive
   personal records during the initial test.
5. Later visits need only Tailscale and the same HTTPS address. For password recovery or lockout, contact the owner;
   there is no email recovery flow.

### Phone

1. Accept the Tailscale invitation, install the official Tailscale app, sign in with the invited identity, and connect.
   Keep Tailscale enabled when using BeanLog away from the same trusted network.
2. Open `https://<HOST>` in the phone browser. If you already created the account on a laptop, sign in with that email
   and password; the single-use invite cannot register the same account again. Otherwise, register exactly as above with
   your unredeemed invite. Verify the certificate normally; never accept a certificate warning or use a public-IP
   workaround.
3. Add a coffee or tasting entry, close/reopen the browser, and confirm it is still present. Test once on cellular with
   Tailscale on, then confirm the page is unreachable with Tailscale off.
4. This phase uses the web app. A Brew Bench/TestFlight installation is not part of tester onboarding.

**Proposed multi-user acceptance:** repeat with two accounts at once and prove neither can see the other's coffees,
bags, brews, photos, or feedback. Then exercise all six accounts and representative phones/laptops before calling the
beta ready. Existing workspace-isolation tests are not a substitute for this real deployment check.

## 6. Keep the Mac awake and recover after reboot

Install the existing per-user launchd agents and enable both login items:

```bash
deploy/install-ops.sh install all
deploy/install-ops.sh status
```

- Docker Desktop → Settings → General → **Start Docker Desktop when you sign in**.
- Tailscale → Settings → **Start at login**, and leave it **Connected**. Serve configuration persists across restarts.
- `local.beanlog.keep-awake-on-ac` runs `caffeinate -s`: system sleep is prevented only on AC power; the display may
  sleep. Battery behaviour is unchanged. Closed-lid operation without an external display is not supported, so keep the
  lid open or provide a supported external-display setup.
- Core and Atlas proxy use Docker's `unless-stopped` restart policy. The controller, scheduled backup and keep-awake
  agents start after login. With FileVault, the disk password and user login are still required; automatic login is not
  enabled or recommended.
- Do not manually stop Core immediately before a restart: a deliberately stopped container stays stopped. A normal macOS
  restart lets Docker stop it gracefully and start it again.

**Proposed reboot drill:** run `deploy/core-status.sh`, restart macOS, log in, wait 3–5 minutes without manually
starting apps, then run it again. From an invited phone and laptop confirm HTTPS and sign-in work. If Docker or
Tailscale did not start, open it and investigate the login item; kickstart only the controller with
`launchctl kickstart -k gui/$(id -u)/local.beanlog.atlas-controller` if needed.

## 7. Backups off the Mac and restore drill

The scheduled `local.beanlog.backup` job runs daily at 03:00 Asia/Jakarta, catches up after sleep, and retains 7 daily /
4 weekly / 3 monthly verified backups. `deploy/core-backup.sh` stops Core, calls the existing
`deploy/alpha-backup.sh`, restarts Core, and verifies the database, photos, metadata and checksums. The copy is brief
but is downtime; tell testers before a manual run.

For a manual backup using the underlying helper directly:

```bash
VOLUME="$(docker inspect beanlog-core --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}')"
"$A" apps stop beanlog-core
deploy/alpha-backup.sh "$VOLUME" "$IMAGE" "$HOME/beanlog-core-backups"
"$A" apps start beanlog-core
```

Start Core even if the backup command fails. Prefer `deploy/core-backup.sh` when possible because its exit handling
restarts Core automatically. Backups are plaintext and include every account and photo. Their parent and backup folder
are mode 0700; protect them accordingly. Verify one with:

```bash
deploy/core-backup-verify.sh "$HOME/beanlog-core-backups/beanlog-<UTC-STAMP>" "$IMAGE"
```

**Off-Mac copy — Proposed, not configured or verified:** after every successful scheduled/manual backup, copy it over
SSH to encrypted storage physically independent of this Mac. Example destination only:

```bash
# Manual backup:
rsync -a "$HOME/beanlog-core-backups/beanlog-<UTC-STAMP>" \
  backup-user@OFF-MAC-HOST:/encrypted/beanlog-backups/

# Scheduled backup (note the scheduled subdirectory):
rsync -a "$HOME/beanlog-core-backups/scheduled/beanlog-<UTC-STAMP>" \
  backup-user@OFF-MAC-HOST:/encrypted/beanlog-backups/
```

Use a dedicated SSH key, restrict the remote account/directory, enable remote encryption at rest, and define remote
retention. Do not use `--delete`. The local helper deliberately refuses synchronized folders; `rsync` here refers to
the independent destination, not an iCloud/Dropbox backup root. Until this copy and its monitoring exist, backups do
**not** survive loss of the Mac. The recovery point is the last successfully copied backup, potentially 24 hours old.

**Restore drill — monthly and after every schema change:**

1. Copy the selected backup back from the off-Mac store into a private local staging directory, for example
   `install -d -m 700 "$HOME/beanlog-restore-drill"` followed by `rsync -a` into it.
2. Run `deploy/core-backup-verify.sh "$HOME/beanlog-restore-drill/beanlog-<UTC-STAMP>" "$IMAGE"`.
3. Run `deploy/core-restore-test.sh "$HOME/beanlog-restore-drill/beanlog-<UTC-STAMP>" "$IMAGE"`.
4. Require `restore test OK`. The script uses `deploy/alpha-restore.sh` to restore into a new scratch volume, checks
   SQLite integrity, schema revision, account count and photo count, then removes only that labelled scratch volume.
   It never restores over live data. The off-Mac transfer itself remains **Proposed** until rehearsed.

For a real recovery, stop Core, restore into a **new empty** Atlas-labelled volume with `deploy/alpha-restore.sh`, point
the private spec at that volume, redeploy, and verify before deleting anything. Keep the old volume until recovery is
accepted. Everyone signs in again and mobile devices re-bootstrap. See `docs/connected-alpha.md` §§2 and 5.

## 8. Update and rollback

Before every update: announce downtime, confirm the previous image tag remains, take a verified backup, copy it off the
Mac, and run the restore drill. Build a new unique tag as in §2.

**Compatible image update:** set `image` in the normal private spec, then make the volume guard a precondition of the
redeploy:

```bash
deploy/core-redeploy-check.sh "$SPEC" && \
  "$A" apps redeploy --file "$SPEC"
```

Do not run the redeploy separately if the guard refuses the spec; fix `volumes[0].name` to match the running container
first. Atlas retains the old container until the replacement is ready and automatically rolls back a failed readiness
deployment. Verify loopback and tailnet readiness, sign-in, and one write per tester.

**Schema-changing update:** prevent tester writes before taking the backup that recovery relies on, and keep them
prevented until the update has finished:

1. Announce downtime, then run `"$TS" serve --https=443 off`. Confirm `"$TS" funnel status` remains off / empty. Keep
   Serve off throughout backup, verification, off-Mac copying, migration and validation.
2. Leave Core running and healthy while `deploy/core-backup.sh` takes the backup as in §7. The wrapper restarts Core
   after the copy, but testers still cannot write because Serve is off. Verify the backup, copy it off the Mac and run
   the restore drill before migrating.
3. Set the new image and `BEANLOG_MIGRATE=1` in a temporary spec, then run
   `deploy/core-redeploy-check.sh "$SPEC" && "$A" apps redeploy --file "$SPEC"`. Verify loopback readiness and
   application behaviour. Immediately restore the normal spec without migration mode and run the same guarded redeploy;
   confirm the serving container no longer has `BEANLOG_MIGRATE`. Never leave migration mode enabled.
4. Only after the normal container is healthy, run `"$TS" serve --bg --https=443 http://127.0.0.1:8012`, check Serve
   and Funnel status, and verify tailnet readiness and sign-in. If any earlier step fails, keep Serve off while fixing
   forward or restoring the pre-update backup; re-enable it only after the chosen image and data are healthy. Thus a
   restore to that backup cannot discard tester writes made after it was taken.

**Rollback is image-only unless data is restored.** For a release with no schema change, redeploy the normal spec with
the previous image tag and verify. Do not use `"$A" apps rollback beanlog-core` for a completed redeploy: it requires
`--yes` and only recovers an incomplete redeploy because success removes the previous container. Redeploying the old
image never reverses a migration. After a schema change, an old image may refuse the newer database: recovery requires
the pre-update backup, a fresh volume and the old image, and loses writes made after that backup. Prefer fixing forward
when users have written
data. Never automatically downgrade or overwrite the only good volume.

## 9. Status and logs

```bash
deploy/core-status.sh                              # overall health, Serve/Funnel, listeners, backup age
"$A" apps inspect beanlog-core
"$A" apps logs beanlog-core
docker logs --tail 100 beanlog-core
docker logs -f --tail 100 beanlog-core             # Ctrl-C stops following, not Core
docker logs --tail 100 atlas-proxy
"$TS" status
"$TS" serve status
"$TS" funnel status
deploy/install-ops.sh status
tail -100 "$HOME/Library/Logs/beanlog-core-backup.log"
tail -100 "$HOME/.atlas/controller.log"
tail -100 "$HOME/.atlas/controller-launchd.log"
```

Uvicorn trace/debug logging is deliberately refused because request paths and queries can contain private values. Keep
normal logs private: they can contain client IPs and operational details. Redact addresses, invite/recovery tokens and
account identifiers before sharing excerpts. A 429 for everyone can indicate a missing/wrong
`BEANLOG_FORWARDED_ALLOW_IPS`; readiness failures should be diagnosed from preflight output before redeploying again.

## 10. Not covered / owner checklist

- [ ] **Proposed:** re-check the current [Tailscale pricing](https://tailscale.com/pricing) and plan documentation for
      the stated **six-user limit** and **non-commercial use** of the free plan. Do not invite people until the current
      terms, user count and device limits allow this exact cohort. This document does not assert those terms are current.
- [ ] **Proposed:** re-check current [Tailscale Serve](https://tailscale.com/kb/1192/tailscale-serve) and
      [Funnel](https://tailscale.com/kb/1223/funnel) documentation, the invited-user ACL syntax, and Serve/Funnel
      status on the actual Mac. Serve is tailnet-private; **Funnel must never be enabled** for this deployment.
- [ ] Six real accounts, concurrent load and workspace isolation were not exercised. SQLite remains single-writer and
      Core is one container with 384 MiB / 0.5 CPU in the example; capacity for six is unproven.
- [ ] Off-Mac backup transport, encryption, remote retention, monitoring and a complete off-Mac restore were not set up
      or tested. Existing scheduled backups are local; no cloud backup is configured.
- [ ] A full power-cycle/reboot and invited-user phone/laptop onboarding were not performed for this runbook.
- [ ] No email is sent: invites, recovery tokens, lockout help and operational alerts require an out-of-band channel.
- [ ] iOS TestFlight requires Apple Developer records and a separate owner decision. No TestFlight/App Store step,
      device renewal, or Brew Bench installation is covered.
- [ ] Availability ends when the Mac is off, asleep, logged out, without Docker/Tailscale, or on an unsupported
      closed-lid/battery setup. There is no high availability or public disaster-recovery endpoint.
- [ ] Photos retain their existing metadata (including possible EXIF/GPS); tell testers not to upload sensitive photos
      during initial acceptance. Account deletion does not erase data already present in retained backups.
