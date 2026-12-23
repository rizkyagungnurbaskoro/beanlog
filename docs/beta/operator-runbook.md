# Closed beta operator runbook (Linux server)

Operator guide for the 3-5 person closed beta on one small Linux VPS. Everything here comes from the package in
`deploy/beta/` and was rehearsed end to end on a disposable Ubuntu 24.04 VM (evidence and its limits:
`docs/beta/hosting-options.md` section "Rehearsal"). **Real ACME certificates, real DNS, a real reboot and the amd64
build were not rehearsed**; the first real install must follow "Acceptance on the real server".
Nothing here sends e-mail. Nothing is bought or exposed until the owner approves it.

## 1. Design in one picture
```
 internet --443/80--> Caddy (host, systemd)  TLS, redirect, HSTS, overwrites X-Forwarded-*
                        --127.0.0.1:8080--> atlas-proxy (nginx, docker)  routes <app>.<base domain>
                              --atlas-network 10.89.0.0/24--> beanlog (docker, uid 10001)  FastAPI + SPA, :8000
                                                              --TLS verify-full--> beanlog-pg (docker) PostgreSQL 18
 atlas-controller (host, systemd, 127.0.0.1:9000, token) manages the beanlog app; apps keep serving without it.
```
* Public address: `https://<BETA_APP>.<BETA_BASE_DOMAIN>` (Atlas routes only `<app>.<base domain>`). Example
  `https://beanlog.beta.example.com`. Fixed in the app by `BEANLOG_PUBLIC_BASE_URL` and `BEANLOG_ALLOWED_HOSTS`.
* PostgreSQL is a plain container on `atlas-network` with **no published port**, TLS from a private CA (`verify-full`),
  scram-sha-256, four roles (owner for migrations, a NOLOGIN identity role that owns the sign-in functions, runtime for the app, maintenance for operator tools). It is not an
  Atlas app: Atlas has no database type and no stop timeout (A-4, A-5); Docker's `unless-stopped` policy restarts it and
  `--stop-timeout 60` lets it checkpoint.
* Photos live on the Atlas volume `beanlog-beta-data` (`/data`), the database on `beanlog-beta-pg`. Both survive redeploys.
* The serving container has only the runtime credential (a read-only secrets volume). Migrations and operator tools run
  in one-shot containers that hold the owner or maintenance credential (DB-5).

### Proxy trust (A-1, A-2, S-5)
1. Caddy **overwrites** `X-Forwarded-For` with the real peer address and `X-Forwarded-Proto` with `https`, and drops
   `Forwarded`, `X-Real-IP`, `X-Forwarded-Host` and `-Port` that a client sends.
2. Atlas's nginx then *appends* the address it saw (the Docker gateway of `atlas-network`) and always writes
   `X-Forwarded-Proto: http` (a documented Atlas limitation; BeanLog does not use the scheme, cookies are `Secure` from
   configuration and the public URL is fixed).
3. BeanLog trusts forwarded headers only from `atlas-network`, whose subnet is **pinned** (`BETA_NETWORK_SUBNET`,
   created by `pg-init.sh`/`install.sh` before `atlas init`) and passed as `BEANLOG_FORWARDED_ALLOW_IPS`. It then takes the
   first untrusted address from the right, which is the address Caddy recorded. `deploy.sh` refuses to run if the live
   subnet differs from the configured one.
4. Residual: any container on `atlas-network` can set forwarding headers. Only your own containers live there. Do not
   attach anything else to that network.
Rehearsal proof: six failed sign-ins carrying a different spoofed header each (X-Forwarded-For, X-Real-IP, Forwarded,
X-Forwarded-Proto, X-Forwarded-Host) all incremented one counter, the real client's, and no counter ever existed for a
spoofed value; an echo upstream behind the same Caddyfile saw only the Caddy-written values.

## 2. What the owner provides
See `docs/beta/hosting-options.md` ("What the owner provisions"): server (Ubuntu 24.04, 2 vCPU / 2-4 GB), domain with an A
record, provider firewall (22, 80, 443), an off-server backup target, an age key pair made on **your own machine**.

