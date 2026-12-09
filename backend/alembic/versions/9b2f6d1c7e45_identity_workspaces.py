"""identity and workspaces: accounts, device sessions, workspace ownership, public ids (Phase 7A, ADR-10)

Revision ID: 9b2f6d1c7e45
Revises: f8a3c6e2d915
Create Date: 2026-12-09 12:00:00

Additive. No owned table is rebuilt:

* eight identity tables are created;
* ``workspace_id`` (21 owned tables) and ``public_id`` (14 sync-relevant tables) are
  added with ``ALTER TABLE ADD COLUMN``; NOT NULL, workspace existence, immutability,
  well-formed public ids and same-workspace foreign keys are enforced by two triggers
  per table (``trg_<table>_workspace_insert`` / ``_update``);
* ``idempotency_key`` (no triggers, no inbound foreign keys) is rebuilt by
  create-copy-drop-rename so that its primary key becomes (workspace_id, key).

Existing single-user rows are assigned to ONE new workspace flagged
``legacy_unclaimed`` that has no member, so nobody can reach them until the operator
runs ``python -m app.identity.admin claim-legacy`` on the host. No account is created
here. Backfilling would trip the existing immutability and lifecycle triggers, so the
exact SQL of every trigger on the backfilled tables is snapshotted, the triggers are
dropped, rows are updated, the triggers are recreated verbatim and the result is
compared with the snapshot (the migration aborts on any difference).

Downgrade drops the new triggers, indexes, columns and identity tables (accounts and
sessions are lost; owned data stays). It refuses when two workspaces used the same
idempotency key, because the old table cannot hold both.
"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import text

from app.core.clock import utcnow
from app.db.ownership import new_public_id

revision: str = "9b2f6d1c7e45"
down_revision: Union[str, None] = "f8a3c6e2d915"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

IDENTITY_TABLES = [
    "user_account", "workspace", "workspace_membership", "auth_session",
    "auth_refresh_token", "auth_throttle", "registration_invite", "auth_event",
]

# Frozen DDL, generated once from app.identity.models (metadata-drift tests guard parity).
IDENTITY_DDL = [
    """
CREATE TABLE user_account (
	id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
	public_id VARCHAR(36) NOT NULL,
	email VARCHAR NOT NULL,
	email_normalized VARCHAR NOT NULL,
	display_name VARCHAR,
	password_hash VARCHAR NOT NULL,
	password_changed_at DATETIME NOT NULL,
	disabled_at DATETIME,
	created_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	CONSTRAINT ck_user_account_email_normalized_form CHECK (typeof(email_normalized)='text' AND email_normalized = lower(email_normalized) AND length(email_normalized) BETWEEN 3 AND 254),
	CONSTRAINT ck_user_account_password_hash_argon2id CHECK (password_hash LIKE '$argon2id$%'),
	CONSTRAINT uq_user_account_public_id UNIQUE (public_id),
	CONSTRAINT uq_user_account_email_normalized UNIQUE (email_normalized)
)
""",
    """
CREATE TABLE workspace (
	id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
	public_id VARCHAR(36) NOT NULL,
	name VARCHAR NOT NULL,
	kind VARCHAR NOT NULL,
	legacy_unclaimed BOOLEAN NOT NULL,
	created_at DATETIME NOT NULL,
	CONSTRAINT ck_workspace_kind_values CHECK (kind IN ('personal')),
	CONSTRAINT ck_workspace_legacy_flag CHECK (typeof(legacy_unclaimed)='integer' AND legacy_unclaimed IN (0,1)),
	CONSTRAINT uq_workspace_public_id UNIQUE (public_id)
)
""",
    """CREATE UNIQUE INDEX uq_workspace_one_legacy ON workspace (legacy_unclaimed) WHERE legacy_unclaimed = 1""",
    """
