# Closed beta readiness register (Phase 8A)

Living document. Updated after every milestone. Severity: **P0** launch blocker for external users,
**P1** desirable for the beta, **P2** post-beta. Status: open / in progress / done (with evidence).
Last updated 2026-12-31 (checkpoint 4b owner-run gate results at the end of this file).

**H1-R is closed, and DB-3/DB-4 plus account-purge authorization are done.**
H1-R was independently reviewed in `BL-T1R2-review.md` (approved at
`b09df6d`); purge binding is covered by `BL-T2-T5a-review.md`; see also the
holistic `BL-T6-backend-review.md`. PostgreSQL revision `a91d7e4b82c6`
requires a committed account charge bound to the specific guess before login
or reauthentication.
BL-T1R3 fixes R1 by auditing each accepted reservation in its charge
transaction, and R3 by excluding reservation data from encrypted database
backups. R2, per-account lockout denial of service, is accepted for the closed
beta; the operator can clear a lock with `deploy/beta/ops.sh unlock EMAIL`.
Checkpoint 4 (2026-12-18) below records the security status and remaining residuals.
See [PostgreSQL](postgresql.md#committed-password-attempts-postgresql-only).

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
| H-6 | P2 | BeanLog: no top-level LICENSE (owner decision); OFL font and bundled third-party notices are shipped in the image and verified over HTTP (arm64, 2026-12-18); Python hash locks are universal and hash-enforced in the image (arm64 verified, amd64 pending buildx); Dockerfile `FROM` references were already pinned by multi-architecture index digests; Atlas docs screenshots unchecked | Build/verify the amd64 image; owner decides on a project licence. |

### PostgreSQL production readiness (audit of 2026-12-12; the PostgreSQL test tier was not run by the auditor)
Verified good: runtime role is NOBYPASSRLS/NOINHERIT/non-owner; all 30 domain tables have ENABLE+FORCE RLS; context fails closed,
is transaction-local and refused after the first query; exactly-once deduction has three layers; migrations are transactional; downgrades refused.
| ID | Sev | Finding | Plan |
|---|---|---|---|
| DB-1 | P0 | No PostgreSQL deploy path under Atlas (no secret files, no TLS certificate path, flat network, production refuses non-TLS) | Private CA + server cert, secrets as files, Postgres container with no published port, bootstrap job (M3/M4). |
| DB-2 | P0 | No PostgreSQL backup automation; pre-migration backup is only self-attested; rollback = restore | Scheduled verified `pg_dump` + photos, pre-migration gate, restore drill (M3/M5). |
| DB-3 | P1 (historical finding; done in checkpoint 4) | Runtime role could read and rewrite identity-table secrets (hashes, invite hashes) and insert sessions; identity tables had no RLS | Closed by the PostgreSQL identity-privilege revisions recorded in checkpoint 4; no longer an open owner decision. |
| DB-4 | P1 (historical finding; done in checkpoint 4) | RLS context could be set by any SQL running as the runtime role | Closed with DB-3; see the review chain in checkpoint 4. |
| DB-5 | P1 | Privileged credentials live in the serving container (migrate env stays; operator CLI is `docker exec`) | Separate one-shot migration/operator container; unset secrets before `exec uvicorn`. |
| DB-6 | P1 | Inline DB password accepted in production; `sslmode=require` does not verify the server | Refuse inline passwords in production; require `verify-full` with a private CA. |
| DB-7 | P2 | Global identity advisory lock serialises sign-in/refresh; suspected lock-order deadlock (library vs ledger); no advisory lock on `alembic upgrade`; no role connection limits; `sync_compact` has no timeouts (**per-statement and per-lock-wait timeouts added after checkpoint 5a, not a total deadline; the PG16 lock-contention test passed under independent review (beanlog-15) and its mutation check failed as expected; PG18 and rollback after an earlier workspace's purge are not covered; see `docs/progress.md`**); stale docs | Add tests/limits; documented. |

### Brew Bench iOS (audit of main 3c6fcb3)
| ID | Sev | Finding | Plan |
|---|---|---|---|
| I-1 | P0 | **Failed local saves can be persisted later on iOS 17** (probe: after `rollback()`, a later save writes the "rolled back" rows; on 17.4 even `delete()` cannot remove them). A retry then makes a second brew id, so stock is deducted twice. `rollback()` also never reverts property edits on any OS | Write through a scratch `ModelContext` that is discarded on failure (M2, in progress). |
| I-2 | P0 | No privacy manifest; UserDefaults is used | Add `PrivacyInfo.xcprivacy` (UserDefaults CA92.1, no tracking). |
| I-3 | P0 | The legacy Vapor sync card ships in Release (`http://localhost:8080` default, editable URL while signed in so a saved token can go to a typed host; ATS local-networking exception in Release) | Exclude it from beta builds; Debug-only ATS exception. |
| I-4 | P0 (distribution) | Signing cannot upload: only the free Personal Team exists | Owner purchase and App Store Connect record (approval boundary). |
| I-5 | P1 | Brew time: saving needs the timer started; value is `Int(elapsed.rounded())` and filter brews have no field to edit it; 2 s was sent as real | Editable brew time; very short or unstarted timers are "not recorded" unless confirmed. |
| I-6 | P1 | Owner's own bean list and the display name "Kiigung" are seeded into every install | Seed nothing personal in beta builds. |
| I-7 | P1 | Info.plist hard-codes version and build; `ITSAppUsesNonExemptEncryption` missing | Use `$(MARKETING_VERSION)` / `$(CURRENT_PROJECT_VERSION)`; add the key. |
| I-8 | P1 | No build-time beta server | `Beta.xcconfig` (untracked) to Info.plist `BLDefaultServer`, used as a prefill that still passes `BLServer.parse`; the hostname is visible in the IPA; testers need to reach it (owner decision: public hostname). |
| I-9 | P2 | Old Vapor Keychain item uses AfterFirstUnlock and ignores `SecItemAdd` errors; refresh background task has no expiration handler; timer lost on app termination; ~45 hard-coded strings outside `L10n`, Indonesian UI with English development region; raw server `detail`, `outcomeCode` and "engine v" text visible to users | Fix the user-facing ones in M2; others documented. |
Verified good: BeanLog tokens in Keychain (`AfterFirstUnlockThisDeviceOnly`), server pinned per request, redirects refused, no logging, HTTPS-only in Release, outbox durable, no third-party SDKs, test fixtures synthetic.

### BeanLog application security (audit of 2026-12-12; 92 isolation/auth/sync/sql-guard/photo tests passed)
Verified good: every product route needs a workspace-bound session (AST scan); isolation by query filters + SQL guard + triggers;
Argon2id with dummy-hash timing, 12-char minimum + blocklist; 256-bit tokens stored as SHA-256; refresh rotation with reuse detection;
cookies HttpOnly/Secure/SameSite=Strict; invite codes hashed and single-use; validation errors never echo input; photo type/signature/extension must agree.
| ID | Sev | Finding | Plan |
|---|---|---|---|
| S-1 | P0 | Photos keep EXIF/GPS (the project's own deployment gate says a privacy review is required before shared access) | Strip metadata on upload with no new dependency (JPEG APP segments, PNG/WebP metadata chunks); disclose in the privacy notice. |
| S-2 | P0 | No account deletion or data export; workspace deletion blocked by a trigger | Operator CLI `export-account` (JSON + photos) and `delete-account` (purge), with the trigger handled by a reviewed migration; backups keep data until rotation (documented). |
| S-3 | P1 | One large JSON body can exhaust memory (text guard reads the whole body, no cap on most `/api` routes) | Body cap (64 KB default) before the text guard, per-route larger caps for sync/import/photos. Landing before any invitation. |
| S-4 | P1 | Recovery is operator-only; e-mail never verified; invites not bound to an e-mail | Operator-issued, expiring, single-use recovery token; invite bound to an e-mail at creation; documented identity check. No outbound e-mail without owner approval. |
| S-5 | P1 | Failure counter is shared if `BEANLOG_FORWARDED_ALLOW_IPS` is missing (committed specs omit it; only the tailnet example sets it) | Beta spec sets it; `core-status` check; startup warning. |
| S-6 | P2 | Lockout can be abused (5 failures lock the account 15 min); no admin unlock | Add `unlock-account`; per-address component later. |
| S-7 | P1 | Invites cannot be listed or revoked | `list-invites`, `revoke-invite`. |
| S-8 | P2 | Audit events carry no address/user-agent; no per-workspace storage quota; no CSP/HSTS/frame headers on app pages; `/docs` and `/openapi.json` public; invalid/leaky signal for other-workspace public ids; floating base-image tags; unused `python-multipart`; backups unencrypted; production Python 3.12 vs tests 3.10 | Headers, docs off in production, and image pinning are done in M5/M8; the rest is documented. |

## Progress ledger (checkpoint 1, 2026-12-12)
Branches (local, unmerged): BeanLog `feat/beta-readiness`; Brew Bench `feature/phase-7f-reliability`; Atlas untouched.
| ID | State | Evidence |
|---|---|---|
| I-1 failed saves (iOS 17) | **done** | Probe on iOS 17.4 and 26.3 showed the cause (ghost inserts persisted by a later save; edits never reverted). Fix: failed batches delete their own inserts and restore cursor fields. Hermetic suite **144 tests, 0 failures** on iOS 17.4, 18.2 and 26.3 (was 2 failing on 17.4). New tests read through a fresh context and fail on the old code on 17.4 (mutation check). |
| I-2 privacy manifest, I-7 version/encryption keys | **done** | `PrivacyInfo.xcprivacy` bundled; Release build shows `CFBundleShortVersionString`, `CFBundleVersion`, `ITSAppUsesNonExemptEncryption=false`. |
| I-3 legacy sync in beta builds, I-6 seed data, I-8 build-time server | **done** | `BEANLOG_BETA_SERVER` build setting; unsigned Release build verified (`BLBetaServer=https://beta.example.test`). Beta builds hide the Vapor card, the localhost default, catalog calls and the owner's seed beans, and sign in only to the fixed server. UI-level beta behaviour is not yet exercised by an automated UI test. |
| I-5 brew time | **done** | Editable filter time; under 15 s is proposed as "not recorded" and 0 is omitted from the operation (tests). |
| S-1 photo metadata | **done** | `app/photos/metadata.py`: EXIF/GPS/XMP/IPTC removed for JPEG/PNG/WebP, orientation kept; malformed files refused; uploads store the stripped file. 12 new tests + existing photo suite. Photos stored before today are unchanged (none are real user data). |
| S-3 body cap | **done** | 16 KiB on `/api/v1/auth/*`, 256 KiB on other JSON, before the body is read; 4 tests. |
| S-2 export/delete | **partly at this checkpoint** | Operator `export-account` and `delete-account` (SQLite, one transaction, triggers restored, dry run); 6 tests incl. isolation from another account. PostgreSQL deletion was open then; **superseded by checkpoint 4**. |
| S-6, S-7 | **done** | `unlock-account`, `list-invites`, `revoke-invite`. |
| Feedback | **API done, screens open** | `POST /api/v1/feedback` (+ screenshot) with limits and tests; web and iOS screens are not built. |
| H-3, H-4 | **done** | tailnet name and team id removed from tracked files. |
| Docs | **done (drafts)** | `docs/beta/privacy-and-terms.md`, `friend-guide.md`, `operator-runbook.md`; owner placeholders remain. |

### Still open for the beta (in order)
1. **S-4 recovery**: expiring single-use token (schema change, paired migrations) and invite bound to an e-mail; S-5 beta spec + status check.
2. **M3 PostgreSQL (checkpoint-1 plan; superseded by checkpoint 4 for DB-3/DB-4):** DB-1..DB-6 covered roles/secrets/TLS verify-full, a separate migration container, `pg_dump` backup and drill, and PG deletion. The earlier DB-3/DB-4 owner decision is no longer open; those findings are done.
3. **M4/M5 Atlas Linux**: Caddy ingress (A-1, A-2), secret files (A-3), Postgres as an app (A-4), stop timeout (A-5); rehearsal on the disposable Colima daemon.
4. **M2 remainder**: web and iOS feedback screens, localization/terminology audit, UX states pass, background-sync evaluation, UI tests for beta mode.
5. **M7 multi-user acceptance and load test**; **M8** independent reviews and final regression tiers; **M6** TestFlight checklist (needs the owner's paid membership and a bundle-id decision); provider/cost comparison (needs current prices); **M10** launch package.
6. **2026-12-24 — P1: backup race, restore drill early cleanup and parked proposed-fix blockers.**
   - **Live today: the backup snapshot race.** The backup takes the PostgreSQL snapshot before archiving photo and feedback files; a photo deletion or account purge between those steps can produce an archive whose restored photo rows reference missing files, or whose files digest does not match the archived content and is rejected on restore. This affects operators taking or restoring backups for real users while the app is active. Until the work resumes, **stop the app** before taking or restoring a backup, take backups one at a time, and make a fresh backup before any restore on a server with real data.
   - **Live today: restore drill early cleanup.** In drill mode, `VOL` is `beanlog-drill-<epoch seconds>` using `date -u +%s`, and an EXIT trap registered before the script creates the volume runs `docker volume rm "$VOL"`. If the drill fails early, it can therefore remove a pre-existing Docker volume with exactly that name. The likelihood is very low in normal use because the timestamped name must collide with a volume someone created with that exact name; as a precaution, do not create Docker volumes named `beanlog-drill-*`. Two drills do not overlap in normal use, even when started in the same second: `restore.sh` takes an exclusive lock (`deploy/beta/restore.sh:21`, `deploy/beta/lib.sh:60-69`) before it sets the timestamp or the EXIT trap, so the second one stops without running cleanup. Do not set `BETA_LOCK_HELD` by hand, because that skips the lock. **Operator warning:** run `restore.sh drill` on a backup before relying on it and keep the pre-restore backup until the restore is verified, because the live path restores the database and files before verification (`deploy/beta/restore.sh:154-157`); a files-digest mismatch or incomplete restored photo files then set `mismatch=1` (`deploy/beta/restore.sh:162-165`, with `check_photos` requiring every photo row to have its file at `deploy/beta/restore.sh:88-98`), and any mismatch exits 1 (`deploy/beta/restore.sh:168-170`).
   - **Parked proposed fix: two blockers found in review.** In the unshipped restore-integrity implementation, the EXIT trap's scratch-volume cleanup can delete an unused Docker volume with the same name even if the backup fails before creating its own scratch volume. Separately, an entry replaced with a symlink or another unsupported type between inspection and listing can be silently omitted, allowing the backup to report success with an incomplete archive. Restart trigger: a real server to test Atlas stop/start.

## Progress ledger (checkpoint 2, 2026-12-17, backend)
Branch `feat/beta-readiness`. Endpoint contract: `docs/contracts/beta-account-api.md`. SQLite head `e7b2c9d4a186`, PostgreSQL head `b3e8a5c1d7f9` (the second revision is PostgreSQL-only).
| ID | State | Evidence |
|---|---|---|
| S-4 recovery, bound invites | **done (backend)** | `issue-recovery` CLI (1 h default, 4 h max, single use, digest only, older tokens superseded); `POST /api/v1/auth/recovery/redeem` (new password, all sessions revoked, lockout cleared, generic `recovery_invalid`, 10 failures per client per 15 min); `create-invite --email` (mismatch is the generic `invite_invalid`); paired migrations. `tests/test_recovery_and_invites.py` (19 tests, both backends). Operator runbook `docs/beta/operator-runbook.md` still shows the old `create-invite` and needs the new flags (not edited: other owner). |
| S-2 account deletion and export | **done** | `DELETE /api/v1/account {password}` and `GET /api/v1/account/export[?format=zip]`; SQLite purge unchanged in mechanism, PostgreSQL purge through the reviewed `SECURITY DEFINER` function `beanlog_purge_account` (guard triggers stay enabled, bypass only for that function). Operator `delete-account` now works on PostgreSQL. `tests/test_account_api.py`, `test_account_isolation.py`, `test_pg_account_purge.py`. Backups keep data until rotation (documented in the privacy notice). |
| S-5 proxy/headers | **done (backend)** | Preflight warns when `BEANLOG_FORWARDED_ALLOW_IPS` is unset and refuses when `BEANLOG_PUBLIC_BASE_URL` is https; docs/openapi off in production; nosniff, frame-deny, CSP, HSTS only for an https public URL; browser Origin pinned to the public URL; no CORS (tested); fixed 500 body. The entrypoint and the Atlas specs (deploy-owned) must set `BEANLOG_FORWARDED_ALLOW_IPS` and `BEANLOG_PUBLIC_BASE_URL`. |
| DB-6 | **done** | Production refuses an inline password in `BEANLOG_*DATABASE_URL` (use `*_PASSWORD_FILE`) and, over a network, anything but `sslmode=verify-full` with an absolute `sslrootcert` (preflight also checks the file exists). Loopback keeps the weaker modes. |
| DB-5 | **partly** | The serving process drops the migration and maintenance variables at start, and `python -m app.ops.runtime_env` prints `unset` lines for the entrypoint. This does **not** remove them from `/proc/<pid>/environ` or `docker inspect`; a separate one-shot migration/operator container is still needed. |
| DB-3/DB-4 and purge authorization | **done (checkpoint 4)** | The runtime purge derives the account and workspace from the verified session; it does not accept a caller-supplied workspace ID. See `BL-T2-T5a-review.md`. |
| Review fixes (backend) | **done** | Body cap on every `/api` write regardless of Content-Type or method; account deletion serialised with workspace writes (PostgreSQL migration `c9f4a7d2e6b1`, now the PostgreSQL head) and writes to a deleted workspace refused (`session_invalid`); feedback purged and exported with the account; `list-feedback` escapes control characters; JPEG motion-photo trailers truncated at the primary EOI; `BEANLOG_PUBLIC_BASE_URL` normalised to the browser `Origin` form; export needs same-origin, 2 at once, zip capped at 200 MB. |

## Progress ledger (checkpoint 3, 2026-12-17 21:20 WIB, integration)
Branch `feat/beta-readiness` (BeanLog, local, unpushed, **not merged to main**). Brew Bench: `feature/phase-7f-reliability` in `~/brew-bench-worktrees/phase-7f` (unmerged). Atlas: untouched (`a746107`).
Integrated here: backend (checkpoint 2 + review fixes), frontend (`feat/beta-frontend`, `-2`), deploy package (`feat/beta-deploy`, `-2`, `-3`), acceptance scripts (`c5552a5`).

| Gate | Result (run this day) |
|---|---|
| SQLite backend suite (integrator re-run on merged head) | 1461 passed, 256 skipped (PostgreSQL-only), 0 failed |
| PostgreSQL 16 tier (backend agent, Colima `atlas-test`) | 1448 passed, 269 skipped, 0 failed. PG 15/18 not run |
| Frontend | lint clean, `tsc -b` clean, 46 unit tests pass (integrator re-run) |
| Browser acceptance (real backend, production mode, https host mapping) | 23/23: CSP clean, invite, register, coffee+bag+photo, recovery, export JSON/ZIP, feedback, delete |
| Multi-user HTTP acceptance (3 concurrent users, 78 cross-account routes, sync, recovery, rate limits) | SQLite 112/112, PostgreSQL 16 112/112 |
| Linux rehearsal (Ubuntu VM on Colima `atlas-test`) | 158 checks, 0 failing after fixing one test bug: install, Caddy HTTPS, spoofing, secrets, verify-full, backup/restore drill, forward migration, failed-deploy rollback, locking, retention, operator CLIs |
| Independent reviews | backend (1 P1 + 7 P2, all fixed); deploy + iOS (0 P0, 5 P1: 4 deploy fixed and rehearsed; iOS duplicate-brew P1 handed to the iOS agent, see its report) |

Open, by severity (checkpoint 3; backend status superseded by checkpoint 4)
- P0 for the external launch (owner-only): server, domain/DNS, backup target, age key, real ACME/reboot/port-scan acceptance; Apple membership and App Store Connect record; public HTTPS beta hostname set as `BEANLOG_BETA_SERVER`; privacy-notice URL and owner placeholders.
- P1: DB-5 completed only for `/proc`; Python hash-lock arm64 image verified (amd64 pending); background sync and local notifications not implemented; Package.resolved is now tracked.
- P2: PG 15/18 and amd64 images remain untested at this checkpoint; the same-account purge residual is documented.
Next executable task: merge the iOS branch after its confirmation run and re-check this table; owner actions are in `docs/testflight-beta.md` (Brew Bench) and `docs/beta/operator-runbook.md`.

## Progress ledger (checkpoint 4, 2026-12-18, BL-T6 backend review)

| ID | State | Evidence |
|---|---|---|
| S-2 account deletion/export | **done** | PostgreSQL account deletion uses the reviewed, session-scoped purge; the operator/export paths are covered in checkpoint 2. See `BL-T2-T5a-review.md`. |
| DB-3 / DB-4 | **done** | PostgreSQL identity privileges, `SECURITY DEFINER` entry points and forced RLS are shipped through `d8f2a6c4b901`, `e5a91c7d4b02`, `f3c821a70d46`, `a91d7e4b82c6` and `c48ba6e2d709`. Reviewed in `BL-T1-review.md`, `BL-T2-T5a-review.md`, `BL-T1R-review.md`, `BL-T1R2-review.md`, `BL-T1R3-review.md` and `BL-T6-backend-review.md`; H1-R is closed. |
| Account-purge authorization | **done** | The runtime purge derives both IDs from `bl_bound()` and cannot target an arbitrary workspace ID. See `BL-T2-T5a-review.md`. |
| R2 per-account lockout DoS | **accepted for the closed beta** | The operator can clear a lock with `deploy/beta/ops.sh unlock EMAIL`. |

Remaining backend residuals and gates: T2-L1 (SQL in a verified transaction can purge the caller's own account; accepted and documented); challenge salt parameters reveal whether an email is registered; DB-5 remains partial; the full PG18 tier and updated Linux rehearsal remain integration gates. The targeted PG18 review run passed 275 tests; the full PG16 tier passed 1537 tests with 270 skipped on `8f37052`.

## Checkpoint 5a — review fixes after freeze (2026-12-19)

Addendum to the BL-T8 freeze (Checkpoint 5, recorded on the freeze branch). The candidate head moved from `41473b6` to `756500a`; nothing above was rewritten.

- A batched cross-model review of the post-freeze commits found 0 Critical and 0 High findings. The dependency locks, the `CodeInput` fix and the proxy-address commits were approved.
- **A-L1 / A-L2:** `ATLAS_PROXY_ADDR` is validated by one shared helper, and an invalid value now fails before deploy or rollback does anything (`cfcb3b4`, `756500a`).
- **Verification:** `bash -n`, a temporary shell harness and a 6/6 stub probe. The full Linux rehearsal was not rerun for this validation-only change (the default value is unchanged).

## Progress ledger (checkpoint 4 re-run, 2026-12-31, gates on `release/public-v0.1` head `3319463`)

This is the "checkpoint 4" re-run that was requested after checkpoint 3 (`0b5ed2b`). It does not replace checkpoint 4
of 2026-12-18 or checkpoint 5a above. Run on the owner's Mac (macOS, arm64) inside a sandboxed agent session, on
branch `chore/beta-readiness-gates` at `3319463` with only this document changed.

**Result: the readiness gate is not complete.** Frontend gates passed. The SQLite tier has one failure caused by the
sandbox, and the PostgreSQL tier and all acceptance scripts were not run.

| Gate | Command | Result |
|---|---|---|
| Python dependencies | `uv venv --seed --python 3.12 .venv`, `uv pip install --python .venv/bin/python --require-hashes -r requirements-dev.lock.txt`, `.venv/bin/python -m pip check` (in `backend/`, with `UV_NATIVE_TLS=0 UV_SYSTEM_CERTS=0`) | installed from the hash lock on Python 3.12.16; "No broken requirements found" |
| Backend, SQLite full tier | `BEANLOG_TEST_WORKERS=2 scripts/test.sh regression` | **FAILED: 1674 passed, 1 failed, 351 skipped** (113 s) |
| Frontend lint (Node 24.24.0) | `npm run lint` | passed, exit 0 |
| Frontend types (Node 24.24.0) | `npm run typecheck` (`tsc -b`) | passed, exit 0 |
| Frontend unit tests (Node 24.24.0) | `npm test` | 661 passed in 49 files |
| PostgreSQL 16 tier | `scripts/pg-dev.sh up 16 && scripts/test.sh postgresql 16` | **not run.** `colima status --profile atlas-test`: `colima [profile=atlas-test] is not running`; `scripts/pg-dev.sh status` refuses because the daemon is not reachable |
| Multi-user HTTP acceptance, SQLite | `backend/.venv/bin/python backend/tests/acceptance/beta_multiuser.py --workdir <scratch>` | **not run.** It starts uvicorn on a loopback port; this session cannot bind local ports |
| Multi-user HTTP acceptance, PostgreSQL 16 | the same with `--backend postgresql` after `eval "$(scripts/pg-dev.sh env 16)"` | **not run.** Both blockers above |
| Browser acceptance | `node docs/qa/beta-browser-acceptance.mjs` (setup in `docs/qa/beta-acceptance.md`) | **not run.** It needs a local HTTPS server and headless Chrome, neither available to this session |
| Alpha acceptance | `python scripts/alpha_acceptance.py seed\|verify\|limits BASE ...` | **not run.** It needs a running server; the live alpha was not touched |

The one failure is `tests/test_assistant.py::test_engine_requests_ignore_proxy_environment`: the test starts its own
`HTTPServer` on `127.0.0.1` and the sandbox rejects the bind (`PermissionError: [Errno 1] Operation not permitted`).
Its proxy assertions therefore did not execute. It has to be re-run where local ports can be bound.

Not checked: PostgreSQL 15 and 18, `npm run build`, the Linux rehearsal, image builds (arm64 and amd64), the other
`docs/qa/*.mjs` scripts, and GitHub CI results for this head (`gh` failed TLS verification in the sandbox).

To close this checkpoint: re-run the SQLite tier and the acceptance scripts where local ports can be bound, and run
the PostgreSQL 16 tier with Colima `atlas-test` started.

### PRs merged since checkpoint 3

`0b5ed2b..3319463` references PRs #1 to #53 in its first-parent history (from `git log`; the GitHub API was not
queried). It also contains commits made without a PR (2026-12-17 to 2026-12-21), not listed here.

| PR | Date | Commit subject |
|---|---|---|
| #1 | 2026-12-23 | merge of branch `claude-read-packages` |
| #2 | 2026-12-23 | docs: fix public README startup, add security and contributing policy, prove sync_compact rollback on PostgreSQL |
| #3 | 2026-12-23 | fix(deploy): make restore fail on missing or malformed photo files and document the delete race |
| #4 | 2026-12-23 | fix: cap account export on actual bytes, read one consistent snapshot |
| #5 | 2026-12-23 | perf: batch per-row queries in experiment arm reads |
| #6 | 2026-12-24 | merge of branch `pr-checks` |
| #7 | 2026-12-24 | merge of branch `codex-project-skills` |
| #8 | 2026-12-24 | fix: keep database and error details out of logs |
| #9 | 2026-12-24 | perf: batch experiment and brew read queries |
| #10 | 2026-12-24 | refactor: move shared validation helpers into core/validation |
| #11 | 2026-12-24 | refactor: give sync a public brewing API instead of private imports |
| #12 | 2026-12-24 | fix: release the database connection before an export download and document the accepted deletion window |
| #13 | 2026-12-24 | fix: open a brew whose experiment was just deleted instead of returning a 500 |
| #14 | 2026-12-24 | fix: raise input border, toast and small-text contrast to WCAG levels |
| #15 | 2026-12-24 | test: guard package boundaries with an import allowlist |
| #16 | 2026-12-24 | docs: record the parked backup race as a P1 risk in the beta ledger |
| #17 | 2026-12-24 | feat: serif display titles and sentence-case eyebrows on every page |
| #18 | 2026-12-24 | refactor: move feedback rules, cookie clearing and zip assembly out of the routers |
| #19 | 2026-12-24 | feat: Overview hero band with three linked figures and the approved hero and crema colour tokens |
| #20 | 2026-12-24 | feat: add the Go AI engine with a mock provider and the off-by-default taste-DNA assistant |
| #21 | 2026-12-24 | feat: roast-led coffee artwork, approved roast colour tokens and a refined library card |
| #22 | 2026-12-24 | feat: split-layout sign-in page with a hero panel |
| #23 | 2026-12-24 | feat: brew detail ticket band with parameter line, step timeline and verdict panel |
| #24 | 2026-12-24 | feat: insights figures, bars and chart palette in the crema tokens |
| #25 | 2026-12-24 | feat: add purchased_weight_mg to the coffee response for the library stock meter |
| #26 | 2026-12-24 | feat: Instrument Serif display font and a system, light, dark theme toggle |
| #27 | 2026-12-24 | refactor: one shared sub-nav, scale and figures style and rectangular origin status chips |
| #28 | 2026-12-24 | feat: stock meter on the library coffee card |
| #29 | 2026-12-24 | feat: crema-ink main accent in place of green, with green kept for Ready only |
| #30 | 2026-12-24 | feat: Archivo type and the shelf colour tokens across the app |
| #31 | 2026-12-24 | feat: sign in as a bag label in the new type and colours |
| #32 | 2026-12-24 | feat: five sections in the header and the phone tab bar |
| #33 | 2026-12-24 | feat: guided brew timer with pinned step readout |
| #34 | 2026-12-25 | feat: shelf home, shared bag component and bag detail |
| #35 | 2026-12-25 | feat: coffee detail with brew comparison |
| #36 | 2026-12-25 | feat: coffee library flavour filter |
| #37 | 2026-12-25 | feat: add coffee with live bag preview |
| #38 | 2026-12-25 | feat: save a brew with remaining weight and kept tasting |
| #39 | 2026-12-25 | feat: tastings as cups |
| #40 | 2026-12-25 | feat: scores by roast on insights |
| #41 | 2026-12-25 | feat: bag photo outline |
| #42 | 2026-12-25 | feat: photo problems with a fix |
| #43 | 2026-12-28 | fix: page frame and type scale from the handoff |
| #44 | 2026-12-28 | fix: secondary links in the page header, no extra navigation row |
| #45 | 2026-12-28 | fix: add coffee and coffee detail follow the handoff |
| #46 | 2026-12-28 | fix: taste, save a brew and sign-in follow the handoff |
| #47 | 2026-12-28 | fix: coffees and insights follow the handoff |
| #48 | 2026-12-28 | fix: brew timer follows the handoff |
| #49 | 2026-12-28 | fix: photo chooser, outline and upload follow the handoff |
| #50 | 2026-12-28 | fix: photo section on the coffee page follows the handoff |
| #51 | 2026-12-28 | fix: photo error states follow the handoff |
| #52 | 2026-12-28 | chore: let the harness check the app with demo data before a review |
| #53 | 2026-12-28 | fix: unsupported non-HEIC photos use the regular chooser on phones |

## Progress ledger (checkpoint 4b — owner-run readiness gates, 2026-12-31, code `3319463`)

The owner (Kiigung) ran these commands on 2026-12-31 and pasted the terminal output; an agent did not re-run them.
They ran on a local `release/public-v0.1` checkout that appeared to be one commit behind origin (PR #54, docs only),
so the code under test was `3319463`.

| Gate | Command | Owner-pasted result |
|---|---|---|
| Backend, SQLite regression tier | `BEANLOG_TEST_WORKERS=2 scripts/test.sh regression` | **1675 passed, 351 skipped, 0 failed** (86 s). This replaces the earlier sandbox-only failure of `test_engine_requests_ignore_proxy_environment`, which failed only because the sandbox blocked a loopback port bind. |
| Backend, PostgreSQL 16 tier | `scripts/pg-dev.sh up 16 && scripts/test.sh postgresql 16` | **1750 passed, 276 skipped, 0 failed** (266 s), using Colima profile `atlas-test` and PostgreSQL 16.16. |
| Multi-user HTTP acceptance, SQLite | `backend/.venv/bin/python backend/tests/acceptance/beta_multiuser.py --workdir <scratch>` | **RESULT 112 passed, 0 failed** (112 checks). |
| Multi-user HTTP acceptance, PostgreSQL 16 | the same with `--backend postgresql` after `eval "$(scripts/pg-dev.sh env 16)"` | **RESULT 112 passed, 0 failed** (112 checks). |
| Browser acceptance | `node docs/qa/beta-browser-acceptance.mjs` | **NOT RUN:** `ERR_MODULE_NOT_FOUND` for the package `playwright-core`; the setup in `docs/qa/beta-acceptance.md` is needed first. |
| Alpha acceptance | — | **Not run.** |
| PostgreSQL 15 and 18 | — | **Not run.** |

## Progress ledger (checkpoint 4c — owner-reported browser acceptance addendum, 2026-12-31)

On 2026-12-31, the owner (Kiigung) ran `node beta-browser-acceptance.mjs` against a throw-away production-mode server using synthetic data, self-signed HTTPS and `playwright-core` installed in a scratch directory, and reported the single word `pass`. This is an **owner-reported PASS**; the pass count and browser used were not supplied, and an agent did not re-run it. The last recorded count remains **23 of 23** from checkpoint 3.

The code-side gates are recorded as complete. Alpha acceptance and PostgreSQL 15 and 18 remain **not run**.