## 3. First-time server setup
Run as root on the new server. Replace names in `<>`.
```bash
# 0. SSH hygiene first (key login only, then keep this session open while you test a second one)
#    PasswordAuthentication no; PermitRootLogin prohibit-password; apt install unattended-upgrades
# 1. Source tree: a release tarball of this repository, never a git checkout with history, owned by root
install -d -m 0755 /opt/beanlog && tar -xzf beanlog-<release>.tar.gz -C /opt/beanlog
B=/opt/beanlog/deploy/beta
# 2. Atlas binaries for this CPU (no official releases yet, A-10): build from the Atlas repository on your own machine
#    CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -o dist/atlas ./cmd/atlas   (and ./cmd/controller)
#    copy both to /opt/atlas-bin on the server with a SHA256SUMS file you checked
# 3. Configuration (non-secret)
install -d -m 0750 /etc/beanlog && install -m 0640 $B/beta.env.example /etc/beanlog/beta.env
$EDITOR /etc/beanlog/beta.env      # BETA_BASE_DOMAIN, BETA_ACME_EMAIL, BETA_TLS=acme, timezone, limits
# 4. Backup recipient: the PUBLIC key from `age-keygen` made on your laptop (the private key never touches the server)
echo 'age1...' > /etc/beanlog/backup.recipients
# 5. Host stack: Docker check, Atlas controller (loopback, token), Caddy, ufw, DOCKER-USER rule, log retention
bash $B/install.sh --atlas-bin /opt/atlas-bin
```
`install.sh` is idempotent: it can be re-run after fixing a problem. It prints no secret. It leaves the firewall on
(SSH, 80, 443 only). If your resolver is on the server itself (some images), containers cannot resolve names until ufw
allows them: see Troubleshooting.

### First deployment
```bash
$B/build-image.sh beanlog:beta-$(date +%Y%m%d)-<gitsha>      # builds on the server (about 12 min on 2 vCPUs, cold cache)
$B/pg-init.sh beanlog:beta-...                                # PostgreSQL, secrets, CA, the four roles and the database (safe to repeat)
$B/deploy.sh  beanlog:beta-... --skip-backup-first-install   # migrate, deploy, verify HTTP and HTTPS
$B/install.sh timers                                          # nightly backup and 5-minute health check
$B/healthcheck.sh && $B/audit.sh
```
Create your own account as the first invite: `$B/ops.sh invite --email you@example.com` then register in the app, or
`$B/ops.sh create-account you@example.com` (hidden prompt).

### Acceptance on the real server (do once; nothing here was possible in the rehearsal)
1. `curl -sI https://<host>/` shows a **publicly trusted** certificate, one `strict-transport-security`, `http://` redirects.
2. From another network: ports 22/80/443 only (`nmap`); 8080, 9000, 8012, 5432 closed.
3. `$B/backup.sh`, copy off the server, `$B/restore.sh drill DIR --identity KEY` with the key fetched from your laptop.
4. `reboot`; after 3 minutes `$B/healthcheck.sh` is green without any manual step (Docker, Caddy, controller, PostgreSQL, app).
5. TestFlight/web sign-in from a phone on mobile data.
Record the results in `docs/beta-readiness.md`.

## 4. Updating, rolling back

Before upgrading, BL-T1R preflight requires BL-T5a's `log_parameter_max_length=0`
and `log_parameter_max_length_on_error=0`. Recreate an older PostgreSQL container
with the new `pg-init.sh` flags and its existing volume, or set both with
`ALTER SYSTEM`, reload configuration and verify both effective settings with `SHOW`.
See “Troubleshooting” if command-line flags override the settings.

```bash
$B/build-image.sh beanlog:beta-<new>
$B/deploy.sh beanlog:beta-<new>
```
`deploy.sh` never creates database roles. When a release adds one (this one adds `beanlog_identity`, the owner of the
sign-in functions), run `$B/pg-init.sh beanlog:beta-<new>` first. On every run `pg-init.sh` creates any missing role and
verifies the attributes and membership of all four against `backend/app/ops/pg_roles.py`; a role that exists with other
attributes is reported and nothing is changed. Without that step the migration of such a release fails and is rolled back
(nothing changes; the previous container starts again).

`deploy.sh` always runs, under one host-wide lock (see "One operation at a time"): (1) **stops the app** (about 10-30 s of
downtime; the alternative, backing up while it runs, leaves a window of writes that the rollback point would not contain),
(2) takes an **encrypted backup that must succeed** and verifies it (pre-migration gate, DB-2), (3) runs migrations in a
one-shot owner container (a failed migration is transactional and the previous container is started again), (4) redeploys the
secret-free Atlas spec rendered from `beta.env`, (5) checks `/health/ready` through Atlas **and** through HTTPS.
**Every outcome after step 1 is appended to `/var/lib/beanlog/releases.log`**: `result=ok` or `result=FAILED`, the image,
`prev=` (what ran before), `backup=` (the gate backup) and `schema=before>after`, also when the script dies from an
unexpected error. A failure before the schema could change restarts the previous container by itself.

