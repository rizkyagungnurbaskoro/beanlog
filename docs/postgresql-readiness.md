# PostgreSQL readiness (Phase 7B plan)

Status: **Superseded by the implementation (Phase 7B, 2026-12-09).** The current
reference is `docs/postgresql.md` and ADR-11. This page is kept as the original plan;
where the implementation differs it says so below.

Differences from the plan:
- Trigger errors use a custom SQLSTATE `23B01` (an integrity-class code) rather than
  `P0001`, so drivers report them as integrity errors exactly as on SQLite.
- Locking uses per-workspace **advisory** locks plus row locks at READ COMMITTED, not
  SERIALIZABLE with retries; there are no automatic retries.
- The workspace context is set with `set_config(…, true)` from an `after_begin`
  listener (equivalent to `SET LOCAL`), and `current_setting` is read through
  `beanlog_current_workspace()` so an unset context means no rows.
- Open questions §5: hosting stays undecided (requirements in `docs/postgresql.md` §10);
  7B went ahead before sync; SQLAlchemy's pool is used; PgBouncer is not supported (startup
  `options` carry the timeouts).
- Driver: psycopg 3.3.9; minimum PostgreSQL 15.

## 1. Why 7A is shaped for the move

- Ownership is a plain `workspace_id` column on all 21 owned tables. PostgreSQL row-level
  security (RLS) can enforce exactly the predicate the application already applies.
- Public identifiers are UUIDv7 strings, which map to the native `uuid` type and are
  index-friendly because they are time-ordered.
- Sessions are opaque rows (not JWTs), so the session store moves with the database.
- Throttles, invites and audit events are tables, not process memory, so they survive
  multiple app processes.
- All application SQL goes through SQLAlchemy 2.x Core/ORM. The service code has no
  `text()` SQL.

## 2. SQLite-specific behaviour to replace

| Today (SQLite) | Where | PostgreSQL replacement |
|---|---|---|
| 99 triggers using `RAISE(ABORT, 'token')`: 40 ledger/lifecycle triggers from Phases 3C–6 and 59 workspace-isolation/REPLACE triggers from 7A | Alembic revisions | **Isolation:** composite foreign keys `(workspace_id, parent_id) → parent(workspace_id, id)`, which need a `UNIQUE (workspace_id, id)` on each parent. They are declarative, faster and cannot be forgotten. **Immutability/lifecycle:** PL/pgSQL `BEFORE UPDATE/DELETE` trigger functions that raise with a custom `SQLSTATE` and the same token in `MESSAGE` |
| `trg_<t>_no_replace` (INSERT OR REPLACE guard) | 7A | Not needed: PostgreSQL has no REPLACE. `ON CONFLICT` is explicit |
| `BEGIN IMMEDIATE` write lock (`write_transaction`) | `app/db/session.py`, ledger, idempotency, refresh rotation | `SELECT … FOR UPDATE` on the bag / brew session / refresh-token row; or `SERIALIZABLE` with a retry on `40001`. The exactly-once brew consumption keeps its UNIQUE link as the final guarantee |
| `PRAGMA foreign_keys=ON`, `busy_timeout`, WAL | engine connect hook | Not needed; use `lock_timeout` and `statement_timeout` per transaction |
| `sqlite_autoincrement` | three library tables (prevents id reuse) | `GENERATED ALWAYS AS IDENTITY`; sequences never reuse ids |
| Transactional-DDL workaround for pysqlite | `create_db_engine(transactional_ddl=True)` | Native transactional DDL |
| `quick_check`, `foreign_key_check`, `sqlite_master` trigger inventory | `app/ops/schema.py`, preflight | `pg_catalog` checks: required constraints, triggers and RLS policies present |
| File backup and restore (`app/ops/backup.py`) | ops | `pg_dump -Fc` / `pg_restore` with the same post-restore steps: verify, revoke every session |
| Error mapping by message token | `app/core/errors.py` | Map SQLSTATE (`23505` unique, `23503` FK, custom `P0001` + token) to the same API error codes |
| `String(36)` public ids | ownership mixin | SQLAlchemy `Uuid` type (native `uuid`) |
| UTC datetimes stored as naive text | `UTCDateTime` | `timestamptz` |

## 3. Enforcement in PostgreSQL

1. **Composite FKs** for every same-workspace reference (they replace the isolation
   triggers).
2. **RLS** on every owned table: `USING (workspace_id = current_setting('beanlog.workspace_id')::bigint)`
   with `FORCE ROW LEVEL SECURITY`. The application role is not the table owner and has no
   `BYPASSRLS`.
3. Per request, `SET LOCAL beanlog.workspace_id = :id` inside the request transaction.
   This happens where `bind_workspace` is called today. `SET LOCAL` is
   transaction-scoped, so a pooled connection cannot carry it into another request.
4. The ORM criteria and the SQL guard stay in place as the first layer. RLS becomes the
   database backstop, replacing what the triggers do on SQLite.
5. Operator tools (backup, maintenance, CLI) use a separate role with `BYPASSRLS`. They
   never use the application role.

## 4. Migration path (proposed sequence)

1. Make the dialect-neutral changes on SQLite first, each with its own tests: `Uuid`
   type, error mapping by SQLSTATE or token, and `FOR UPDATE` alongside `BEGIN
   IMMEDIATE`.
2. Run the full test suite against a disposable PostgreSQL container. Parametrise the
   engine fixture and keep SQLite as the default until the PostgreSQL suite is green.
3. Write the PostgreSQL schema as a fresh Alembic branch (baseline), not as a replay of
   the SQLite trigger revisions.
4. Write a one-shot data copy tool: SQLite to PostgreSQL inside one transaction, with row
   counts, ledger sums and public-id sets compared. Run it on fictional and preview data
   only. The owner's data is copied only at cut-over, from a verified backup.
5. Add operational pieces: a container, a volume, backups, health checks and Atlas
   specs. Each is a new-infrastructure decision that needs owner approval.

## 5. Open questions for the owner

- Hosting: PostgreSQL on the same host under Atlas, or a managed service? This affects
  cost and network exposure.
- Should 7B go ahead before mobile sync, or together with it? Sync tables
  (`rev`, operation log) would be designed for PostgreSQL directly.
- Connection pooling: SQLAlchemy's pool alone, or PgBouncer in transaction mode? With
  PgBouncer, `SET LOCAL` still works but session-level settings would not.

## 6. Not decided here

Choice of driver (`psycopg` 3 is the likely default), PostgreSQL version, extensions and
any performance tuning are decided in 7B together with their dependency approvals.
