# Private alpha deployment on Atlas

Status: **deployed and verified** on 2026-12-09 as a private, single-user, localhost-only alpha. BeanLog has no authentication; do not expose it. Public authentication, tenant isolation and account management belong to the later SaaS-readiness phase.

## What runs
| Item | Value |
|---|---|
| URL | `http://beanlog.localhost:8080` (Atlas proxy, `127.0.0.1` only). Direct loopback path required by Atlas: `http://127.0.0.1:8002` |
| Atlas app / container | `beanlog` (one container, one replica) |
| Image | `beanlog:0.1.0-<short source commit>` built from this repository; the tag in `deploy/atlas-beanlog.json` is the deployed one. Never use `latest`; never reuse a tag |
| Runtime | Python 3.12 slim, uvicorn, one process; FastAPI serves the API and the built SPA. Non-root uid/gid `10001:10001`, no `VOLUME` instruction |
| Data | Atlas-created named volume `beanlog-alpha-data` at `/data` (`beanlog.db` + `photos/`), labels `atlas.managed=true`, `atlas.app=beanlog` |
| Atlas build | A local build of Atlas `main` (v0.2.1 plus the 12 MiB upload limit, ADR-0013), reported as `v0.2.1-local+upload-limit`; not an official release |

## Image build inputs
The current `Dockerfile` uses Node 24 and Python 3.12 multi-architecture base images pinned by index digest.
The frontend is installed with `npm ci` from `frontend/package-lock.json`; the runtime Python dependencies come
from `backend/requirements.lock.txt`, installed with hash checking and wheel-only enforcement. The `linux/arm64`
image build succeeded on the disposable Colima `atlas-test` daemon (2026-12-18) and served the bundled third-party
notices; `linux/amd64` remains unverified until a buildx-capable daemon can build it. These locks do not pin the
Debian packages installed by `apt-get`.

## Deployment specifications (secret-free)
- `deploy/atlas-beanlog.json` — normal. `BEANLOG_ENV=production`, `BEANLOG_DATA_DIR=/data`, `BEANLOG_DATABASE_URL=sqlite:////data/beanlog.db`, `BEANLOG_TIMEZONE=Asia/Jakarta`, 256 MiB, 0.5 CPU, readiness `/health/ready` (60 s).
- `deploy/atlas-beanlog-migrate.json` — identical plus `BEANLOG_MIGRATE=1`. Use it only to initialise an empty volume or to apply a reviewed schema change (below). **The flag is not one-time:** it stays in the container configuration across restarts, so always redeploy the normal spec afterwards.

## Startup gate (`python -m app.ops.preflight`, run by the entrypoint)
Normal mode never migrates. It refuses to start unless: `BEANLOG_ENV=production`; not root; `/data` is a real mount point and writable by the runtime user; the database is exactly `/data/beanlog.db`; no `.migration-failed` marker exists; the database exists, is at the image's Alembic head and passes `quick_check` and `foreign_key_check`.
With `BEANLOG_MIGRATE=1` it additionally: initialises a missing database only in an empty directory; for an older known revision, verifies integrity and writes a pre-migration SQLite copy to `/data/backups/`; runs `alembic upgrade head`; verifies head and integrity. Unknown or unversioned databases are never migrated. A failed migration writes `/data/.migration-failed`, which blocks every later start (normal or migrate) until you restore a backup and remove the file. The pre-migration copy lives on the same volume and does not replace a coordinated backup.
Production `/health/ready` checks database connectivity **and** the Alembic revision, never creates a database, and answers with fixed sanitized bodies.
On PostgreSQL (Phase 7B) preflight instead migrates with the owner role only when `BEANLOG_MIGRATE=1` (an existing schema also needs `BEANLOG_MIGRATE_BACKUP=confirmed`), then, as the runtime role, requires head, every trigger/policy/index, and a non-privileged runtime role (`docs/postgresql.md` §7). The deployed alpha still runs SQLite; Atlas does not host PostgreSQL, and its requirements are listed in `docs/postgresql.md` §10.

