# Closed beta readiness register (Phase 8A)

Living document. Updated after every milestone. Severity: **P0** launch blocker for external users,
**P1** desirable for the beta, **P2** post-beta. Status: open / in progress / done (with evidence).
Last updated: 2026-12-12 (Milestones 0-1 in progress).

## Gates that stay closed until the owner approves
Purchasing a server, domain, e-mail service or Apple membership; accessing external accounts;
deploying to external infrastructure; public exposure; uploading to TestFlight; sending invitations;
migrating personal data; changing physical-device installs; pushing, remotes, history rewrites.

## M0: Phase 7E.1 acceptance (checked 2026-12-12)
| Item | State |
|---|---|
| Personal account exists | yes (2 accounts); workspace separate, **0 records** (counts only, no content read) |
| Synthetic workspace intact | yes: 1 coffee, 1 bag, 1 brew, 1 roaster |
| Docker Desktop starts at login | yes (setting is on) |
| Tailscale starts at login | **owner to confirm** (cannot be read from the CLI) |
| Atlas controller launchd agent | loaded; start-from-scratch path **not yet proven** (needs the owner's restart) |
| Scheduled backups | healthy; verified backups present |
| Phase 6 alpha retired | yes (stopped, volume and archive kept) |
| Cold-start restart | **owner-dependent** (Mac uptime 10 days): restart, wait 3-5 min, then `deploy/core-status.sh` |
| Phone account switch | **owner-dependent**: sign out of the synthetic account, sign in with the personal one |

## M1: findings from the audits
### Atlas (audit of `~/Projects/atlas` main a746107)
Atlas is a one-host, loopback-only Docker orchestrator built for a trusted single-user host.
| ID | Sev | Finding | Plan |
|---|---|---|---|
| A-1 | P0 | No TLS, ACME, redirect or HSTS; the proxy never binds beyond loopback | A dedicated external TLS ingress (Caddy) in front of the Atlas proxy is **required**, not optional. Document and rehearse it. |
| A-2 | P0 | `X-Forwarded-Proto` is hard-wired to `http` and `X-Forwarded-For` is appended, so a client-supplied value can pass through | BeanLog must not trust the proxy chain for scheme; use a fixed public base URL and trust only the ingress hop. Decide: patch Atlas nginx template (preserve the ingress value) or make BeanLog derive scheme from config. |
| A-3 | P0 | No secret store; env is plain JSON in the spec and visible in `docker inspect` | Secrets as files on a root-only volume read by the entrypoint (`*_FILE`), spec holds no secret values. |
| A-4 | P1 | No database app type; Postgres would need a dummy `host_port`, a route and a memory limit; every app can reach every other app | Use `atlas-network` with a non-routed Postgres, authenticate with scram, bind only the app role. Narrow Atlas change only if the dummy port cannot be avoided. |
| A-5 | P1 | App stop timeout is Docker's 10 s default and not configurable; Postgres could be killed mid-checkpoint | Image `STOPSIGNAL`/`--stop-timeout` via a small Atlas change, or a wrapper image. |
| A-6 | P1 | Body limit fixed at 12 MiB; photo uploads above that get 413; proxy read timeout 60 s | Enforce the same limit in BeanLog (client messaging) and document. |
| A-7 | P1 | Redeploy stops the old container before starting the new one; a SIGKILL of the controller mid-redeploy can leave the app stopped | Runbook: backup before every redeploy; `atlas apps rollback`. |
| A-8 | P1 | Rollback does not restore data; no backup hooks | Own backup scripts (exist for SQLite; extend to PostgreSQL). |
| A-9 | P1 | `DOCKER-USER` rule needed to block app egress to the cloud metadata address 169.254.169.254 | Firewall checklist. |
| A-10 | P2 | One shared controller token, no rate limit or audit log; no per-app custom domain (base-domain routes only); Docker 28 / linux-amd64 tested only; no release binaries | Documented. |

### Publication hygiene (all three repositories)
| ID | Sev | Finding | Plan |
|---|---|---|---|
| H-1 | P0 (publication, not beta) | Brew Bench has no LICENSE or NOTICE; bundles `catalog_seed.json` (third-party product data with source URLs) and `engine.js` | Owner chooses a licence; confirm catalog data may be redistributed. Blocks any public repo, not a closed TestFlight beta. |
| H-2 | P0 (publication) | Brew Bench history has 5 commits authored and committed as an AI identity (already published) | Owner decision (already documented in `docs/git-attribution-audit.md`); no rewrite. |
| H-3 | P1 | The tailnet host name is in tracked docs (`connected-alpha.md`, `personal-alpha.md`) | Forward commit: replace by a placeholder and keep the real value in the operator's private notes. |
| H-4 | P1 | `renew-dev-app.sh` has the Apple team id as a default | Make it an environment variable. |
| H-5 | P1 | Brew Bench: no `Package.resolved` tracked for Server/Shared; fixture `ws7d_workspace.store` not inspected | Track the lockfile; check the store holds synthetic data only. |
| H-6 | P2 | BeanLog: no top-level LICENSE; OFL font licence texts only in `node_modules`; requirements have no hashes; Dockerfile uses floating tags; Atlas docs screenshots unchecked | Before distribution of an image or bundle: add notices, pin digests. |