**Rollback** (`rollback.sh`) acts on the **last line of that log**, whatever it says (ok, FAILED, ROLLBACK), not on guesswork:
target = its `prev`, restore point = its `backup`, schema = its `before>after`.
* Code only, when that action did not change the schema: redeploys the target (seconds). Rehearsed, including after a failed deploy.
* After a schema change (also a deploy that failed *after* migrating) a code-only rollback is **refused** (the old image would
  stay down on a newer schema). `rollback.sh --restore --identity KEY` first takes a safety backup of the current state
  (`pre-rollback`), then restores the recorded backup (everything written since is lost) and redeploys the target. Rehearsed
  with a real migration pair (b3e8a5c1d7f9 to c9f4a7d2e6b1): N fails after migrating, the restore returns to N-1 with the
  post-gate write gone. Fixing forward is usually better when users have written data.
* The rollback is itself recorded (`result=ROLLBACK`, `prev` = the image just left, `backup` = the safety backup), so running
  `rollback.sh --restore` again goes **forward** again with the data as it was just before the first rollback (rehearsed:
  N-1, N, N-1 in a row).
* Atlas's own `apps rollback` restores a container, never data. Do not rely on it for schema changes.

### One operation at a time
`deploy.sh`, `rollback.sh`, `restore.sh`, `backup.sh`, `migrate.sh` and `secrets.sh rotate` take an exclusive lock
(`/run/lock/beanlog-beta.lock`). A second interactive operation is refused at once with the holder named. The nightly backup unit
waits up to 20 minutes for the lock instead of skipping (`BETA_LOCK_WAIT`). Read-only commands (`healthcheck.sh`, `audit.sh`,
`ops.sh`) do not lock.
Keep at least the previous two image tags (`docker images beanlog`); never reuse or `latest` a tag.

### Image pinning (H-6)

The host scripts reject a `BETA_PG_IMAGE` override unless it ends in `@sha256:` and exactly 64 lowercase
hexadecimal digits. The rehearsal also uses this Alpine-based image for SQL, file operations and HTTP probes.
The Dockerfile pins both base images (`node:24-alpine`, `python:3.12-slim-bookworm`) and `beta.env.example` pins
`BETA_PG_IMAGE` (`postgres:18-alpine`) by the digest of the **multi-arch index**, so amd64 and arm64 resolve to reviewed
content and a registry re-tag cannot change what you build (digests resolved 2026-12-17 and rebuilt in the rehearsal).
To refresh deliberately (monthly, or for a security fix): `$B/pin-images.sh` prints the current `name@sha256:` values; paste
them into `Dockerfile` and `/etc/beanlog/beta.env`, rebuild, run the rehearsal or at least `restore.sh drill`, commit.
A PostgreSQL **major** upgrade is a dump/restore job (`docs/postgresql.md` section 10); a minor refresh: set the new
digest, `docker rm -f beanlog-pg`, `pg-init.sh` (the volume stays). Python packages are not hash-pinned yet (`requirements.txt`
has no hashes): an owner decision for later.

### The serving process and privileged variables (DB-5)
Migration and maintenance credentials never reach the serving container: they exist only in one-shot containers
(`migrate.sh`, `ops.sh`). As defence in depth the entrypoint also runs `python -m app.ops.runtime_env` before `exec`, which
unsets them. Rehearsed: a container started with all of them set shows none in `/proc/<pid>/environ` of the serving
process after `exec` (an unrelated variable survives), while `docker inspect` of that container still lists what it was
*configured* with. That is why the real serving container is configured without them in the first place.