## Native Atlas commands
Load the controller token without printing it (documented mechanism), then:
```bash
export ATLAS_API_TOKEN="$(sed -n 's/^ATLAS_API_TOKEN=//p' ~/.config/atlas/controller.env)"
ATLAS=~/.atlas/bin/atlas
$ATLAS apps list
$ATLAS apps inspect beanlog
$ATLAS apps logs beanlog
$ATLAS apps restart beanlog
$ATLAS apps stop beanlog          # and: apps start beanlog
$ATLAS apps redeploy --file deploy/atlas-beanlog.json   # normal redeploy
$ATLAS apps delete beanlog --yes  # container only; the volume is kept
```
The controller (`~/.atlas/bin/atlas-controller`, loopback `127.0.0.1:9000`, token auth) must be running for these; the app and the proxy keep serving without it.

## Procedures
**First deployment (done).** `atlas apps deploy --file deploy/atlas-beanlog-migrate.json`, check `/health/ready`, then `atlas apps redeploy --file deploy/atlas-beanlog.json` and confirm the container has no `BEANLOG_MIGRATE`.

**Compatible image update.** Build a new unique tag, copy the spec with the new tag, `atlas apps redeploy --file …`. Atlas keeps the old container until the new one is ready and rolls back automatically if it is not.

**Schema-changing update.**
1. `atlas apps stop beanlog`.
2. Back up (below) and check the printed metadata.
3. `atlas apps redeploy --file` the migrate spec with the new image tag.
4. Check readiness and the app, then `atlas apps redeploy --file` the normal spec.

**Backup (application stopped).** `deploy/alpha-backup.sh beanlog-alpha-data <image-tag> [backup-root]` mounts the volume read-only in a helper container started from the same image (no network, no capabilities, uid 10001) and writes `beanlog-<UTC stamp>/` with `beanlog.db` (SQLite backup API), `photos/`, `metadata.json` (schema revision, image ID, counts) and `SHA256SUMS`. It refuses while any container uses the volume, defaults to `~/beanlog-backups` (mode 0700), and refuses paths inside `Desktop`, `Documents`, `Projects` or other synchronized folders. It targets Docker Desktop on macOS (on Linux hosts file ownership of the backup root needs adjusting).

**Restore (never over live data).**
```bash
docker volume create --label atlas.managed=true --label atlas.app=beanlog beanlog-alpha-restored
deploy/alpha-restore.sh ~/beanlog-backups/beanlog-<stamp> beanlog-alpha-restored <image-tag>
```
It verifies checksums and integrity, refuses a non-empty volume, and checks that every recorded photograph exists. Then point a deployment spec at the restored volume (`volumes[0].name`) and `atlas apps redeploy`. If a restore fails midway, discard that volume and restore into a new empty one. After restoring, `python -m app.photos.maintenance` reports orphan or missing photos. To recover from a pre-migration copy in `/data/backups/`, copy it out and restore it into a fresh volume with the same helper pattern, or ask for a coordinated backup first next time.

## Rollback semantics
- Atlas rollback (automatic after a failed redeploy, or `atlas apps rollback`) restores the previous **container and image only**. It never undoes data or schema changes (`atlas/docs/volumes.md`).
- A previous image refuses a newer schema (revision unknown to it) and stays down; recover by restoring the pre-migration backup into a new volume and redeploying the old image onto it. This was exercised on a disposable Atlas app.
- Keep migrations additive where possible, keep previous image tags locally, and never downgrade automatically.

## Atlas readiness note
Atlas v0.2.1 closed its probe connection's write side right after the request. uvicorn treats that FIN as a disconnect and discards a response that is not yet written, so the probe reported `timeout` for a healthy app; the image's Docker `HEALTHCHECK` on `/health/ready` worked around it. Atlas `a746107` (local `main`, not yet released or pushed) keeps the connection open until the status line arrives. Verified on a disposable daemon: the real `beanlog:0.1.0-6443f3c` image with its health check removed is ready through Atlas's native HTTP probe in about 4 s. The `HEALTHCHECK` stays as ordinary container health reporting; readiness no longer depends on it. With an Atlas older than that commit the health check is still required.

## After a reboot
Both containers have `restart=unless-stopped`, so once Docker Desktop is running `atlas-proxy` and `beanlog` come back by themselves and the app serves at `http://beanlog.localhost:8080` **without the controller**. The controller is not started automatically: nothing in Atlas or this repository installs a macOS startup item. Docker Desktop must be set to start at login (Settings, General); that is a user setting this repository cannot verify.

