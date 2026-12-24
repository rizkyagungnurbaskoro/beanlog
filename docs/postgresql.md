# PostgreSQL (Phase 7B)

BeanLog runs on **SQLite or PostgreSQL**. Both are first-class: the full test suite runs
on each, and the same API, invariants and isolation guarantees hold. The backend is
chosen only by the URL scheme of `BEANLOG_DATABASE_URL`. There is **no fallback**: a
PostgreSQL URL that cannot be reached fails startup, and the app never silently uses
SQLite. Decision record: ADR-11 in `docs/architecture.md`. Background and the original
plan: `docs/postgresql-readiness.md`.

## 1. Versions and driver

| Item | Value |
|---|---|
| Minimum PostgreSQL | **15**. Needs core `gen_random_uuid()` (13+), identity columns and FORCE RLS; 15 is the oldest major tested and still supported upstream |
| Tested | 18.7 (primary): full suite, browser acceptance, image start, backup round trip. 15.20 (minimum): full suite. 19.0: full suite as an optional compatibility check, not a release gate |
| Driver | psycopg 3.3.9 + psycopg-binary 3.3.9 (LGPL-3.0, `docs/third-party/psycopg.md`) |
| SQLAlchemy dialect | `postgresql+psycopg://` (the only accepted PostgreSQL scheme) |
| Database encoding | UTF8, `LC_COLLATE 'C'`, `LC_CTYPE 'C.UTF-8'`. The baseline migration refuses a database whose `lower()` does not fold non-ASCII letters |

## 2. Configuration

| Variable | Role | Notes |
|---|---|---|
| `BEANLOG_DATABASE_URL` | runtime (`beanlog_app`) | `postgresql+psycopg://beanlog_app@host:5432/beanlog?sslmode=verify-full` |
| `BEANLOG_DATABASE_PASSWORD_FILE` | | password read from a file (secret mount); never put it in the URL in production |
| `BEANLOG_MIGRATION_DATABASE_URL` (+ `_PASSWORD_FILE`) | owner (`beanlog_owner`) | only for `BEANLOG_MIGRATE=1`, Alembic and the SQLite import |
| `BEANLOG_ADMIN_DATABASE_URL` (+ `_PASSWORD_FILE`) | maintenance (`beanlog_maint`) | operator CLI (`app.identity.admin`), photo maintenance, post-restore, `pg_dump` |
| `BEANLOG_DB_POOL_SIZE` / `_MAX_OVERFLOW` | | 5 / 5 by default (1–50, 0–50) |
| `BEANLOG_DB_POOL_TIMEOUT_S` | | 10 s |
| `BEANLOG_DB_STATEMENT_TIMEOUT_MS` | | 30 000 |
| `BEANLOG_DB_LOCK_TIMEOUT_MS` | | 5 000; a request that waits longer gets **503 `database_busy`** with `Retry-After` |

Validation (`app/core/config.py`): only the `postgresql+psycopg` scheme; only
`sslmode`, `sslrootcert` and `target_session_attrs` query parameters; production must
state `sslmode` explicitly, and over any network (anything but a loopback host,
including a container network) it must be `require`, `verify-ca` or `verify-full`; a URL with a password and a password file at once is
refused. Settings `repr()` never shows URLs, and configuration and connection errors
never echo credentials (tested in `tests/test_pg_config.py` and `test_pg_migrations.py`).

Every connection: `client_encoding=UTF8`, `TimeZone=UTC`, READ COMMITTED, the lock
and statement timeouts above, `application_name`, `pool_pre_ping`, `pool_recycle`.

## 3. Roles and row-level security

Created once by a database administrator with `python -m app.ops.pg_roles --database
beanlog` (prints SQL; passwords are psql variables). BeanLog never creates roles or
databases itself.

| Role | Attributes | Privileges |
|---|---|---|
| `beanlog_owner` | LOGIN, NOSUPERUSER, NOBYPASSRLS, NOINHERIT | owns the tables, runs migrations and the import. Can SET ROLE to beanlog_identity. FORCE RLS applies to it too |
| `beanlog_app` | LOGIN, NOSUPERUSER, NOBYPASSRLS, NOINHERIT, owns nothing | Product DML and identity function execution. The inventory ledger is INSERT/SELECT only; no DDL, no TRUNCATE, no sequence `setval` |
| `beanlog_maint` | LOGIN, NOSUPERUSER, **BYPASSRLS**, NOINHERIT | SELECT everywhere, DML only on identity tables. Never used by the web app |
| `beanlog_identity` | NOLOGIN, NOSUPERUSER, NOBYPASSRLS, NOINHERIT | owns the identity functions, has only identity table and sequence grants, no schema CREATE after migration |