## 5. People
All commands run through `$B/ops.sh`, which uses a one-shot container with the maintenance role; passwords are read at
a hidden prompt and travel on stdin.
```bash
$B/ops.sh invite --email sam@example.com --days 7 --note Sam   # bound to one address; code shown once; --any-email for unbound
$B/ops.sh invites                                              # open / used / expired / revoked
$B/ops.sh revoke-invite 3
$B/ops.sh unlock sam@example.com                               # 5 wrong passwords lock an account for 15 minutes
$B/ops.sh recovery sam@example.com --minutes 30                # one-time token for "forgot password"; no e-mail is sent
$B/ops.sh reset-password sam@example.com                       # operator-set temporary password (ends every session)
$B/ops.sh disable sam@example.com                              # emergency: ends sessions, keeps data
$B/ops.sh revoke-all-sessions
$B/ops.sh export sam@example.com                               # JSON + photos to /var/backups/beanlog/exports/<name> (0700)
$B/ops.sh delete sam@example.com                               # dry run, then you retype the e-mail; irreversible
$B/ops.sh feedback
$B/ops.sh status
```
Send an invite code over a different channel than the web address. Verify a person out of band before recovery,
unlock or reset. Deletion removes rows, photo files, sessions and the account on PostgreSQL (rehearsed, other accounts
untouched); **backups keep the data until they rotate** (local copies thin out to daily 7 / weekly 4 / monthly 3, remote per its retention): say so
in the privacy notice. After an export, hand it over securely and run `$B/ops.sh admin-rm-export <name>` plus delete the host copy.

## 6. Backups, restore, drill
* Nightly timer (`beanlog-backup.timer`, 03:30 Singapore time) runs `backup.sh`: `pg_dump -Fc` as the superuser through
  the container's local socket (so all workspaces are included) streamed into `age`, then the photo and feedback files
  streamed into `age`, `metadata.json` (schema revision, per-table row counts, file count and digest) and `SHA256SUMS`.
  **No plaintext backup is ever written to disk.** The dump and the per-table row counts come from **one exported
  snapshot** (`REPEATABLE READ`, `pg_dump --snapshot`), so the recorded counts are exactly what the dump holds even while people
  write (rehearsed with a writer inserting every 30 ms). The files are listed once and the archive and its digest are made from
  that list; the files are taken after the dump, so a photo uploaded in between is at worst an orphan. A delete is different: a
  photo deleted between the dump and the archive leaves a backup with a row but no file, which fails the restore check below.
  Run the backup again. Pausing the app while a backup runs avoids it.
  Result: `/var/backups/beanlog/beanlog-<UTC>[-label]/`.
* **Retention:** unlabelled (nightly) backups are thinned to the newest of each of the last 7 days, 4 ISO weeks and 3 months
  (`deploy/backup_retention.py`, Singapore calendar), and only verified ones count. **Labelled** backups (`pre-deploy`,
  `pre-rollback`, `incident`, `disaster`) never count toward that and are never pruned by a nightly run; only `pre-deploy`
  ones beyond the newest 10 are removed. Delete the others by hand when you are sure.
* **Off-server copy:** set `BETA_BACKUP_RSYNC_DEST` (rsync over ssh to a machine that is not this server, with a
  dedicated key at `BETA_BACKUP_SSH_KEY` and a pinned host key). A failed copy fails the backup and alerts. Retention on the
  remote side is yours (suggest 14 daily, 8 weekly).
* **Keys:** only the *public* age key is on the server. Keep the private key in a password manager **and** on paper/second
  device. Losing it makes every backup unreadable; add a second recipient line to `backup.recipients` for a spare key.
* `backup-verify.sh DIR` checks checksums, age headers and metadata without the private key. A backup nobody can decrypt is
  worthless, so the **monthly restore drill is the decryptability proof** on the server (the key is not there); with the key
  at hand, `backup-verify.sh DIR --identity KEY` also decrypts both files completely and checks the dump header and archive.
* **Restore drill (do monthly and after every schema change):**
  `$B/restore.sh drill /var/backups/beanlog/beanlog-<UTC> --identity /dev/shm/key.txt`. Put the key on tmpfs and delete it
  afterwards. It restores into a scratch database and volume, compares **every table's row count** with `metadata.json`,
  compares the photo file digest, checks that every restored photo row has its file in `photos/` (a missing file or a
  malformed storage key fails the drill and a live restore, older backups included), runs `pg_post_restore --check`, then removes the scratch objects. The live data is
  untouched. The archive records the owner of every object and the restore applies it as the cluster administrator (never
  `--no-owner`), so the sign-in functions keep `beanlog_identity` as their owner; the drill fails if anything is owned by
  another role, and `pg_post_restore --check` verifies the schema, the identity functions included. The four roles are
  created or verified before anything is restored. Success prints `DRILL OK`; the health check warns when no drill ran for 35 days.
