# Identity and workspaces (Phase 7A, ADR-10)

Status: **Implemented on branch `feat/identity-workspaces` (Phase 7A, owner brief
2026-12-09); not deployed** — the private alpha still runs the Phase 6 image and schema.
Decisions below were taken under the brief's delegated authority; those not named in the
brief itself are marked *(Proposed)* until the owner confirms them. Scope: accounts, device
sessions, one private workspace per account, workspace ownership of every record, public
UUID identifiers. Not in scope: mobile sync, Brew Bench changes, PostgreSQL, email
delivery, password recovery by email, social login, team collaboration.

## 1. Decisions

| # | Decision | Why |
|---|---|---|
| 1 | **Shared database, logical ownership** by `workspace_id` on every user-owned table, children included (owner decision §1.2) | One schema for SQLite now and PostgreSQL later; row-level ownership maps directly onto PostgreSQL row-level security |
| 2 | `user_account` 1──1 personal `workspace` through `workspace_membership` (role `owner`; one owner membership per user and per workspace, enforced by partial unique indexes) | Single private workspace per account now; the membership table keeps team workspaces possible without building them |
| 3 | *(Proposed)* **Opaque server-side sessions**, not JWTs: one `auth_session` row per signed-in device; a short-lived access token (15 min) and a rotating refresh token (14-day idle, 90-day absolute) | Immediate revocation, device list, no signing-key management, no new JWT dependency. Every request does one indexed lookup, which SQLite handles easily |
| 4 | Tokens are 256-bit random values (`secrets.token_urlsafe(32)`) with a type prefix (`blat_` access, `blrt_` refresh); only their **SHA-256** is stored | High-entropy tokens need no slow hash; a database leak does not reveal usable tokens; prefixes stop access/refresh confusion and help secret scanning |
| 5 | Browser: tokens only in `HttpOnly; SameSite=Strict` cookies (`Secure` in production); access cookie `Path=/api`, refresh cookie `Path=/api/v1/auth`. Nothing sensitive in `localStorage`. Native mobile: the same endpoints return tokens in the body and accept `Authorization: Bearer` | One session model for both clients |
| 6 | **CSRF:** every unsafe `/api` request (POST/PUT/PATCH/DELETE), including login and register, must carry `X-BeanLog-CSRF: 1`; a `Sec-Fetch-Site: cross-site` request is refused. Bearer-authenticated requests are exempt from the header (no ambient credential) | A custom header cannot be sent cross-origin without a CORS preflight, and BeanLog has no CORS; `SameSite=Strict` is a second layer; this also blocks login CSRF |
| 7 | Passwords: **Argon2id** via `argon2-cffi` (owner-authorised dependency), OWASP profile m = 19 MiB, t = 2, p = 1 (fits the 256 MiB container); rehash on login when parameters change | Maintained, memory-hard, OWASP first choice |
| 8 | *(Proposed)* Login throttling **persisted** in `auth_throttle` (per normalised account and per client address, fixed 15-minute windows) | Survives restarts; no Redis |
| 9 | Registration **closed** by default; `BEANLOG_REGISTRATION=invite` enables single-use, expiring invite codes created by the operator CLI (stored hashed). No public sign-up | Closed private alpha |
| 10 | Existing single-user data: the migration puts it in one **unclaimed legacy workspace** (no member, so unreachable). Only the operator CLI `claim-legacy` attaches it to a new account, on the host, with a password typed interactively. No default account, no hardcoded password, never assigned to a registrant | Deterministic, explicit owner claim |
| 11 | *(Proposed)* **Public identifiers:** `public_id` UUIDv7 (text, 36 chars) on the 14 sync-relevant entities; **globally unique**, immutable, never an authorisation token. Integer ids stay the primary keys and existing routes keep using them. In 7A the ids are stored, indexed and protected but **not yet returned by the product API**; they are exposed together with the mobile sync contract (7B+), when blind-cupping masking of sample coffee ids is designed with them | No renumbering, no broken links; UUIDv7 is index-friendly in PostgreSQL |
| 12 | Enforcement is layered (§4). The database rejects cross-workspace references with triggers; the ORM binds every request session to one workspace and fails closed; an engine-level SQL guard refuses any statement on an owned table that lacks a `<table>.workspace_id = ?` predicate carrying the bound id; routes obtain that session only from verified identity | No single forgotten filter can leak data |
| 13 | *(Proposed)* Identity lookups run in their own short database session, closed before the route runs; the route gets a second session bound to the principal's workspace | Auth tables are never queried through a workspace-bound session, and the bound session never sees auth rows |