CREATE TABLE workspace_membership (
	id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
	workspace_id INTEGER NOT NULL,
	user_id INTEGER NOT NULL,
	role VARCHAR NOT NULL,
	created_at DATETIME NOT NULL,
	CONSTRAINT ck_workspace_membership_role_values CHECK (role IN ('owner')),
	CONSTRAINT uq_workspace_membership_workspace_id UNIQUE (workspace_id, user_id),
	CONSTRAINT fk_workspace_membership_workspace_id_workspace FOREIGN KEY(workspace_id) REFERENCES workspace (id) ON DELETE RESTRICT,
	CONSTRAINT fk_workspace_membership_user_id_user_account FOREIGN KEY(user_id) REFERENCES user_account (id) ON DELETE RESTRICT
)
""",
    """CREATE INDEX ix_workspace_membership_user_id ON workspace_membership (user_id)""",
    """CREATE UNIQUE INDEX uq_membership_one_owned_workspace ON workspace_membership (user_id) WHERE role = 'owner'""",
    """CREATE UNIQUE INDEX uq_membership_one_owner ON workspace_membership (workspace_id) WHERE role = 'owner'""",
    """
CREATE TABLE auth_session (
	id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
	public_id VARCHAR(36) NOT NULL,
	user_id INTEGER NOT NULL,
	workspace_id INTEGER NOT NULL,
	client VARCHAR NOT NULL,
	device_label VARCHAR,
	access_token_hash VARCHAR(64),
	previous_access_token_hash VARCHAR(64),
	access_expires_at DATETIME NOT NULL,
	expires_at DATETIME NOT NULL,
	created_at DATETIME NOT NULL,
	last_seen_at DATETIME NOT NULL,
	revoked_at DATETIME,
	revoke_reason VARCHAR,
	CONSTRAINT ck_auth_session_client_values CHECK (client IN ('web','mobile')),
	CONSTRAINT ck_auth_session_revoke_reason_values CHECK (revoke_reason IS NULL OR revoke_reason IN ('logout','logout_all','reuse_detected','password_changed','device_revoked','operator')),
	CONSTRAINT ck_auth_session_revoked_pair CHECK ((revoked_at IS NULL) = (revoke_reason IS NULL)),
	CONSTRAINT ck_auth_session_access_hash_form CHECK (access_token_hash IS NULL OR (typeof(access_token_hash)='text' AND length(access_token_hash)=64)),
	CONSTRAINT ck_auth_session_device_label_length CHECK (device_label IS NULL OR length(device_label) <= 100),
	CONSTRAINT uq_auth_session_public_id UNIQUE (public_id),
	CONSTRAINT fk_auth_session_user_id_user_account FOREIGN KEY(user_id) REFERENCES user_account (id) ON DELETE RESTRICT,
	CONSTRAINT fk_auth_session_workspace_id_workspace FOREIGN KEY(workspace_id) REFERENCES workspace (id) ON DELETE RESTRICT,
	CONSTRAINT uq_auth_session_access_token_hash UNIQUE (access_token_hash)
)
""",
    """CREATE INDEX ix_auth_session_previous_access_token_hash ON auth_session (previous_access_token_hash)""",
    """CREATE INDEX ix_auth_session_user_id ON auth_session (user_id)""",
    """
CREATE TABLE auth_refresh_token (
	id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
	session_id INTEGER NOT NULL,
	token_hash VARCHAR(64) NOT NULL,
	created_at DATETIME NOT NULL,
	expires_at DATETIME NOT NULL,
	used_at DATETIME,
	parent_id INTEGER,
	CONSTRAINT ck_auth_refresh_token_token_hash_form CHECK (typeof(token_hash)='text' AND length(token_hash)=64),
	CONSTRAINT fk_auth_refresh_token_session_id_auth_session FOREIGN KEY(session_id) REFERENCES auth_session (id) ON DELETE CASCADE,
	CONSTRAINT uq_auth_refresh_token_token_hash UNIQUE (token_hash),
	CONSTRAINT fk_auth_refresh_token_parent_id_auth_refresh_token FOREIGN KEY(parent_id) REFERENCES auth_refresh_token (id) ON DELETE CASCADE
)
""",
    """CREATE INDEX ix_auth_refresh_token_parent_id ON auth_refresh_token (parent_id)""",
    """CREATE INDEX ix_auth_refresh_token_session_id ON auth_refresh_token (session_id)""",
    """