* **Disaster recovery (new or wiped server):** run section 3 up to `pg-init.sh`, copy a backup directory and your key to
  the server, `$B/restore.sh live DIR --identity KEY --yes --image beanlog:beta-...`, then `$B/deploy.sh beanlog:beta-...`.
  `restore.sh live` moves an existing database aside as `beanlog_pre_restore_<epoch>` and existing photos to
  `photos.pre-restore-<epoch>` (delete them when satisfied), restores, revokes every session and expires unused invites
  (`pg_post_restore`), and leaves the app stopped for you to redeploy. If `pg_post_restore` fails, the command ends
  with an error instead of reporting completion: do not start the app, the restored database has not been verified.
  Rehearsed: app, database, volumes **and secrets**
  destroyed, then restored with identical row counts, byte-identical photos and the old passwords still working.
  Everybody signs in again afterwards; phones re-bootstrap.
* Recovery point = the backup interval (up to 24 h); there is no WAL archiving. Recovery time in the rehearsal: about 15 s
  for a tiny database; budget 30 minutes on a real server including DNS and certificates.

## 7. Monitoring and logs
* `beanlog-healthcheck.timer` runs `healthcheck.sh` every 5 minutes: HTTPS readiness through Caddy, container states and
  restart/OOM counts, PostgreSQL health, Caddy and controller services, disk use (fail at 85%), memory, backup age (36 h),
  off-server copy age, restore drill age, certificate expiry, and `audit.sh` (only SSH, 80, 443 listen; PostgreSQL publishes
  nothing; no container publishes on all interfaces). It alerts to the journal after **two** consecutive failures and again
  on recovery, and runs `BETA_ALERT_CMD "<text>"` if set. No paid service is needed; a free ntfy.sh topic or a mail relay you
  already own works as that command. External uptime monitoring from outside the server is still worth adding (a free tier
  of any uptime monitor pointed at `/health/ready`), because a dead server cannot alert about itself.
* Logs: app and PostgreSQL containers keep 3 x 10 MB each (Docker json-file), the Atlas proxy likewise; the journal is
  capped at 500 MB and one month (`/etc/systemd/journald.conf.d/beanlog.conf`). Caddy access logging is off by default
  (privacy); enable it deliberately if you need it. PostgreSQL logs statements slower than one second, but never their
  bind parameters (`log_parameter_max_length=0`, also for failing statements): tokens, password candidates and invite codes
  reach it as parameters. `pg-init.sh` verifies both settings on every run.