### Upgrade and ownership

On an existing cluster the administrator runs the following **once before** migrating
from `c9f4a7d2e6b1`. The fresh role bootstrap includes the same statements.

```sql
CREATE ROLE beanlog_identity NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS NOINHERIT;
GRANT beanlog_identity TO beanlog_owner;
```

Only the migration role can assume the new role. It temporarily grants CREATE on
`public`, creates the functions under SET ROLE and removes CREATE in the same
transaction. Keep the runtime and maintenance logins out of both owner roles.
Revision `c48ba6e2d709` keeps existing password and token formats and pairs with
unchanged SQLite head `e7b2c9d4a186`. Like earlier PostgreSQL revisions, downgrade
raises an error. Restore a pre-upgrade backup to a fresh database for rollback.

PostgreSQL-only revision `d54ac7812e30` adds the `assistant_explain` scope to the
database budget function. It applies the configured per-account limit (bounded to
1–1000) and refuses the first use after that allowance in the same call. This
function-only revision does not change the SQLite/PostgreSQL schema pair.

### Runtime access

All ten identity tables have ENABLE and FORCE RLS. The internal policy admits
the table and function owners. Maintenance retains BYPASSRLS for the CLI and
backup. The runtime can read the current workspace's metadata for export
with verified session proof. It cannot delete throttle charges, even for
that session. A user-account deletion trigger clears that account's attempts
and throttle inside the purge transaction. The runtime has no identity
sequence usage, session inserts, or access to stored verifiers.
The `public.bl_*` functions pin `search_path` to `pg_catalog, pg_temp`. PUBLIC
has no EXECUTE, only runtime entry points have an explicit application grant.
Internal operations such as issuing tokens or resetting a password are private.

The workspace policies retain both USING and WITH CHECK against
`beanlog_current_workspace()`. For each request transaction SQLAlchemy calls
`public.bl_bind` with the access token as a bound parameter. The function checks
the active session, access and absolute expiry, account status and current owner
membership. It sets local workspace and session IDs and a SHA-256 proof over
the transaction ID, both row IDs and the private access digest. Only the proof
and IDs are in settings. `bl_bound` rechecks the proof and live session.
Changing an ID, copying settings to another transaction, or rotating or revoking
the token invalidates the binding. A malformed setting can raise a cast error.
The first write also locks the workspace FOR SHARE and rechecks after waiting.

Revision `f3c821a70d46` evaluates the binding once per policy clause using
an uncorrelated subquery. An established binding that no longer verifies
raises `PBL01` (HTTP 401 `session_invalid`) so an in-flight request cannot
mistake a rotated token for an empty workspace. An unbound read stays empty.
Direct entity inserts use an AFTER STATEMENT transition table to reserve
a range of revisions under the workspace counter lock. Each inserted row
advances the counter once. Child changes still bump the parent individually.
All changes roll back with the transaction.

### Committed password attempts (PostgreSQL only)

Before `a91d7e4b82c6`, a runtime caller could undo a charge with ROLLBACK.
Even one autocommit statement could reveal the comparison result through
an error while aborting its own charge. The HTTP handler committing failed
logins did not protect against this database caller.

1. `bl_challenge` returns only the Argon2id v19 parameters and salt. The
   app derives a candidate and calls `bl_login_attempt(email_key, digest)`
   with the normalized email and the lowercase hex SHA-256 of that candidate.
   Login, reauthentication and password change share one account budget of
   five guesses per 15 minutes. The function charges it under a row lock
   and stores the hashed account key, digest, transaction ID and a 60-second
   expiry in `auth_login_attempt`. The app commits before verification.
2. `bl_login` or `bl_password` atomically deletes one matching unexpired row
   from a different transaction before comparing the candidate. A missing
   reservation returns the same empty result for any candidate. The fifth
   reservation remains usable while a sixth is refused. A successful login
   or password change clears the account budget. Successful reauthentication
   alone refunds one charge. Password change verifies and replaces in one call.

Rolling back the first step leaves nothing to verify. A row from the current
transaction cannot qualify, even in the same SQL statement. Rolling back the
second step restores only the same account and guess until expiry. It cannot
authorize a different guess. Each new guess costs a committed charge. A
committed verification consumes the row, including on a mismatch.