1. Open Docker Desktop and wait for the engine. `docker ps` should list `beanlog` (healthy) and `atlas-proxy`.
2. Check the app: `curl -s http://beanlog.localhost:8080/health/ready` returns `{"status":"ok","database":"ok"}`.
3. Start the controller (optional, needed only for `atlas apps ...`). The token is read from the env file and never printed:
```bash
cd ~ && (set -a; . ~/.config/atlas/controller.env; set +a; \
  export DOCKER_HOST=unix://$HOME/.docker/run/docker.sock; \
  nohup ~/.atlas/bin/atlas-controller >> ~/.atlas/controller.log 2>&1 < /dev/null &)
tail -3 ~/.atlas/controller.log        # expect: Atlas Controller listening on 127.0.0.1:9000
```
4. From the Atlas checkout run `~/.atlas/bin/atlas init` once (idempotent), then `atlas apps list`.
5. If `atlas-proxy` is not running: `atlas init`; if it still fails, `docker logs atlas-proxy` (an app that is down breaks old static upstream configs; start the app first).

**Would a persistent user service help?** A per-user LaunchAgent (`~/Library/LaunchAgents`, `RunAtLoad`, `KeepAlive`) running a small wrapper script (like `~/.config/atlas/start-dashboard.sh`, reading the env file so the token never sits in the plist) is appropriate if you want `atlas` commands to work right after login. It needs no automatic-login setting and no system-wide change, and starts only after you sign in. It is **not installed**; install it only with your approval. Because the app and proxy already recover without the controller, the service is a convenience, not a recovery requirement.

## Verification record (2026-12-09)
- Backend `pytest`: **1135 passed** (81.8 s). Frontend: vitest **33 passed**, lint and `tsc -b` clean. Personal and preview databases unchanged (mtimes identical before and after).
- Browser acceptance on isolated, throwaway backends (preview-seeded temp directories, never the alpha or personal data): Brewing Lab **23/23**, Sensory **27/27**, Intelligence **31/31** (no console errors, no failed requests, no horizontal overflow); the alpha UI script plus `scripts/alpha_acceptance.py seed` and `verify` on a production-mode instance: all checks passed.
- Live alpha: `atlas apps restart beanlog` and `atlas apps redeploy --file deploy/atlas-beanlog.json` (same image, no `BEANLOG_MIGRATE`). Roaster, coffee, bag, brew, equipment, recipe and inventory API responses were identical before and after both; same volume `beanlog-alpha-data`. Docker events show `beanlog_previous` killed and stopped before the replacement was created and started, so the two never ran together on the volume.
- Backup and restore, on a disposable daemon with the real image and scripts: backup (schema `f8a3c6e2d915`, 1 photo, state current), restore into a new empty volume, then `verify` passed with migration disabled. On a Linux host the helper container cannot write the script's `chmod 700` backup root (the script targets Docker Desktop), so that run created the root owned by uid 10001 and ran the same helper command by hand. Restore refusing a volume that is in use was observed; refusal of a non-empty idle volume was not exercised.
- The 11 screenshots from the earlier session were reviewed: content is correct and consistent with the data. One observation: at phone width the bottom navigation lists nine destinations and wraps Wishlist onto a second row.

## Phase 7A identity and the alpha (not upgraded)
The running alpha is **unchanged**: it still serves the Phase 6 image on volume
`beanlog-alpha-data` with schema `f8a3c6e2d915`, and nothing in Phase 7A touched its
container, volume or configuration. When the owner decides to upgrade it:
1. Take a coordinated backup (`deploy/alpha-backup.sh`) and verify it.
2. Build the 7A image and deploy `deploy/atlas-beanlog-migrate.json`. This runs
   migration `9b2f6d1c7e45`, which is transactional and moves existing fictional data
   into one *unclaimed* workspace. Then redeploy the normal spec.
3. Claim the data: `docker exec -it <container> python -m app.identity.admin claim-legacy --email …`
   (password prompted). Until this runs, the API shows an empty archive and the data
   stays untouched.
4. Cookies: `BEANLOG_ENV=production` makes them `Secure`. Chrome and Firefox treat
   `http://beanlog.localhost` as a secure context and accept them. If another browser
   refuses them, set `BEANLOG_COOKIE_SECURE=false` for this loopback-only deployment.
   Consider `BEANLOG_ALLOWED_HOSTS=beanlog.localhost:8080` as a DNS-rebinding guard.