## 2. Model

```
user_account 1──n workspace_membership n──1 workspace          (role owner; 1 owner/user, 1 owner/workspace)
user_account 1──n auth_session 1──n auth_refresh_token          (device sessions; hashed tokens)
auth_throttle (scope, key_hash)    registration_invite (code_hash)    auth_event (audit)
workspace 1──n every owned table (workspace_id)
```

| Table | Key columns |
|---|---|
| `user_account` | `public_id`, `email` (as entered), `email_normalized` UNIQUE, `display_name`, `password_hash` (`$argon2id$…` CHECK), `password_changed_at`, `disabled_at` |
| `workspace` | `public_id`, `name`, `legacy_unclaimed` (at most one, partial UNIQUE), never deleted (trigger) |
| `workspace_membership` | `workspace_id`, `user_id`, `role` (`owner`); UNIQUE(workspace, user) |
| `auth_session` | `public_id`, `user_id`, `workspace_id`, `client` (`web`/`mobile`), `device_label`, `access_token_hash` UNIQUE, `previous_access_token_hash`, `access_expires_at`, `expires_at` (absolute), `last_seen_at`, `revoked_at`, `revoke_reason` |
| `auth_refresh_token` | `session_id`, `token_hash` UNIQUE, `expires_at`, `used_at`, `parent_id` (the token it was rotated from; the chain is a tree because of the grace re-issue) |

Owned tables (21): `roaster`, `coffee`, `coffee_tasting_note`, `coffee_bag`,
`inventory_event`, `idempotency_key`, `coffee_photo`, `equipment`, `recipe`,
`recipe_version`, `recipe_step`, `coffee_preferred_recipe`, `brew_experiment`,
`experiment_variant`, `brew_session`, `brew_review`, `brew_correction_grant`, `tasting`,
`cupping_session`, `visit`, `visit_photo`. Intelligence, search, journal and
recommendations persist nothing; they read owned tables only.

## 3. Sessions

- **Login** (`POST /api/v1/auth/login`): throttle check → Argon2id verify (a dummy verify
  runs for unknown accounts so timing does not reveal existence) → new `auth_session` with
  access + refresh token. Any failure is `401 invalid_credentials` (unknown account, wrong
  password and disabled account are indistinguishable); throttled → `429
  too_many_attempts` with `Retry-After`.
- **Access token** lives 15 min. Expired or just-rotated tokens answer `401
  access_expired` (client refreshes); unknown or revoked ones `401 session_invalid`.
- **Refresh** (`POST /api/v1/auth/refresh`, token from the body for mobile or the
  cookie for web) runs under `BEGIN IMMEDIATE`, so concurrent refreshes serialise. The
  presented token is marked used and a child issued with a new access token; the previous
  access token then answers `access_expired`. **Grace:** presenting an already-used token
  within 30 seconds of its use issues another *sibling* (a lost response, or two tabs
  refreshing at once); the first child to be used retires its unused siblings (a
  retired token is marked used *and* expired, so it can never take the grace path).
  **Reuse:** a used token presented after the grace period, or a retired sibling, revokes
  the whole session (`reuse_detected`).
- The browser client serialises refreshes across tabs with the Web Locks API and skips a
  refresh another tab completed in the last 5 seconds; visible tabs refresh proactively
  every 12 minutes so `<img>` photo loads (which cannot retry) keep working.
- **Expiry:** refresh tokens expire after 14 idle days; a session ends after 90 days
  regardless. Expired sessions answer `session_invalid`.
- **Logout** revokes the current session and clears cookies; **logout everywhere**
  and **password change** revoke all of the user's sessions (password change keeps the
  current one). `GET/DELETE /api/v1/auth/sessions` list and revoke devices.
- No passwords, tokens, token hashes or email addresses are logged; `auth_event`
  records event types with ids only (tested with log capture).