The charge transaction also writes `login_attempt_reserved` to `auth_event`.
It records the user ID when the email matches an account and `NULL` otherwise;
it never records the email, candidate or digest. A refused reservation writes
no event. Because this event commits with the charge, rolling back a later
verification cannot erase evidence that a guess was charged (R1, fixed in
`c48ba6e2d709`).

A correct digest is a hash of the verifier. The runtime cannot read or write
the table directly. Each reservation call removes up to 64 expired rows.
Expired rows cannot authorize a comparison. The encrypted backup excludes
only `auth_login_attempt` table data (`--exclude-table-data=public.auth_login_attempt`);
its snapshot metadata records zero rows to match the archive. The schema, owner,
FORCE RLS and grants remain available on restore, but the restored table
contains no reservations (R3, fixed here). Restore verification continues to
check the schema and ownership, and post-restore cleanup deletes any attempts
and reports `attempts_deleted`. The SQLite API keeps its existing in-process verification and throttling.
It has no database reservation protocol. Only failed HTTP logins charge the
per-client budget because the API knows the request source. A verifier rehash
writes an audit event. The database caps exports at three per 15 minutes.

Production preflight requires both `log_parameter_max_length` and
`log_parameter_max_length_on_error` to be zero on the runtime connection.
Keep parameter logging disabled on clients and proxies too. Use TLS and
keep operator and migration credentials separate from the web process.
R2 remains an accepted closed-beta residual: a caller can exhaust another
account's five-guess budget for 15 minutes. Operators can clear it with
`deploy/beta/ops.sh unlock EMAIL`; the runtime cannot erase its own charges.
An abandoned reservation or a crash between phases leaves a charge by design.
Public salt parameters can reveal whether an email is registered. H1-R is
closed by the independent review in `BL-T1R2-review.md`; see also the current
status in `docs/beta-readiness.md`.

### Account purge

Revision `e5a91c7d4b02` drops the two-argument purge. Only the runtime
role receives EXECUTE on `public.beanlog_purge_account()`. It takes the
workspace from `public.bl_bound()` and the user from that verified session.
Only the maintenance role receives EXECUTE on the separate
`public.beanlog_operator_purge(bigint,bigint)`. Both run as `beanlog_owner`
so the existing delete guards can identify them. PUBLIC has no EXECUTE.
Their search path is `pg_catalog, public, pg_temp` because existing triggers
call helpers in the locked public schema. Both use qualified tables and
the same fixed child-first deletion order.

The migration grants the owner EXECUTE on `bl_bound()`. The workspace helper
accepts plain context only for owner operations with an original owner or
maintenance login. Runtime calls through owner functions still require proof.
Preflight allows the runtime to execute only reviewed identity signatures
and the zero-argument purge among all non-system security definers. It checks
every owner and schema, including overloads.

The purge checks proof before locking, takes the workspace advisory and row
locks, locks the owner membership, account and session, and checks proof again
before any deletion. This rejects a session revoked, rotated or expired while
waiting. Invalid targets and missing proof return the same database error
(`P0002`). The [account API](contracts/beta-account-api.md) also requires
the current password and returns `401 session_invalid` if the verified
session disappears during deletion.

**Accepted residual risk.** SQL running inside a verified transaction can
purge that session's own account directly. The runtime never executes SQL
provided by users. Password confirmation is enforced by HTTP. Verification
commits separately so a failed attempt is charged even if deletion never
starts. A transaction-local reauthentication flag would expire at that boundary.

The operator CLI checks `--confirm-email` and connects directly as
`beanlog_maint`. Only that original database login (`session_user`) can
purge without a user session. The locked owner membership must still match.
Database changes commit together. Cleanup of photo and feedback files runs
after commit. Earlier backups retain deleted data until their normal rotation.

## 4. Schema parity

PostgreSQL has its own Alembic tree, `backend/alembic_postgresql/`
(`alembic -n postgresql upgrade head`), with one baseline revision `7b1e0c4a9d20` that
is equivalent to SQLite head `9b2f6d1c7e45`. A new SQLite revision needs a matching
PostgreSQL revision: `tests/test_migration_pairing.py` (offline, part of the default
SQLite suite) pins the head pair and the importer's expected source head, and
`tests/test_pg_migrations.py` compares the two schemas. Grants are pinned table by
table in `tests/test_pg_security.py`, so a new table needs deliberate grants (there are
no default privileges). The PostgreSQL-only `auth_login_attempt` table starts
empty on SQLite import and has no SQLite counterpart.

