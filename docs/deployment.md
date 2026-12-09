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

## Deployment specifications (secret-free)
- `deploy/atlas-beanlog.json` — normal. `BEANLOG_ENV=production`, `BEANLOG_DATA_DIR=/data`, `BEANLOG_DATABASE_URL=sqlite:////data/beanlog.db`, `BEANLOG_TIMEZONE=Asia/Jakarta`, 256 MiB, 0.5 CPU, readiness `/health/ready` (60 s).
- `deploy/atlas-beanlog-migrate.json` — identical plus `BEANLOG_MIGRATE=1`. Use it only to initialise an empty volume or to apply a reviewed schema change (below). **The flag is not one-time:** it stays in the container configuration across restarts, so always redeploy the normal spec afterwards.

## Startup gate (`python -m app.ops.preflight`, run by the entrypoint)
Normal mode never migrates. It refuses to start unless: `BEANLOG_ENV=production`; not root; `/data` is a real mount point and writable by the runtime user; the database is exactly `/data/beanlog.db`; no `.migration-failed` marker exists; the database exists, is at the image's Alembic head and passes `quick_check` and `foreign_key_check`.
With `BEANLOG_MIGRATE=1` it additionally: initialises a missing database only in an empty directory; for an older known revision, verifies integrity and writes a pre-migration SQLite copy to `/data/backups/`; runs `alembic upgrade head`; verifies head and integrity. Unknown or unversioned databases are never migrated. A failed migration writes `/data/.migration-failed`, which blocks every later start (normal or migrate) until you restore a backup and remove the file. The pre-migration copy lives on the same volume and does not replace a coordinated backup.
Production `/health/ready` checks database connectivity **and** the Alembic revision, never creates a database, and answers with fixed sanitized bodies.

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
Atlas's built-in readiness probe half-closes its connection right after sending the request. uvicorn treats that as a disconnect and sends no response, so the probe times out even though the app is healthy. The image therefore declares a Docker `HEALTHCHECK` on `/health/ready`; Atlas counts a healthy container as ready. This is an Atlas behaviour to decide on separately.

## Private-access boundary and residual risks
Enforced and tested: the Atlas proxy and the app's `host_port` bind `127.0.0.1` only; requests to the Mac's LAN address on 8080, 8002 and 9000 are refused; the controller answers 401 without the token; the container is non-root, unprivileged, has no Docker socket and only the one volume; no tunnel or forward is configured.
**Not protected:** any local user or process on the Mac, any browser tab (an unauthenticated API is exposed to CSRF or DNS rebinding), and any container. Measured: a container on the default bridge reaches the app through `host.docker.internal:8080`, `host.docker.internal:8002` and the `atlas-network` address; containers on `atlas-network` reach `beanlog:8000`. Do not store sensitive personal records in this alpha. Photographs keep EXIF and GPS data (ADR-5); a privacy review is required before any shared access. `/docs` and `/openapi.json` stay enabled.

## Limitations
Atlas has no browser dashboard verification here (needs the operator password). Atlas's integration test tier was not run: it requires a disposable daemon and refuses Docker Desktop. A catch-all SPA route changes edge behaviour only for unknown paths (trailing-slash redirects and 405 vs 404 on unknown API paths).