## 8. Security checklist (what is enforced, where)
| Item | Mechanism |
|---|---|
| Configuration guards | `load_config` refuses `BETA_TLS=internal` unless the domain is `*.localhost`/`*.test`, an unknown TLS mode, and a malformed `BETA_ACME_EMAIL` |
| Only 22/80/443 reachable | ufw (default deny, SSH rate limited) + loopback-only bindings; `audit.sh` checks TCP and UDP sockets **and** every Docker-published port, including a specific non-loopback IP (Docker bypasses ufw; Caddy's UDP 443 HTTP/3 socket is tolerated because ufw leaves it closed) |
| Cloud metadata (169.254.169.254) unreachable from containers | `beanlog-docker-user.service` inserts a REJECT rule in `DOCKER-USER` (A-9); verified with a container probe |
| Atlas controller private | loopback `127.0.0.1:9000`, bearer token, 401 without it; token in `/etc/atlas/controller.env` (root, 0600) |
| Secrets are files | `/etc/beanlog/secrets` (root, 0700): app, migrate, admin, pg directories mounted read-only into only the container that needs them; read through `*_PASSWORD_FILE`; absent from `docker inspect` and the Atlas spec (checked by grepping the real values) |
| Database | no published port; `hostssl` + scram only, plaintext rejected; `verify-full` with a private CA (host name `beanlog-pg`); four roles (owner, identity, runtime, maintenance) created and verified by `pg-init.sh`, none superuser, runtime role cannot DDL; connection limits 20/5/5; bind parameters never logged |
| Container hardening | non-root, read-only root filesystem for PostgreSQL and one-shot jobs, capabilities dropped, `no-new-privileges`, memory/CPU/pid limits |
| TLS and limits | Caddy automatic certificates, HTTP redirect, HSTS 6 months (also set by the app), nosniff, frame deny. Request bodies: Caddy and Atlas cap at 12 MB; the app caps 16 KiB on `/auth/*` and 256 KiB on other JSON **before reading the body, with or without a content type or Content-Length** (rehearsed through Caddy: 413 for 100 KB, 400 KB, chunked and 14 MB bodies) |
Keep the OS patched (`unattended-upgrades`) and reboot for kernel updates in a quiet hour; Docker, containerd and Caddy
come from their own apt repositories and update with `apt upgrade`.

### Rotating secrets
* **Database role password:** `$B/secrets.sh rotate app` (or `owner`, `maint`). It makes a new random password, applies
  `ALTER ROLE` **through stdin** (never an argument or the shell history), then replaces the master file and redistributes the
  per-container copies. For `app` restart the app afterwards (`$B/atlas.sh apps restart beanlog`); owner and maintenance
  are only read by one-shot containers. Rehearsed: the old password is refused, the app and `ops.sh` work with the new ones.
* **PostgreSQL server certificate (2 years):** `$B/secrets.sh renew-cert && docker restart beanlog-pg`. The check warns 30 days before.
* **Atlas token:** edit `ATLAS_API_TOKEN` in `/etc/atlas/controller.env`, `systemctl restart atlas-controller`.
* **Private CA (10 years):** delete `/etc/beanlog/secrets/ca` and `pg/server.*`, run `secrets.sh init`, restart both containers.

## 9. Troubleshooting
| Symptom | Cause and fix |
|---|---|
| `docker build` or containers cannot resolve names after the firewall went on | The host's resolver listens on the host itself and ufw blocks container-to-host traffic: `ufw allow from 172.16.0.0/12 to any port 53` and the same for `10.89.0.0/24` (hit during the rehearsal; typical cloud images use an external resolver and do not need it). |
| Container down after `docker stop`/`docker kill` | By design `unless-stopped` does not restart a deliberate stop. `atlas.sh apps start beanlog`, or `docker start beanlog-pg`. A real crash (SIGKILL of the process) is restarted automatically (rehearsed). |
| `deploy.sh`: "subnet ... != ..." | `atlas-network` was created before the config; recreate it only with the app stopped, or change `BETA_NETWORK_SUBNET` to the live value and redeploy. |
| App refuses to start: preflight message | It names the cause: schema ahead/behind, `sslrootcert` missing, secrets unreadable, public URL without forwarded addresses. |
| `pg-init.sh`: "logs statement parameters" | `beanlog-pg` was created before the parameter-logging settings existed. With the app stopped: `docker stop beanlog-pg && docker rm beanlog-pg`, then `pg-init.sh <image>`; the data volume stays. |
| `deploy.sh`: the migration fails and names a missing role (for example `beanlog_identity`) | The release adds a role and `pg-init.sh` was not run for it. Nothing changed (the migration was rolled back). Run `pg-init.sh beanlog:beta-<new>`, then `deploy.sh` again. |
| `pg-init.sh` or `restore.sh`: "database roles differ from app.ops.pg_roles" | A role has attributes, or a membership, that `backend/app/ops/pg_roles.py` does not define. Nothing was changed. Find out who changed it before you alter the role by hand. |
| `restore.sh`: "OBJECTS WITH ANOTHER OWNER" or "not owned by the BeanLog roles" | The restore left something owned by another role (the administrator, for example). Do not start the app; restore again from another backup or report it. |
| `restore.sh`: "database ... does not exist" style errors | Database names must be lowercase; the scripts use the epoch for scratch names. |
| 429 on sign-in for everyone | `BEANLOG_FORWARDED_ALLOW_IPS` wrong or missing: the app sees one shared address. Check the spec in `/var/lib/beanlog/spec/` and `docker inspect beanlog` env. |
| Atlas `apps delete` HTTP 409 | Stop the app first (`apps stop`). |

## 10. Not verified (be honest with yourself before inviting friends)
Real ACME issuance and renewal; DNS; a power-cycle reboot of the VPS (Docker restart policies and systemd enablement are
configured, container crash recovery and service restarts were exercised, a whole-daemon restart was not, because the
rehearsal daemon was shared); the amd64 binaries and a 2 GB RAM plan; behaviour under real concurrent users (M7); Atlas
`a746107` is an unreleased local build; off-server backup over a real ssh link; an external port scan.
Incident handling: `docs/beta/incident-response.md`.