| Invariant | SQLite | PostgreSQL |
|---|---|---|
| Same-workspace references | 59 isolation/REPLACE triggers | composite foreign keys `(workspace_id, x_id) → parent(workspace_id, id)` |
| Tenant isolation backstop | (application only) | RLS, FORCE, both clauses (against query-building mistakes; §3) |
| Ledger append-only, lifecycle, recipe immutability, brew consumption | `RAISE(ABORT, token)` triggers | PL/pgSQL triggers raising SQLSTATE **23B01** with the same token as the message; mapped to the same API errors |
| Public ids | `String(36)` UUIDv7 | native `uuid`, immutable (trigger), unique index |
| Quantities, money | integer mg / minor units | `integer`; `price_minor` is `bigint` |
| Ids never reused | `sqlite_autoincrement` | `bigint` identity columns (sequences never reuse) |
| Timestamps | naive UTC text | `timestamptz` |
| Case-insensitive search | ASCII-only `lower()` | Unicode `lower()` (`C.UTF-8` ctype) — PostgreSQL is stricter: "ÉTHIOPIE" finds "éthiopie" |

The structural test compares a freshly migrated SQLite and PostgreSQL schema table by
table: columns, nullability, check constraints (except storage-class checks that the
column types enforce), unique constraints, indexes and foreign keys.
`tests/test_pg_parity.py` drives every one of the 60 required triggers into its
refusal path and asserts the token and SQLSTATE.

## 5. Transactions and locking

SQLite's `BEGIN IMMEDIATE` becomes, on PostgreSQL:

- `write_transaction` takes a transaction-scoped **advisory lock** per workspace
  (`pg_advisory_xact_lock(0x42EA0001, workspace_id)`) for ledger, brewing,
  idempotent and lifecycle writes. Different workspaces never wait for each other.
- Identity writes that happen before a workspace is known (sign-in throttle, session
  issue, refresh) take one **global** identity advisory lock (`0x42EA0002`). This
  serialises authentication writes across all users — acceptable for a personal
  service, a known scaling limit.
- Row locks and constraints do the rest: the brew consumption's UNIQUE link remains the
  final exactly-once guarantee; library edits take no workspace lock.
- Isolation level stays READ COMMITTED; the advisory lock makes read-check-write
  sequences atomic per workspace, so no SERIALIZABLE retry loop is needed.
- Errors: `lock_timeout` (55P03) → **503 `database_busy`** + `Retry-After`; connection
  loss → 503 `database_unavailable`; deadlock (40P01), serialisation failure (40001),
  statement timeout (57014, logged as an error because it signals a slow query, not
  contention) and pool exhaustion (`BEANLOG_DB_POOL_TIMEOUT_S`) → 503 as well. The app
  never retries blindly: clients retry with the **same Idempotency-Key**, which replays
  the original result.

`tests/test_pg_concurrency.py` (16 tests) runs real overlapping transactions with
bounded gates: two brews racing for the last grams, duplicate completion, correction vs
void in both orders, rollback after partial failure, identical/different/distinct
idempotency keys, purchase retries, workspaces not blocking each other, lock timeout →
503 and recovery, two tenants in parallel, the login throttle exactly at its limit,
concurrent refresh within the grace window, and every write endpoint under a held lock.
Each asserts the final rows and ledger totals.

## 6. Running locally (disposable cluster)

```bash
scripts/pg-dev.sh up 18                         # Colima atlas-test VM only; loopback tunnel
cd backend && eval "$(../scripts/pg-dev.sh env 18)"
BEANLOG_TEST_DATABASE=postgresql .venv/bin/python -m pytest   # full suite on PostgreSQL
# isolated PostgreSQL-backed preview (own data dir, own ports, own build dir):
BEANLOG_PREVIEW_DATABASE=postgresql BEANLOG_PREVIEW_DIR=/abs/new-dir \
  BEANLOG_PREVIEW_API_PORT=8071 BEANLOG_PREVIEW_WEB_PORT=5271 scripts/preview.sh start
scripts/pg-dev.sh down 18                       # removes the container and its tmpfs data
```

Tests create one database per test process (`beanlog_t_<pid>…`) from a migrated
template and drop it afterwards; databases of dead processes are reaped. In PostgreSQL
mode a guard refuses any SQLite file the tests might create by accident. Tests that
exercise SQLite-only mechanics are marked `sqlite_only` **with a reason**, and each has a
PostgreSQL counterpart named in the reason.

## 7. Deploying (container)