- Cookies: `beanlog_at` (`Path=/api`) and `beanlog_rt` (`Path=/api/v1/auth`), both
  `HttpOnly; SameSite=Strict`, `Secure` when `BEANLOG_ENV=production` unless
  `BEANLOG_COOKIE_SECURE=false` (loopback HTTP alpha). Max-Age is the refresh lifetime;
  the server, not the cookie, decides validity.
- Argon2 verification runs outside the database write lock and at most two at a time
  (a semaphore), so a burst of logins cannot exhaust the 256 MiB container.
- **Recovery (Phase 8A):** there is no e-mail delivery. The operator verifies the person out
  of band and runs `issue-recovery --email E` (host access): a `blrc_` token, 1 hour by default
  (4 hours at most), single use, stored as a digest, older unused tokens of the account are
  superseded. The person redeems it at `POST /api/v1/auth/recovery/redeem` (contract in
  `docs/contracts/beta-account-api.md`): new password, every session ended, lockout cleared,
  generic `403 recovery_invalid` for any unusable token, 10 failures per client address per
  15 minutes. `reset-password` stays as the operator-only path. Invites can be bound to an e-mail
  (`create-invite --email`); a mismatch is the same generic `invite_invalid`.

- **Self-service account (Phase 8A):** `DELETE /api/v1/account {password}` re-authenticates (shares the
  sign-in budget) and purges the account, its workspace rows, photo files, sessions and sync state;
  `GET /api/v1/account/export[?format=zip]` returns the caller's own data (3 per 15 minutes). Contract:
  `docs/contracts/beta-account-api.md`. SQLite: one transaction that drops and restores the delete
  triggers. PostgreSQL: the reviewed `SECURITY DEFINER` function `beanlog_purge_account` (migration
  `b3e8a5c1d7f9`); the delete-guard triggers stay on and recognise only that function (owner role
  plus a transaction-local flag). The operator CLI `delete-account` uses the same code on both engines.

### Mobile contract (defined, not used yet)
`POST /auth/login {email, password, client:"mobile", device_label}` → `{account,
workspace, session, access_token, refresh_token, token_type:"Bearer", access_expires_at,
refresh_expires_at}`. Requests send `Authorization: Bearer blat_…` (cookies ignored).
`POST /auth/refresh {refresh_token}` rotates. `POST /auth/logout` with the bearer token
ends the device session. Tokens belong in the Keychain
(`kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`). Brew Bench is not modified in 7A.

## 4. Where each property is enforced

