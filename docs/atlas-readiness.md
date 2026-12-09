# Atlas deployment readiness (read-only assessment)

Status: **historical assessment, superseded by `docs/deployment.md`** (the gaps below were closed on 2026-12-09). Originally: **assessment only**. Nothing here has been built, and neither Atlas nor any deployment was touched. Target: a **private single-user Atlas alpha**. Public authentication, tenant isolation and account management are later SaaS work and are out of scope.

## What exists today
- FastAPI app (`app.main:app`), SQLite via `BEANLOG_DATA_DIR` / `BEANLOG_DATABASE_URL`, photos under `BEANLOG_DATA_DIR/photos`, explicit Alembic migrations (head `f8a3c6e2d915`, never run at startup), `/health` and `/health/ready` (database check).
- Vite-built SPA in `frontend/dist`; locally served by `vite preview` with an `/api` proxy. **FastAPI does not serve it yet.** `Dockerfile` and `deploy/` are placeholders.
- Settings: `BEANLOG_ENV` (development|test|production), `BEANLOG_DATA_DIR`, `BEANLOG_DATABASE_URL`, `BEANLOG_TIMEZONE` (IANA; decides "today" and all date-range analytics).

## Gaps and the shape of each fix (Proposed)
| Area | Needed |
|---|---|
| Image | Multi-stage Dockerfile: Node stage builds `frontend/dist`; Python 3.10-slim stage installs `requirements.txt`, copies `backend/` and `dist/`. No dev dependencies, no `.venv`, `.env`, `preview-data` or `data` (extend `.dockerignore`). |
| Serving | Mount `dist/` in FastAPI (static assets + SPA fallback to `index.html` for non-`/api` paths), one process, one port. Same-origin, so no CORS. |
| Persistence | One volume mounted at an absolute `BEANLOG_DATA_DIR` holding `beanlog.db` and `photos/`. Existence checks do not prove a real mount: verify the mount in the platform config. SQLite with one writer: run exactly **one replica**. |
| Migrations | Explicit one-shot step before the app starts (`alembic upgrade head`), run as a release/init command, never in app startup. Take a backup first; refuse to start the app on a schema older than head (readiness should report it). |
| Environment | `BEANLOG_ENV=production`, `BEANLOG_DATA_DIR=/data`, `BEANLOG_TIMEZONE=<owner zone>`. No secrets exist yet. |
| Health | Liveness `GET /health`; readiness `GET /health/ready` (DB reachable). Add a schema-revision check to readiness. |
| Non-root | Create a fixed non-root user; the volume must be writable by that uid; read-only root filesystem is feasible (only `/data` and a temp dir are written). |
| Backup/restore | Stop writes, copy `beanlog.db` and `photos/` together (or SQLite `.backup` plus photos); restore both from the same point; run `python -m app.photos.maintenance` afterwards. Document RPO; schedule outside the container. |
| Redeploy | Back up, stop old instance (single writer), run migration, start new image, check `/health/ready`, keep the previous image and backup for rollback (downgrades are not guaranteed lossless). |
| Private access | The API has **no authentication**. For the alpha, expose it only behind Atlas's private access layer (VPN / identity-aware proxy / private network) and never on a public URL. |

## Atlas compatibility requirements to confirm with the Atlas owners
Single replica with a persistent volume and a stable uid; a pre-start migration/release hook; health and readiness probe paths; environment-variable injection; private (non-public) ingress with an identity layer in front; backup/snapshot of the volume; resource floor of a small container (SQLite + Python).

## Blockers before an alpha
1. FastAPI static/SPA serving and the production Dockerfile (not written).
2. Authentication is absent: private network access is the only protection.
3. Personal database upgrade (`backend/data/beanlog.db` is still at an older revision) must be an explicit, backed-up owner action.
4. Photos retain EXIF/GPS as uploaded (ADR-5); consider stripping before any shared access.
5. Confirm Atlas supports a writable persistent volume with a single replica.