The image contains both Alembic trees and the driver. Preflight
(`python -m app.ops.preflight`, run by the entrypoint) on PostgreSQL:

1. checks the photo volume (still `/data`, photos stay on the filesystem);
2. with `BEANLOG_MIGRATE=1`, connects as the **owner** and upgrades an empty database;
   an existing older schema needs `BEANLOG_MIGRATE_BACKUP=confirmed` (take a
   `pg_dump` first); an unknown revision is refused; downgrades are never run;
3. connects as the **runtime role** and refuses to start unless the schema is at head,
   every required trigger, policy and index exists, and the role is not privileged.

The normal run passes only `BEANLOG_DATABASE_URL` (runtime role); the owner credentials
are needed only for the migrating deploy. Verified: the built image migrated a fresh
database with `BEANLOG_MIGRATE=1` and then started with the runtime role alone
(`/health/ready` → `{"status":"ok","database":"ok"}`).

## 8. Backup and restore

```bash
# backup (maintenance role, BYPASSRLS, so every workspace is included)
pg_dump -Fc --no-owner -d "$MAINT_URL" -f beanlog-$(date +%F).dump
# plus the photo directory (<data dir>/photos), copied while the app is stopped

# restore into a NEW, empty database created as in §3 (never over the live one)
# Restore ownership as a trusted administrator with all four roles pre-created.
pg_restore --exit-on-error --single-transaction \
  -d "$RESTORE_ADMIN_URL_FOR_NEW_DB" beanlog-YYYY-MM-DD.dump
BEANLOG_ADMIN_DATABASE_URL=... python -m app.ops.pg_post_restore --check   # verify only
BEANLOG_ADMIN_DATABASE_URL=... python -m app.ops.pg_post_restore           # revoke sessions
```

Custom-format dumps retain owner metadata. Omit `--no-owner` at restore so the
identity functions keep their dedicated owner. Verify ownership before serving.

`pg_post_restore` verifies the revision, the required objects, that it runs as the
maintenance role, that `beanlog_app` cannot bypass or disable RLS (attributes,
memberships, ownership, collation), and that no bag's ledger is negative. Then it revokes
every session, deletes refresh tokens and pending login attempts, resets throttles and expires every unused invite
(a restored database must not honour old credentials, nor an invite consumed after the
backup was taken). It prints a JSON report.

`pg_dump`/`pg_restore` are not in the BeanLog image: use client tools whose major
version is at least the server's. Recovery point = the dump interval (there is no
WAL archiving or point-in-time recovery). Rehearse a restore into a scratch database
periodically; photos must be copied while the app is stopped to match the dump.

Round trip verified manually on PostgreSQL 18 with synthetic data (the automated tests
cover `pg_post_restore`; the dump/restore itself was run with the cluster's own client
tools, as the test host has none): 483 dump entries; data
identical table by table; an old session returned 401 after restore; one session
revoked, one refresh token deleted, one throttle reset; no runtime-role problems or
missing objects; sequences ahead of every id; an idempotent request replayed after
restore (200, `replayed=true`); a 100 000 000 000.00 price kept exactly.

## 9. SQLite → PostgreSQL transfer

`python -m app.ops.pg_import` copies a whole SQLite BeanLog database into an **empty,
migrated** PostgreSQL database in one transaction. Tested with synthetic data only
(`tests/test_pg_import.py`); no personal, preview or alpha database has been
transferred.

```bash
# 1. stop the app; back up the SQLite file and the photos directory
# 2. create the PostgreSQL database and roles (§3) and migrate it:
BEANLOG_MIGRATION_DATABASE_URL=... alembic -n postgresql upgrade head
# 3. dry run: every check, every conversion, every verification, then ROLLBACK
BEANLOG_MIGRATION_DATABASE_URL=... python -m app.ops.pg_import --source /path/beanlog.db \
  --photos-from /old/data/photos --photos-to /new/data/photos --manifest dry.json --dry-run
# 4. the real run (same command without --dry-run), keep the manifest
```

What it does and refuses:

- Source opened **read-only**; `quick_check`, `foreign_key_check` and the head revision
  must pass; the file's SHA-256 is compared before and after (unchanged).
- Target must be at the PostgreSQL head, owned by the connecting role (the owner), have
  every required object, and be **empty** (checked after taking ACCESS EXCLUSIVE locks).
  A non-empty, unmigrated, older or runtime-role target is refused.