5. Run `scripts/alpha_acceptance.py` and `docs/qa/alpha-ui-acceptance.mjs`. These
   predate sign-in and need the same changes the Phase 4–6 suites received
   (`docs/qa/auth.mjs`).
After the upgrade the API is no longer anonymous: the CSRF and DNS-rebinding exposure
described below is reduced to the sign-in endpoints. The preflight also refuses to start
when any required trigger or index is missing, and a restore ends every session.

## Private-access boundary and residual risks
Enforced and tested: the Atlas proxy and the app's `host_port` bind `127.0.0.1` only; requests to the Mac's LAN address on 8080, 8002 and 9000 are refused; the controller answers 401 without the token; the container is non-root, unprivileged, has no Docker socket and only the one volume; no tunnel or forward is configured.
**Not protected:** any local user or process on the Mac, any browser tab (an unauthenticated API is exposed to CSRF or DNS rebinding), and any container. Measured: a container on the default bridge reaches the app through `host.docker.internal:8080`, `host.docker.internal:8002` and the `atlas-network` address; containers on `atlas-network` reach `beanlog:8000`. Do not store sensitive personal records in this alpha. Photographs keep EXIF and GPS data (ADR-5); a privacy review is required before any shared access. `/docs` and `/openapi.json` stay enabled.

## Limitations
Atlas dashboard verification still needs the operator password (manual). The production browser workflows ran against the same code served by uvicorn from the source tree, not inside the container (the disposable VM has no browser and no forwarded ports). A catch-all SPA route changes edge behaviour only for unknown paths (trailing-slash redirects and 405 vs 404 on unknown API paths).

## Closed beta on a Linux server (Phase 8A, rehearsed, not yet deployed)
The personal alpha above is unchanged: Docker Desktop, loopback only, SQLite or the Core spec, tailnet-private. The closed
beta (3-5 friends) is a **separate** deployment on a small Singapore VPS and shares none of its state. The package is
`deploy/beta/` (see its `README.md`); the operator guide is `docs/beta/operator-runbook.md`, incidents
`docs/beta/incident-response.md`, sizing and evidence `docs/beta/hosting-options.md`.

| Concern | Alpha (Mac) | Beta (Linux) |
|---|---|---|
| Ingress | none (loopback) | Caddy on the host: automatic TLS, HTTP redirect, HSTS, overwrites `X-Forwarded-*`, then Atlas proxy on `127.0.0.1:8080` |
| Forwarded-address trust | `BEANLOG_FORWARDED_ALLOW_IPS` in the tailnet example only | always: the pinned `atlas-network` /24 (`BETA_NETWORK_SUBNET`); fixed `BEANLOG_PUBLIC_BASE_URL` and `BEANLOG_ALLOWED_HOSTS` |
| Database | SQLite on a volume | PostgreSQL 18 container, no published port, TLS `verify-full` (private CA), four roles (owner, identity, runtime, maintenance) created and verified by `pg-init.sh`; bind parameters are never logged |
| Secrets | none or env | root-only files, `*_PASSWORD_FILE`, mounted read-only per container; Atlas spec holds no secret value |
| Privileged jobs | `BEANLOG_MIGRATE=1` redeploy | one-shot owner / maintenance containers (`migrate.sh`, `ops.sh`); the serving container has only the runtime role |
| Backup | `alpha-backup.sh` (plain, same machine) | `backup.sh`: age-encrypted `pg_dump` + files, off-server copy, monthly restore drill (object ownership preserved), pre-migration gate in `deploy.sh` |
| Rollback | image only | `rollback.sh`: code-only when the schema is unchanged, otherwise restore of the pre-deploy backup |
| Host firewall | n/a | ufw (22/80/443) plus a `DOCKER-USER` rule blocking container access to 169.254.169.254 |
| Monitoring | `core-status.sh` | `healthcheck.sh` every 5 minutes (systemd timer), alert after two failures |

Atlas is unchanged (no patch was needed): the controller runs as a systemd unit on `127.0.0.1:9000` with a token from a
root-only file; Atlas's `X-Forwarded-Proto: http` and appended `X-Forwarded-For` are handled by the ingress and by the pinned
trusted subnet rather than by changing its nginx template (finding A-2). PostgreSQL deliberately is not an Atlas app (A-4, A-5).