CREATE TABLE auth_throttle (
	scope VARCHAR NOT NULL,
	key_hash VARCHAR(64) NOT NULL,
	window_started_at DATETIME NOT NULL,
	failures INTEGER NOT NULL,
	locked_until DATETIME,
	CONSTRAINT pk_auth_throttle PRIMARY KEY (scope, key_hash),
	CONSTRAINT ck_auth_throttle_key_hash_form CHECK (typeof(key_hash)='text' AND length(key_hash)=64)
)
""",
    """
CREATE TABLE registration_invite (
	id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
	code_hash VARCHAR(64) NOT NULL,
	note TEXT,
	created_at DATETIME NOT NULL,
	expires_at DATETIME NOT NULL,
	used_at DATETIME,
	used_by_user_id INTEGER,
	CONSTRAINT ck_registration_invite_code_hash_form CHECK (typeof(code_hash)='text' AND length(code_hash)=64),
	CONSTRAINT uq_registration_invite_code_hash UNIQUE (code_hash),
	CONSTRAINT fk_registration_invite_used_by_user_id_user_account FOREIGN KEY(used_by_user_id) REFERENCES user_account (id) ON DELETE RESTRICT
)
""",
    """
CREATE TABLE auth_event (
	id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
	event_type VARCHAR NOT NULL,
	user_id INTEGER,
	session_id INTEGER,
	created_at DATETIME NOT NULL,
	CONSTRAINT fk_auth_event_user_id_user_account FOREIGN KEY(user_id) REFERENCES user_account (id) ON DELETE SET NULL,
	CONSTRAINT fk_auth_event_session_id_auth_session FOREIGN KEY(session_id) REFERENCES auth_session (id) ON DELETE SET NULL
)
""",
    """CREATE INDEX ix_auth_event_user_id ON auth_event (user_id)""",
]

# Primary-key column of owned tables whose key is not ``id``.
PK = {"coffee_preferred_recipe": "coffee_id", "brew_review": "session_id", "brew_correction_grant": "event_id"}

# Tables whose existing BEFORE INSERT triggers already refuse a reused id (Phase 3C).
HAS_REPLACE_GUARD = {"coffee_bag", "inventory_event"}

# (table, has public_id, [(fk column, parent table)]) -- frozen from the models.
OWNED: list[tuple[str, bool, list[tuple[str, str]]]] = [
    ("roaster", True, []),
    ("coffee", True, [("roaster_id", "roaster")]),
    ("coffee_tasting_note", False, [("coffee_id", "coffee")]),
    ("coffee_bag", True, [("coffee_id", "coffee")]),
    ("inventory_event", True, [("bag_id", "coffee_bag"), ("corrects_event_id", "inventory_event")]),
    ("coffee_photo", True, [("bag_id", "coffee_bag"), ("coffee_id", "coffee")]),
    ("equipment", True, []),
    ("recipe", True, [("coffee_id", "coffee"), ("parent_recipe_id", "recipe")]),
    ("recipe_version", True, [("brewer_id", "equipment"), ("filter_id", "equipment"), ("grinder_id", "equipment"), ("recipe_id", "recipe")]),
    ("recipe_step", False, [("recipe_version_id", "recipe_version")]),
    ("coffee_preferred_recipe", False, [("coffee_id", "coffee"), ("recipe_id", "recipe"), ("recipe_version_id", "recipe_version")]),
    ("brew_experiment", True, [("baseline_version_id", "recipe_version"), ("coffee_id", "coffee"), ("preferred_version_id", "recipe_version")]),
    ("experiment_variant", False, [("experiment_id", "brew_experiment"), ("recipe_version_id", "recipe_version")]),
    ("brew_session", True, [("bag_id", "coffee_bag"), ("brewer_id", "equipment"), ("coffee_id", "coffee"), ("consumption_event_id", "inventory_event"), ("experiment_id", "brew_experiment"), ("filter_id", "equipment"), ("grinder_id", "equipment"), ("recipe_version_id", "recipe_version")]),
    ("brew_review", False, [("compared_to_session_id", "brew_session"), ("session_id", "brew_session")]),
    ("brew_correction_grant", False, [("event_id", "inventory_event")]),
    ("visit", True, [("roaster_id", "roaster")]),
    ("cupping_session", True, [("visit_id", "visit")]),
    ("tasting", True, [("coffee_id", "coffee"), ("cupping_session_id", "cupping_session"), ("roaster_id", "roaster"), ("visit_id", "visit")]),
    ("visit_photo", True, [("visit_id", "visit")]),
]
ALTERED = [t for t, _, _ in OWNED]
ISOLATION = "workspace_isolation_violation"

IDEMPOTENCY_DDL = """
CREATE TABLE {name} (
	workspace_id INTEGER NOT NULL,
	"key" VARCHAR NOT NULL,
	operation VARCHAR NOT NULL,
	request_hash VARCHAR NOT NULL,
	status_code INTEGER NOT NULL,
	response_json TEXT NOT NULL,
	created_at DATETIME NOT NULL,
	CONSTRAINT pk_idempotency_key PRIMARY KEY (workspace_id, "key"),
	CONSTRAINT ck_idempotency_key_key_format CHECK (typeof(key)='text' AND length(key) BETWEEN 8 AND 64 AND key NOT GLOB '*[^A-Za-z0-9_-]*'),
	CONSTRAINT ck_idempotency_key_request_hash_length CHECK (typeof(request_hash)='text' AND length(request_hash)=64),
	CONSTRAINT ck_idempotency_key_status_code_range CHECK (typeof(status_code)='integer' AND status_code BETWEEN 200 AND 299),
	CONSTRAINT fk_idempotency_key_workspace_id_workspace FOREIGN KEY(workspace_id) REFERENCES workspace (id) ON DELETE RESTRICT
)
"""

# Revision c7e25b94d1a3's table, restored on downgrade.
LEGACY_IDEMPOTENCY_DDL = """
CREATE TABLE {name} (
	"key" VARCHAR NOT NULL,
	operation VARCHAR NOT NULL,
	request_hash VARCHAR NOT NULL,
	status_code INTEGER NOT NULL,
	response_json TEXT NOT NULL,
	created_at DATETIME NOT NULL,
	CONSTRAINT pk_idempotency_key PRIMARY KEY ("key"),
	CONSTRAINT ck_idempotency_key_key_format CHECK (typeof(key)='text' AND length(key) BETWEEN 8 AND 64 AND key NOT GLOB '*[^A-Za-z0-9_-]*'),
	CONSTRAINT ck_idempotency_key_request_hash_length CHECK (typeof(request_hash)='text' AND length(request_hash)=64),
	CONSTRAINT ck_idempotency_key_status_code_range CHECK (typeof(status_code)='integer' AND status_code BETWEEN 200 AND 299)
)
"""

COLUMNS = "\"key\", operation, request_hash, status_code, response_json, created_at"


def _foreign(table: str, column: str, parent: str) -> str:
    return (
        f"(NEW.{column} IS NOT NULL AND EXISTS (SELECT 1 FROM {parent} p "
        f"WHERE p.id = NEW.{column} AND p.workspace_id IS NOT NEW.workspace_id))"
    )


def isolation_triggers() -> dict[str, str]:
    """Two triggers per owned table. A foreign key to a missing row still fails as a
    FOREIGN KEY error; only a row that exists in ANOTHER workspace is rejected here."""
    out: dict[str, str] = {}
    for table, public, fks in OWNED:
        if table not in HAS_REPLACE_GUARD:
            # INSERT OR REPLACE would delete the existing row (and cascade its children)
            # without firing DELETE/UPDATE triggers, moving it to another workspace: an
            # insert may never reuse a key.
            pk = PK.get(table, "id")
            out[f"trg_{table}_no_replace"] = (
                f"CREATE TRIGGER trg_{table}_no_replace BEFORE INSERT ON {table} "
                f"WHEN NEW.{pk} IS NOT NULL AND EXISTS (SELECT 1 FROM {table} x WHERE x.{pk} = NEW.{pk}) "
                "BEGIN SELECT RAISE(ABORT, 'workspace_replace_refused'); END"
            )
        ins = [
            "NEW.workspace_id IS NULL",
            "NOT EXISTS (SELECT 1 FROM workspace w WHERE w.id = NEW.workspace_id)",
        ]
        if public:
            ins.append("NEW.public_id IS NULL OR typeof(NEW.public_id) != 'text' OR length(NEW.public_id) != 36")
        ins += [_foreign(table, c, p) for c, p in fks]
        out[f"trg_{table}_workspace_insert"] = (
            f"CREATE TRIGGER trg_{table}_workspace_insert BEFORE INSERT ON {table} "
            f"WHEN " + " OR ".join(f"({c})" for c in ins) + " "
            f"BEGIN SELECT RAISE(ABORT, '{ISOLATION}'); END"
        )
        watched = ["workspace_id"] + (["public_id"] if public else []) + [c for c, _ in fks]
        upd = ["NEW.workspace_id IS NOT OLD.workspace_id"]
        if public:
            upd.append("NEW.public_id IS NOT OLD.public_id")
        upd += [_foreign(table, c, p) for c, p in fks]
        out[f"trg_{table}_workspace_update"] = (
            f"CREATE TRIGGER trg_{table}_workspace_update BEFORE UPDATE OF {', '.join(watched)} ON {table} "
            f"WHEN " + " OR ".join(f"({c})" for c in upd) + " "
            f"BEGIN SELECT RAISE(ABORT, '{ISOLATION}'); END"
        )
    # Workspaces are never deleted in Phase 7A (owned rows reference them by trigger, not FK).
    out["trg_workspace_no_delete"] = (
        "CREATE TRIGGER trg_workspace_no_delete BEFORE DELETE ON workspace "
        "BEGIN SELECT RAISE(ABORT, 'workspace_undeletable'); END"
    )
    return out


def owned_indexes() -> list[tuple[str, str]]:
    out = []
    for table, public, _ in OWNED:
        out.append((f"ix_{table}_workspace_id", f"CREATE INDEX ix_{table}_workspace_id ON {table} (workspace_id)"))
        if public:
            out.append((f"ix_{table}_public_id", f"CREATE UNIQUE INDEX ix_{table}_public_id ON {table} (public_id)"))
    return out


def _trigger_snapshot(conn) -> list[tuple[str, str, str]]:
    placeholders = ",".join(f"'{t}'" for t in ALTERED)
    return [
        tuple(r)
        for r in conn.execute(text(
            "SELECT name, tbl_name, sql FROM sqlite_master WHERE type='trigger' "
            f"AND tbl_name IN ({placeholders}) ORDER BY name"
        ))
    ]


def _has_rows(conn, table: str) -> bool:
    return conn.execute(text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar() == 1


def upgrade() -> None:
    conn = op.get_bind()
    for statement in IDENTITY_DDL:
        op.execute(statement)
    for table, public, _ in OWNED:
        op.execute(f"ALTER TABLE {table} ADD COLUMN workspace_id INTEGER")
        if public:
            op.execute(f"ALTER TABLE {table} ADD COLUMN public_id VARCHAR(36)")

    legacy_id = None
    if any(_has_rows(conn, t) for t in ALTERED + ["idempotency_key"]):
        now = utcnow().replace(tzinfo=None)
        conn.execute(
            text(
                "INSERT INTO workspace (public_id, name, kind, legacy_unclaimed, created_at) "
                "VALUES (:p, 'Personal workspace', 'personal', 1, :now)"
            ),
            {"p": new_public_id(), "now": now},
        )
        legacy_id = conn.execute(text("SELECT id FROM workspace WHERE legacy_unclaimed = 1")).scalar_one()

        snapshot = _trigger_snapshot(conn)
        for name, _, _ in snapshot:
            op.execute(f"DROP TRIGGER {name}")
        for table, public, _ in OWNED:
            conn.execute(text(f"UPDATE {table} SET workspace_id = :w"), {"w": legacy_id})
            if public:
                ids = [r[0] for r in conn.execute(text(f"SELECT id FROM {table} ORDER BY id"))]
                for row_id in ids:
                    conn.execute(
                        text(f"UPDATE {table} SET public_id = :p WHERE id = :id"),
                        {"p": new_public_id(), "id": row_id},
                    )
        for _, _, sql in snapshot:
            op.execute(sql)
        if _trigger_snapshot(conn) != snapshot:
            raise RuntimeError("Existing triggers were not restored verbatim; aborting.")

    # idempotency_key: new primary key (workspace_id, key).
    op.execute(IDEMPOTENCY_DDL.format(name="idempotency_key_new"))
    if legacy_id is not None:
        conn.execute(
            text(
                f"INSERT INTO idempotency_key_new (workspace_id, {COLUMNS}) "
                f"SELECT :w, {COLUMNS} FROM idempotency_key"
            ),
            {"w": legacy_id},
        )
    op.execute("DROP TABLE idempotency_key")
    op.execute("ALTER TABLE idempotency_key_new RENAME TO idempotency_key")

    for _, sql in owned_indexes():
        op.execute(sql)
    for sql in isolation_triggers().values():
        op.execute(sql)

    for table in ALTERED:
        missing = conn.execute(text(f"SELECT count(*) FROM {table} WHERE workspace_id IS NULL")).scalar()
        if missing:
            raise RuntimeError(f"{table}: rows without a workspace after backfill")
    if conn.execute(text("PRAGMA foreign_key_check")).fetchone() is not None:
        raise RuntimeError("foreign key violations after the identity migration")


def downgrade() -> None:
    conn = op.get_bind()
    # The Phase 6 schema is single-user: downgrading would merge every account's private
    # records into one archive. Refuse unless at most one workspace owns any row.
    owners = " UNION ".join(f"SELECT DISTINCT workspace_id FROM {t}" for t, _, _ in OWNED)
    count = conn.execute(text(f"SELECT count(*) FROM ({owners} UNION SELECT DISTINCT workspace_id FROM idempotency_key)")).scalar()
    if count and count > 1:
        raise RuntimeError(
            f"{count} workspaces own records; downgrading would merge private data into one archive. "
            "Export or remove the other workspaces' data first."
        )
    dup = conn.execute(
        text('SELECT "key" FROM idempotency_key GROUP BY "key" HAVING count(*) > 1 LIMIT 1')
    ).fetchone()
    if dup is not None:
        raise RuntimeError("Two workspaces share an idempotency key; cannot downgrade.")
    for name in isolation_triggers():
        op.execute(f"DROP TRIGGER IF EXISTS {name}")
    for name, _ in owned_indexes():
        op.execute(f"DROP INDEX IF EXISTS {name}")

    op.execute(LEGACY_IDEMPOTENCY_DDL.format(name="idempotency_key_old"))
    op.execute(f"INSERT INTO idempotency_key_old ({COLUMNS}) SELECT {COLUMNS} FROM idempotency_key")
    op.execute("DROP TABLE idempotency_key")
    op.execute("ALTER TABLE idempotency_key_old RENAME TO idempotency_key")

    for table, public, _ in reversed(OWNED):
        if public:
            op.execute(f"ALTER TABLE {table} DROP COLUMN public_id")
        op.execute(f"ALTER TABLE {table} DROP COLUMN workspace_id")
    for table in reversed(IDENTITY_TABLES):
        op.execute(f"DROP TABLE {table}")