| Property | Database | Application |
|---|---|---|
| Unique account identifier | UNIQUE `email_normalized`, lowercase CHECK | NFKC + trim + lowercase normalisation, format/length validation |
| Password storage | CHECK hash starts `$argon2id$` | Argon2id hashing, policy, rehash |
| One private workspace per account | partial UNIQUE indexes on owner memberships | registration/claim create exactly one |
| Every owned row has a workspace | trigger `trg_<t>_workspace_insert` (NOT NULL + workspace exists) | `before_flush` stamps the bound workspace and refuses any other |
| Workspace never changes | trigger `trg_<t>_workspace_update` | `before_flush` refuses a changed `workspace_id` |
| No cross-workspace references (incl. children) | the same triggers compare the referenced parent's `workspace_id` for every foreign key | lookups are workspace-filtered, so a foreign id is "not found" |
| Reads see one workspace | — | request sessions are bound to the verified workspace; every ORM SELECT/UPDATE/DELETE gets `workspace_id = :bound` criteria (`with_loader_criteria`, aliases and relationship loads included); an unbound session touching owned tables raises (fail closed); `before_cursor_execute` refuses SQL from `Session.execute` that names an owned table (FROM, comma lists, JOIN, UPDATE, INSERT) without a `<alias>.workspace_id = ?` predicate and the bound id among its parameters (catches Core `exists()`/`count()` shapes the criteria cannot reach). Not covered: raw `connection().execute`/`exec_driver_sql` (a test keeps product code off that path) and ORM flushes/attribute refreshes of rows already loaded through filtered queries (checked by `before_flush` and the triggers) |
| No `INSERT OR REPLACE` across workspaces | trigger `trg_<t>_no_replace` (existing guards on `coffee_bag`, `inventory_event`) | ORM never emits REPLACE |
| Required triggers present | — | the production preflight refuses to start when any required ledger, lifecycle or isolation trigger or index is missing (`app/ops/schema.py`) |
| Workspace comes from identity | — | routes take `WorkspaceDB` (from the verified session's membership); no request field names a workspace |
| Idempotency isolation | PRIMARY KEY (`workspace_id`, `key`) | lookups inside the bound session |
| Public id unique/immutable | UNIQUE index + insert/update triggers | generated server-side (UUIDv7) |
| Exactly-once brew consumption, ledger rules | unchanged triggers and UNIQUE link | unchanged services |
| Blind cupping masking | — | unchanged serializer/SQL masking, now also per workspace |
| Photo authorisation | file row is workspace-filtered | file served only after the row is found; `Cache-Control: private, no-cache` + ETag so a browser cache never serves another session's image without revalidating |
| No caching of API data | — | `Cache-Control: no-store` and `nosniff` on every `/api` response |
| Host header | — | optional `BEANLOG_ALLOWED_HOSTS` (421 for any other host on `/api`) |
| Sessions after a restore | — | `app.ops.restore` revokes every session in the restored database (a backup would otherwise resurrect revoked or rotated tokens) |

## 5. Threat model

| Threat | Mitigation | Residual |
|---|---|---|
| Cross-workspace object reference / IDOR (guessing integer ids or UUIDs) | Bound-session criteria make foreign rows invisible → `404 not_found`, identical to a missing id; triggers reject foreign parents on writes; UUIDs never authorise | Integer ids are sequential across all workspaces, so a user can infer approximate total record volume from their own new ids (not content) |
| Cross-workspace parent–child linking (e.g. brew on another user's bag, photo on another user's coffee) | Service lookup 404 first; DB trigger aborts `workspace_isolation_violation` (logged, 500) as backstop | — |
| Session theft | HttpOnly cookies (no JS access), Strict SameSite, Secure in production, 15-min access tokens, rotating refresh with reuse detection, device revoke, logout everywhere | A thief with a live refresh cookie can act until reuse is detected or the owner revokes; HTTP (non-TLS) deployments expose cookies on the network — only loopback is supported |
| Credential stuffing / brute force | Argon2id, persisted throttles (5 attempts per account / 30 per client address per 15 min, counted *before* the verify so parallel bursts cannot exceed them; successes are refunded), generic errors, dummy hash for unknown accounts; the password-change check shares the account budget | **Lockout DoS:** anyone who can reach the login form and knows the owner's email can keep that account locked by failing 5 times per 15 min; behind the Atlas proxy every client shares one address, so the per-client limit is effectively global. Acceptable for a loopback/tailnet alpha; revisit before any wider exposure. No CAPTCHA |
| Account enumeration | Same 401 for unknown/wrong/disabled; registration requires an invite and answers `invite_invalid` before checking the email; duplicate email → `409 account_unavailable` only after a valid invite, and counts against the client's registration budget (10 per 15 min) | An invite holder can test up to 10 emails per 15 minutes |
| CSRF / login CSRF | Required custom header, `Sec-Fetch-Site` check, Strict cookies, no CORS | — |
| Malicious input | Existing validation unchanged; auth inputs length-bounded; passwords never echoed or logged | — |
| Unauthorised photo access | Row lookup in the bound workspace before any file I/O; storage keys random; private/no-cache + ETag | Files on disk are not encrypted |
| Cross-account analytics, search, recommendations | All read the bound session; tests compare results with and without a second workspace's data | — |
| Cache leakage (browser, shared caches, SPA state) | `no-store` on API JSON; private photo caching with revalidation; the SPA clears its query cache on sign-in, sign-out and account change and broadcasts sign-out to other tabs | Already-rendered pages in another tab stay visible until that tab receives the broadcast (immediate in supported browsers) |
| Blind-cupping identity leakage | Existing masking, unchanged; public ids are not returned by the API at all in 7A; the isolation suite checks that another account sees neither the session nor its samples | Blind mode remains a personal aid, not a secure protocol, inside a workspace |
| Token/secret disclosure in logs or Git | Tokens hashed at rest, never logged; no secrets in config files; invite codes shown once | Operator terminal history if passwords are passed on the command line (CLI prompts instead) |
| Operator tools (backup, photo maintenance, migrations, CLI) | Run on the host with database-file access; they act across all workspaces by design and mark their sessions as system sessions explicitly | Not an API surface |
| Legacy claim window | `claim-legacy` is the only way to reach migrated data; it needs host access | Until the owner runs it, the legacy data is unreachable through the API (by design, not a defect) |

## 6. Existing-data migration (revision `9b2f6d1c7e45`)

Additive only. `ALTER TABLE … ADD COLUMN` (no table rebuilds) for `workspace_id` and
`public_id`; `idempotency_key` (no triggers, no inbound foreign keys) is rebuilt by
create-copy-drop-rename to change its primary key. Backfilling existing rows would trip
the existing immutability and lifecycle triggers, so the migration snapshots the exact
SQL of every trigger on the affected tables, drops them, backfills, recreates them
verbatim and asserts that `sqlite_master` matches the snapshot. `PRAGMA
foreign_key_check` and `integrity_check` must pass at the end. The whole upgrade runs in
**one transaction** (SQLite transactional DDL, enabled for migrations only via
`create_db_engine(transactional_ddl=True)`): a failure at any point leaves the Phase 6
database byte-for-byte usable, triggers included (tested by injecting a failure mid-backfill).
A workspace row is created only if the database already holds data. `recursive_triggers`
stays OFF (SQLite default), which the backfill relies on. Downgrade drops the new
triggers, indexes, columns and identity tables (accounts and sessions are lost; owned
data stays). It **refuses** when records belong to more than one workspace (the
single-user schema would merge private archives) or two workspaces used the same
idempotency key.

## 7. Operator runbook (identity)

All commands run on the host, in `backend/`, with `BEANLOG_DATA_DIR` /
`BEANLOG_DATABASE_URL` pointing at the target database (inside the container:
`docker exec -it <container> python -m app.identity.admin …`). Passwords are prompted
twice without echo, or read from standard input with `--password-stdin`; never pass them
as arguments.

| Task | Command |
|---|---|
| Inspect | `python -m app.identity.admin status` |
| Take ownership of migrated single-user data (once) | `python -m app.identity.admin claim-legacy --email you@example.com` |
| Add an account (empty workspace) | `python -m app.identity.admin create-account --email … ` |
| Allow one person to self-register | set `BEANLOG_REGISTRATION=invite`, then `create-invite --email friend@example.com --days 7` (`--any-email` for an unbound invite); the code is printed once |
| Recovery after identity check | `issue-recovery --email … [--minutes 60]`; hand the token over, it works once |
| Forgotten password | `reset-password --email …` (ends all of that account's sessions) |
| Block an account (keeps its data) | `disable-account --email …` |
| Suspected token theft / after restoring by hand | `revoke-all-sessions` |

Upgrade order for an existing deployment (not done in 7A): back up → deploy the image with
`BEANLOG_MIGRATE=1` → `claim-legacy` → sign in. Until `claim-legacy` runs, the API shows
an empty archive to any account and the legacy data is untouched.

## 8. PostgreSQL

### Identity security

PostgreSQL uses the function boundary in [PostgreSQL §3](postgresql.md#3-roles-and-row-level-security).
The runtime retrieves only the public Argon2id salt and parameters. Python
derives a candidate under the same memory semaphore as SQLite and does dummy
work for an unknown account. The login function compares the candidate to the
current verifier under lock, checks account status and membership, and creates
a session for that owner. The candidate is password-equivalent. Never log it.
The supported BeanLog format is Argon2id v19 with a 16-byte salt and a 32-byte
output. Recheck the derivation limits before changing password parameters.

The database hashes token inputs, checks expiry on its own clock and serializes
rotation on the session row. Reuse outside grace commits a revocation before
the API returns 401. Session listing and device revocation derive the caller
from a live token. Password changes require both that token and the current
password candidate. Recovery and registration lock the exact token or invite,
recheck validity before spending it and update the account atomically.
Operator actions, including issuing recovery codes and invites, use maintenance
credentials. SQLite continues to use its original ORM path.

Each product transaction binds the principal again. A workspace ID or a
previous transaction's settings cannot authorize reads or writes. An invalidated
binding raises a session error. The runtime purge derives both IDs from the
verified session. Operator deletion requires the maintenance login. Login and
password verification share a database-enforced account budget. See the
[PostgreSQL security notes](postgresql.md#account-purge) for the limits of
database authorization and the separate HTTP password check.