- Inside the one transaction the importer takes ACCESS EXCLUSIVE locks, disables user
  triggers and turns FORCE RLS off (so it sees and writes every workspace); all of
  that is transactional and is undone by any failure. Triggers are re-enabled and FORCE
  restored before commit.
- Rows are loaded with COPY in foreign-key order, with type conversion per column.
  Sessions are imported **revoked**, refresh tokens and throttles are not copied, unused
  invites are expired: every user signs in again with their existing password.
- Identity sequences are advanced past every imported id.
- Verification inside the transaction: a SHA-256 of every table's canonical rows as
  sent and as read back, ledger sums per bag compared with the SQLite source, no live
  session, sequences. Any mismatch rolls back. The table digests prove the copy, not
  the conversion; conversion is covered by tests that read the imported data back
  through the API (`tests/test_pg_import.py`). Trigger invariants other than the
  ledger are not re-evaluated for imported rows (the source enforced them).
- Photos are copied into an empty directory under a `.beanlog-import-incomplete` marker
  and verified by checksum before commit; on failure the copies, partial files, key
  directories and the marker are removed, so the same command can simply be run again.
  If the COMMIT itself fails (outcome unknown), the copies and the marker are kept and
  the import says so: check the database before doing anything else. A leftover marker
  is refused on the next run.
- The manifest records the source checksum, row counts and table digests, ledger
  totals, photo count and checksums.

**Rollback:** nothing is ever written to the SQLite source. Before commit, any failure
rolls the whole transaction back. After commit, rollback is: stop the app, point
`BEANLOG_DATABASE_URL` back at the SQLite file and the old photos directory, run
`python -m app.identity.admin revoke-all-sessions` against the SQLite file (its sessions
were still live at cut-over), and drop the PostgreSQL database. Sessions created on PostgreSQL in the meantime are lost; data
written there must be re-entered or exported first.

## 10. Requirements for Atlas (not implemented; Atlas is unchanged)

To host BeanLog on PostgreSQL, Atlas (or the operator) must provide:

1. A PostgreSQL **15+** server on a **private network only** — never a published port
   or public address. TLS with `sslmode=verify-full` when it is not on the same host.
2. One database per BeanLog instance, UTF8 with `C` collation and `C.UTF-8` ctype, and the three roles
   from `app.ops.pg_roles`; passwords delivered as **secret files**
   (`*_PASSWORD_FILE`), not environment variables or labels.
3. Owner credentials only for the migrating deploy (`BEANLOG_MIGRATE=1`), and a
   pre-migration `pg_dump` (`BEANLOG_MIGRATE_BACKUP=confirmed`).
4. The `/data` volume, still needed for photographs.
5. Scheduled `pg_dump` with the maintenance role plus the photo volume, a restore
   procedure into a new database followed by `pg_post_restore`, and retention.
6. Connection budget: (pool size + overflow) × app processes, default 10 per process.
   **PgBouncer is not supported:** BeanLog sends its timeouts and time zone as startup
   `options`, which PgBouncer rejects or drops. Connect directly to PostgreSQL.
7. Health: `/health/ready` checks the database; preflight refuses unsafe states.
8. Operations: credential rotation (change a role's password, update the secret file,
   restart), PostgreSQL major upgrades (dump/restore or `pg_upgrade`, then preflight),
   restore drills, and monitoring of `database_busy` responses and statement timeouts.

## 11. Known limitations

- Ids are 64-bit on both backends (`IdInteger` binds as BIGINT on PostgreSQL; an id
  beyond 2^31 is simply "not found", tested). Ids are sequential across workspaces, so
  their size reveals overall record volume (as on SQLite).
- The global identity lock serialises sign-in, refresh and session writes across users.
- Lockout DoS: 5 failed sign-ins per 15 minutes lock an account for everyone; behind a
  shared proxy the per-client limit is effectively global. Not ready for public exposure.
- `beanlog.workspace_id` can be changed by any SQL running as the runtime role; RLS
  guards against query-building mistakes, not SQL injection (§3). The runtime role can
  read all identity rows, including password and token hashes.
- PgBouncer is not supported (§10).
- The default collation must be `C`; preflight refuses other collations.
- Library edits (coffees, roasters) take no workspace lock; concurrent edits are
  last-writer-wins, as on SQLite.
- PostgreSQL search folds Unicode case and SQLite does not; results can differ for
  non-ASCII text (PostgreSQL finds more).
- The importer copies a whole database; it does not merge into an existing one.
- No PostgreSQL in the deployed alpha; Atlas does not host PostgreSQL yet.
