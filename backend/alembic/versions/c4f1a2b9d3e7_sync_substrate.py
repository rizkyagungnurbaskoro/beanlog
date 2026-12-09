"""sync substrate, historical observations and import provenance (Phase 7C, ADR-12)

Revision ID: c4f1a2b9d3e7
Revises: 9b2f6d1c7e45
Create Date: 2026-12-09 23:00:00

Additive: nine new workspace-owned tables, triggers, and a backfill of revisions for
rows that already exist. No existing table, column or trigger is changed.

* Change capture: AFTER INSERT/UPDATE/DELETE triggers on the synchronised tables bump a
  per-workspace counter (``sync_workspace_state.last_rev``) and upsert one row per entity
  into ``sync_change`` in the SAME transaction as the domain write, so a rolled-back
  write leaves no change and a committed write cannot be missed. Child tables
  (tasting notes, preferred recipe, photos, ledger events, recipe steps, reviews,
  template runs) touch their parent entity instead.
* Isolation: new tables reference ``workspace`` by foreign key; references to other
  owned tables are checked by ``trg_<t>_workspace_insert/_update`` as in 9b2f6d1c7e45.
* Integrity: observations are append-only history (no delete; observed values and
  imported rows immutable; stock status only moves pending -> resolved), template runs,
  operation results and source records are immutable.
* Backfill: every existing synchronised row gets a revision (per workspace, in a
  deterministic order); workspaces get a state row with a random cursor epoch.

Downgrade drops all of it. It refuses when observations, import batches or operation
results exist (they would be lost).
"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import text

revision: str = "c4f1a2b9d3e7"
down_revision: Union[str, None] = "9b2f6d1c7e45"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NEW_TABLES = [
    "sync_workspace_state", "sync_change", "sync_device", "sync_operation", "import_batch",
    "import_source_record", "brew_observation", "brew_template_run", "recipe_favorite",
]

# Frozen DDL, generated once from app.sync.models (metadata-drift tests guard parity).
DDL = [
    """
CREATE TABLE sync_workspace_state (
	workspace_id INTEGER NOT NULL,
	last_rev INTEGER NOT NULL,
	floor_rev INTEGER NOT NULL,
	epoch VARCHAR NOT NULL,
	CONSTRAINT pk_sync_workspace_state PRIMARY KEY (workspace_id),
	CONSTRAINT ck_sync_workspace_state_last_rev_range CHECK (last_rev >= 0),
	CONSTRAINT ck_sync_workspace_state_floor_rev_range CHECK (floor_rev >= 0 AND floor_rev <= last_rev),
	CONSTRAINT ck_sync_workspace_state_epoch_length CHECK (length(epoch) BETWEEN 8 AND 64),
	CONSTRAINT fk_sync_workspace_state_workspace_id_workspace FOREIGN KEY(workspace_id) REFERENCES workspace (id) ON DELETE RESTRICT
)
""",
    """
CREATE TABLE sync_change (
	workspace_id INTEGER NOT NULL,
	entity_type VARCHAR NOT NULL,
	entity_public_id VARCHAR(36) NOT NULL,
	rev INTEGER NOT NULL,
	deleted INTEGER NOT NULL,
	changed_at DATETIME NOT NULL,
	CONSTRAINT pk_sync_change PRIMARY KEY (workspace_id, entity_type, entity_public_id),
	CONSTRAINT uq_sync_change_workspace_rev UNIQUE (workspace_id, rev),
	CONSTRAINT ck_sync_change_entity_type_values CHECK (entity_type IN ('roaster','coffee','bag','equipment','recipe','recipe_version','brew','brew_observation','recipe_favorite')),
	CONSTRAINT ck_sync_change_rev_range CHECK (rev >= 1),
	CONSTRAINT ck_sync_change_deleted_flag CHECK (deleted IN (0,1)),
	CONSTRAINT fk_sync_change_workspace_id_workspace FOREIGN KEY(workspace_id) REFERENCES workspace (id) ON DELETE RESTRICT
)
""",
    """
CREATE TABLE sync_device (
	id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
	device_id VARCHAR(36) NOT NULL,
	label VARCHAR,
	last_ack_rev INTEGER NOT NULL,
	created_at DATETIME NOT NULL,
	last_seen_at DATETIME NOT NULL,
	workspace_id INTEGER NOT NULL,
	CONSTRAINT uq_sync_device_workspace_device UNIQUE (workspace_id, device_id),
	CONSTRAINT ck_sync_device_device_id_length CHECK (length(device_id) = 36),
	CONSTRAINT ck_sync_device_label_length CHECK (label IS NULL OR length(label) BETWEEN 1 AND 80),
	CONSTRAINT ck_sync_device_last_ack_rev_range CHECK (last_ack_rev >= 0),
	CONSTRAINT fk_sync_device_workspace_id_workspace FOREIGN KEY(workspace_id) REFERENCES workspace (id) ON DELETE RESTRICT
)
""",
    """
CREATE INDEX ix_sync_device_workspace_id ON sync_device (workspace_id)
""",
    """
CREATE TABLE sync_operation (
	workspace_id INTEGER NOT NULL,
	op_id VARCHAR(36) NOT NULL,
	device_ref INTEGER,
	op_type VARCHAR NOT NULL,
	request_hash VARCHAR NOT NULL,
	outcome VARCHAR NOT NULL,
	result_json TEXT NOT NULL,
	created_at DATETIME NOT NULL,
	CONSTRAINT pk_sync_operation PRIMARY KEY (workspace_id, op_id),
	CONSTRAINT ck_sync_operation_op_id_length CHECK (length(op_id) = 36),
	CONSTRAINT ck_sync_operation_request_hash_length CHECK (length(request_hash) = 64),
	CONSTRAINT ck_sync_operation_outcome_values CHECK (outcome IN ('applied','recorded_with_conflict','conflict','rejected')),
	CONSTRAINT ck_sync_operation_result_json_length CHECK (length(result_json) BETWEEN 2 AND 64000),
	CONSTRAINT fk_sync_operation_workspace_id_workspace FOREIGN KEY(workspace_id) REFERENCES workspace (id) ON DELETE RESTRICT,
	CONSTRAINT fk_sync_operation_device_ref_sync_device FOREIGN KEY(device_ref) REFERENCES sync_device (id) ON DELETE RESTRICT
)
""",
    """
CREATE INDEX ix_sync_operation_device_ref ON sync_operation (device_ref)
""",
    """
CREATE TABLE import_batch (
	id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
	source_system VARCHAR NOT NULL,
	source_app VARCHAR,
	source_exported_at DATETIME,
	source_sha256 VARCHAR NOT NULL,
	report_json TEXT NOT NULL,
	created_at DATETIME NOT NULL,
	workspace_id INTEGER NOT NULL,
	public_id VARCHAR(36),
	CONSTRAINT ck_import_batch_source_system_values CHECK (source_system IN ('brewbench')),
	CONSTRAINT ck_import_batch_source_sha256_length CHECK (length(source_sha256) = 64),
	CONSTRAINT ck_import_batch_source_app_length CHECK (source_app IS NULL OR length(source_app) BETWEEN 1 AND 80),
	CONSTRAINT ck_import_batch_report_json_length CHECK (length(report_json) BETWEEN 2 AND 256000),
	CONSTRAINT fk_import_batch_workspace_id_workspace FOREIGN KEY(workspace_id) REFERENCES workspace (id) ON DELETE RESTRICT
)
""",
    """
CREATE UNIQUE INDEX ix_import_batch_public_id ON import_batch (public_id)
""",
    """
CREATE INDEX ix_import_batch_workspace_id ON import_batch (workspace_id)
""",
    """
CREATE TABLE import_source_record (
	workspace_id INTEGER NOT NULL,
	source_system VARCHAR NOT NULL,
	source_kind VARCHAR NOT NULL,
	source_id VARCHAR NOT NULL,
	entity_type VARCHAR NOT NULL,
	entity_public_id VARCHAR(36) NOT NULL,
	batch_id INTEGER NOT NULL,
	source_values TEXT NOT NULL,
	source_hash VARCHAR NOT NULL,
	created_at DATETIME NOT NULL,
	CONSTRAINT pk_import_source_record PRIMARY KEY (workspace_id, source_system, source_kind, source_id),
	CONSTRAINT ck_import_source_record_source_system_values CHECK (source_system IN ('brewbench')),
	CONSTRAINT ck_import_source_record_source_kind_values CHECK (source_kind IN ('bean','brew','favorite')),
	CONSTRAINT ck_import_source_record_source_id_length CHECK (length(source_id) BETWEEN 1 AND 64),
	CONSTRAINT ck_import_source_record_entity_type_values CHECK (entity_type IN ('roaster','coffee','bag','equipment','recipe','recipe_version','brew','brew_observation','recipe_favorite')),
	CONSTRAINT ck_import_source_record_source_hash_length CHECK (length(source_hash) = 64),
	CONSTRAINT ck_import_source_record_source_values_length CHECK (length(source_values) BETWEEN 2 AND 32000),
	CONSTRAINT fk_import_source_record_workspace_id_workspace FOREIGN KEY(workspace_id) REFERENCES workspace (id) ON DELETE RESTRICT,
	CONSTRAINT fk_import_source_record_batch_id_import_batch FOREIGN KEY(batch_id) REFERENCES import_batch (id) ON DELETE RESTRICT
)
""",
    """
CREATE INDEX ix_import_source_record_batch_id ON import_source_record (batch_id)
""",
    """
CREATE INDEX ix_import_source_record_entity ON import_source_record (workspace_id, entity_type, entity_public_id)
""",
    """
CREATE TABLE brew_observation (
	id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
	origin VARCHAR NOT NULL,
	stock_status VARCHAR NOT NULL,
	coffee_id INTEGER,
	coffee_name VARCHAR,
	bag_id INTEGER,
	recipe_version_id INTEGER,
	template_id VARCHAR,
	template_name VARCHAR,
	method VARCHAR,
	dose_mg INTEGER,
	water_mg INTEGER,
	ratio_milli INTEGER,
	water_temp_c INTEGER,
	brew_time_s INTEGER,
	grind_clicks INTEGER,
	grind_setting VARCHAR,
	grinder_id INTEGER,
	grinder_name VARCHAR,
	brewed_at DATETIME NOT NULL,
	rating_5 INTEGER,
	enjoyment INTEGER,
	tags TEXT NOT NULL,
	note TEXT,
	stock_conflict VARCHAR,
	resolved_session_id INTEGER,
	resolution_reason TEXT,
	resolved_at DATETIME,
	import_batch_id INTEGER,
	created_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	workspace_id INTEGER NOT NULL,
	public_id VARCHAR(36),
	CONSTRAINT ck_brew_observation_origin_values CHECK (origin IN ('import','mobile')),
	CONSTRAINT ck_brew_observation_stock_status_values CHECK (stock_status IN ('historical','not_tracked','pending','resolved_deducted','resolved_no_deduction')),
	CONSTRAINT ck_brew_observation_origin_stock_status CHECK ((origin = 'import') = (stock_status = 'historical')),
	CONSTRAINT ck_brew_observation_resolved_session_link CHECK ((stock_status = 'resolved_deducted') = (resolved_session_id IS NOT NULL)),
	CONSTRAINT ck_brew_observation_stock_conflict_recorded CHECK ((stock_status IN ('pending','resolved_deducted','resolved_no_deduction')) = (stock_conflict IS NOT NULL)),
	CONSTRAINT ck_brew_observation_resolution_reason_required CHECK ((stock_status = 'resolved_no_deduction') = (resolution_reason IS NOT NULL)),
	CONSTRAINT ck_brew_observation_resolved_at_status CHECK ((stock_status IN ('resolved_deducted','resolved_no_deduction')) = (resolved_at IS NOT NULL)),
	CONSTRAINT ck_brew_observation_import_batch_link CHECK ((origin = 'import') = (import_batch_id IS NOT NULL)),
	CONSTRAINT ck_brew_observation_rating_5_import_only CHECK (origin = 'import' OR rating_5 IS NULL),
	CONSTRAINT ck_brew_observation_stock_conflict_values CHECK (stock_conflict IS NULL OR stock_conflict IN ('insufficient_stock','bag_finished','bag_cancelled')),
	CONSTRAINT ck_brew_observation_conflict_bag_required CHECK (stock_status NOT IN ('pending','resolved_deducted','resolved_no_deduction') OR bag_id IS NOT NULL),
	CONSTRAINT ck_brew_observation_coffee_named CHECK (coffee_id IS NOT NULL OR coffee_name IS NOT NULL),
	CONSTRAINT ck_brew_observation_dose_mg_range CHECK (dose_mg IS NULL OR (dose_mg BETWEEN 1 AND 2000000)),
	CONSTRAINT ck_brew_observation_water_mg_range CHECK (water_mg IS NULL OR (water_mg BETWEEN 1 AND 50000000)),
	CONSTRAINT ck_brew_observation_ratio_milli_range CHECK (ratio_milli IS NULL OR (ratio_milli BETWEEN 1 AND 100000)),
	CONSTRAINT ck_brew_observation_water_temp_c_range CHECK (water_temp_c IS NULL OR (water_temp_c BETWEEN 0 AND 100)),
	CONSTRAINT ck_brew_observation_brew_time_s_range CHECK (brew_time_s IS NULL OR (brew_time_s BETWEEN 1 AND 172800)),
	CONSTRAINT ck_brew_observation_grind_clicks_range CHECK (grind_clicks IS NULL OR (grind_clicks BETWEEN 0 AND 1000)),
	CONSTRAINT ck_brew_observation_rating_5_range CHECK (rating_5 IS NULL OR (rating_5 BETWEEN 1 AND 5)),
	CONSTRAINT ck_brew_observation_enjoyment_range CHECK (enjoyment IS NULL OR (enjoyment BETWEEN 1 AND 10)),
	CONSTRAINT ck_brew_observation_grinder_snapshot CHECK (grinder_id IS NULL OR grinder_name IS NOT NULL),
	CONSTRAINT ck_brew_observation_coffee_name_length CHECK (coffee_name IS NULL OR length(coffee_name) BETWEEN 1 AND 200),
	CONSTRAINT ck_brew_observation_template_id_length CHECK (template_id IS NULL OR length(template_id) BETWEEN 1 AND 64),
	CONSTRAINT ck_brew_observation_template_name_length CHECK (template_name IS NULL OR length(template_name) BETWEEN 1 AND 200),
	CONSTRAINT ck_brew_observation_grind_setting_length CHECK (grind_setting IS NULL OR length(grind_setting) BETWEEN 1 AND 200),
	CONSTRAINT ck_brew_observation_note_length CHECK (note IS NULL OR length(note) BETWEEN 1 AND 4000),
	CONSTRAINT ck_brew_observation_resolution_reason_length CHECK (resolution_reason IS NULL OR length(resolution_reason) BETWEEN 1 AND 500),
	CONSTRAINT ck_brew_observation_tags_length CHECK (length(tags) BETWEEN 2 AND 4000),
	CONSTRAINT ck_brew_observation_method_values CHECK (method IS NULL OR method IN ('pour_over','immersion','aeropress','espresso','cold_brew','other')),
	CONSTRAINT fk_brew_observation_coffee_id_coffee FOREIGN KEY(coffee_id) REFERENCES coffee (id) ON DELETE RESTRICT,
	CONSTRAINT fk_brew_observation_bag_id_coffee_bag FOREIGN KEY(bag_id) REFERENCES coffee_bag (id) ON DELETE RESTRICT,
	CONSTRAINT fk_brew_observation_recipe_version_id_recipe_version FOREIGN KEY(recipe_version_id) REFERENCES recipe_version (id) ON DELETE RESTRICT,
	CONSTRAINT fk_brew_observation_grinder_id_equipment FOREIGN KEY(grinder_id) REFERENCES equipment (id) ON DELETE RESTRICT,
	CONSTRAINT uq_brew_observation_resolved_session_id UNIQUE (resolved_session_id),
	CONSTRAINT fk_brew_observation_resolved_session_id_brew_session FOREIGN KEY(resolved_session_id) REFERENCES brew_session (id) ON DELETE RESTRICT,
	CONSTRAINT fk_brew_observation_import_batch_id_import_batch FOREIGN KEY(import_batch_id) REFERENCES import_batch (id) ON DELETE RESTRICT,
	CONSTRAINT fk_brew_observation_workspace_id_workspace FOREIGN KEY(workspace_id) REFERENCES workspace (id) ON DELETE RESTRICT
)
""",
    """
CREATE INDEX ix_brew_observation_bag_id ON brew_observation (bag_id)
""",
    """
CREATE INDEX ix_brew_observation_brewed_at ON brew_observation (brewed_at)
""",
    """
CREATE INDEX ix_brew_observation_coffee_id ON brew_observation (coffee_id)
""",
    """
CREATE INDEX ix_brew_observation_grinder_id ON brew_observation (grinder_id)
""",
    """
CREATE INDEX ix_brew_observation_import_batch_id ON brew_observation (import_batch_id)
""",
    """
CREATE UNIQUE INDEX ix_brew_observation_public_id ON brew_observation (public_id)
""",
    """
CREATE INDEX ix_brew_observation_recipe_version_id ON brew_observation (recipe_version_id)
""",
    """
CREATE INDEX ix_brew_observation_workspace_id ON brew_observation (workspace_id)
""",
    """
CREATE TABLE brew_template_run (
	id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
	session_id INTEGER,
	observation_id INTEGER,
	template_id VARCHAR NOT NULL,
	engine_version INTEGER NOT NULL,
	inputs_json TEXT NOT NULL,
	calculated_json TEXT,
	created_at DATETIME NOT NULL,
	workspace_id INTEGER NOT NULL,
	CONSTRAINT ck_brew_template_run_one_brew CHECK ((session_id IS NULL) <> (observation_id IS NULL)),
	CONSTRAINT ck_brew_template_run_template_id_length CHECK (length(template_id) BETWEEN 1 AND 64),
	CONSTRAINT ck_brew_template_run_engine_version_range CHECK (engine_version BETWEEN 1 AND 1000000),
	CONSTRAINT ck_brew_template_run_inputs_json_length CHECK (length(inputs_json) BETWEEN 2 AND 32000),
	CONSTRAINT ck_brew_template_run_calculated_json_length CHECK (calculated_json IS NULL OR length(calculated_json) BETWEEN 2 AND 32000),
	CONSTRAINT uq_brew_template_run_session_id UNIQUE (session_id),
	CONSTRAINT fk_brew_template_run_session_id_brew_session FOREIGN KEY(session_id) REFERENCES brew_session (id) ON DELETE RESTRICT,
	CONSTRAINT uq_brew_template_run_observation_id UNIQUE (observation_id),
	CONSTRAINT fk_brew_template_run_observation_id_brew_observation FOREIGN KEY(observation_id) REFERENCES brew_observation (id) ON DELETE RESTRICT,
	CONSTRAINT fk_brew_template_run_workspace_id_workspace FOREIGN KEY(workspace_id) REFERENCES workspace (id) ON DELETE RESTRICT
)
""",
    """
CREATE INDEX ix_brew_template_run_workspace_id ON brew_template_run (workspace_id)
""",
    """
CREATE TABLE recipe_favorite (
	id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
	template_id VARCHAR,
	recipe_id INTEGER,
	created_at DATETIME NOT NULL,
	workspace_id INTEGER NOT NULL,
	public_id VARCHAR(36),
	CONSTRAINT ck_recipe_favorite_one_target CHECK ((template_id IS NULL) <> (recipe_id IS NULL)),
	CONSTRAINT ck_recipe_favorite_template_id_length CHECK (template_id IS NULL OR length(template_id) BETWEEN 1 AND 64),
	CONSTRAINT uq_recipe_favorite_template UNIQUE (workspace_id, template_id),
	CONSTRAINT uq_recipe_favorite_recipe UNIQUE (workspace_id, recipe_id),
	CONSTRAINT fk_recipe_favorite_recipe_id_recipe FOREIGN KEY(recipe_id) REFERENCES recipe (id) ON DELETE CASCADE,
	CONSTRAINT fk_recipe_favorite_workspace_id_workspace FOREIGN KEY(workspace_id) REFERENCES workspace (id) ON DELETE RESTRICT
)
""",
    """
CREATE UNIQUE INDEX ix_recipe_favorite_public_id ON recipe_favorite (public_id)
""",
    """
CREATE INDEX ix_recipe_favorite_recipe_id ON recipe_favorite (recipe_id)
""",
    """
CREATE INDEX ix_recipe_favorite_workspace_id ON recipe_favorite (workspace_id)
""",
]

ISOLATION = "workspace_isolation_violation"
# (table, has public_id, same-workspace references (column, parent table))
OWNED_NEW = [
    ("sync_device", False, []),
    ("sync_operation", False, [("device_ref", "sync_device")]),
    ("import_batch", True, []),
    ("import_source_record", False, [("batch_id", "import_batch")]),
    ("brew_observation", True, [
        ("bag_id", "coffee_bag"), ("coffee_id", "coffee"), ("grinder_id", "equipment"),
        ("import_batch_id", "import_batch"), ("recipe_version_id", "recipe_version"),
        ("resolved_session_id", "brew_session"),
    ]),
    ("brew_template_run", False, [("observation_id", "brew_observation"), ("session_id", "brew_session")]),
    ("recipe_favorite", True, [("recipe_id", "recipe")]),
]


def _foreign(column: str, parent: str) -> str:
    return (
        f"(NEW.{column} IS NOT NULL AND EXISTS (SELECT 1 FROM {parent} p "
        f"WHERE p.id = NEW.{column} AND p.workspace_id IS NOT NEW.workspace_id))"
    )


def isolation_triggers() -> dict[str, str]:
    out: dict[str, str] = {}
    for table, public, fks in OWNED_NEW:
        ins = [_foreign(c, p) for c, p in fks]
        if public:
            ins.insert(0, "NEW.public_id IS NULL OR typeof(NEW.public_id) != 'text' OR length(NEW.public_id) != 36")
        if ins:
            out[f"trg_{table}_workspace_insert"] = (
                f"CREATE TRIGGER trg_{table}_workspace_insert BEFORE INSERT ON {table} WHEN "
                + " OR ".join(f"({c})" for c in ins) + f" BEGIN SELECT RAISE(ABORT, '{ISOLATION}'); END"
            )
        watched = ["workspace_id"] + (["public_id"] if public else []) + [c for c, _ in fks]
        upd = ["NEW.workspace_id IS NOT OLD.workspace_id"]
        if public:
            upd.append("NEW.public_id IS NOT OLD.public_id")
        upd += [_foreign(c, p) for c, p in fks]
        out[f"trg_{table}_workspace_update"] = (
            f"CREATE TRIGGER trg_{table}_workspace_update BEFORE UPDATE OF {', '.join(watched)} ON {table} WHEN "
            + " OR ".join(f"({c})" for c in upd) + f" BEGIN SELECT RAISE(ABORT, '{ISOLATION}'); END"
        )
    return out


# Observed values of a brew observation never change; imported rows never change at all.
OBSERVED = (
    "origin", "coffee_id", "coffee_name", "bag_id", "recipe_version_id", "template_id", "template_name",
    "method", "dose_mg", "water_mg", "ratio_milli", "water_temp_c", "brew_time_s", "grind_clicks",
    "grind_setting", "grinder_id", "grinder_name", "brewed_at", "rating_5", "stock_conflict",
    "import_batch_id", "created_at",
)
_RESOLVED = "('resolved_deducted','resolved_no_deduction')"


def integrity_triggers() -> dict[str, str]:
    changed = " OR ".join(f"NEW.{c} IS NOT OLD.{c}" for c in OBSERVED)
    return {
        "trg_brew_observation_immutable": (
            "CREATE TRIGGER trg_brew_observation_immutable BEFORE UPDATE ON brew_observation WHEN "
            f"OLD.origin = 'import' OR {changed} "
            f"OR (OLD.stock_status IN {_RESOLVED} AND (NEW.stock_status IS NOT OLD.stock_status "
            "OR NEW.resolved_session_id IS NOT OLD.resolved_session_id OR NEW.resolution_reason IS NOT OLD.resolution_reason "
            "OR NEW.resolved_at IS NOT OLD.resolved_at)) "
            f"OR (OLD.stock_status = 'not_tracked' AND NEW.stock_status IS NOT OLD.stock_status) "
            f"OR (OLD.stock_status = 'pending' AND NEW.stock_status NOT IN ('pending','resolved_deducted','resolved_no_deduction')) "
            "BEGIN SELECT RAISE(ABORT, 'observation_immutable'); END"
        ),
        "trg_brew_observation_undeletable": (
            "CREATE TRIGGER trg_brew_observation_undeletable BEFORE DELETE ON brew_observation "
            "BEGIN SELECT RAISE(ABORT, 'observation_undeletable'); END"
        ),
        # The deducting brew that resolves an observation: a completed session of the same coffee.
        "trg_brew_observation_resolution": (
            "CREATE TRIGGER trg_brew_observation_resolution BEFORE UPDATE OF resolved_session_id ON brew_observation "
            "WHEN NEW.resolved_session_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM brew_session s "
            "WHERE s.id = NEW.resolved_session_id AND s.status = 'completed' AND s.coffee_id IS NEW.coffee_id) "
            "BEGIN SELECT RAISE(ABORT, 'observation_resolution_invalid'); END"
        ),
        "trg_brew_template_run_immutable": (
            "CREATE TRIGGER trg_brew_template_run_immutable BEFORE UPDATE ON brew_template_run "
            "BEGIN SELECT RAISE(ABORT, 'template_run_immutable'); END"
        ),
        "trg_sync_operation_immutable": (
            "CREATE TRIGGER trg_sync_operation_immutable BEFORE UPDATE ON sync_operation "
            "BEGIN SELECT RAISE(ABORT, 'sync_operation_immutable'); END"
        ),
        "trg_sync_operation_undeletable": (
            "CREATE TRIGGER trg_sync_operation_undeletable BEFORE DELETE ON sync_operation "
            "BEGIN SELECT RAISE(ABORT, 'sync_operation_immutable'); END"
        ),
        "trg_import_source_record_immutable": (
            "CREATE TRIGGER trg_import_source_record_immutable BEFORE UPDATE ON import_source_record "
            "BEGIN SELECT RAISE(ABORT, 'source_record_immutable'); END"
        ),
        "trg_import_batch_immutable": (
            "CREATE TRIGGER trg_import_batch_immutable BEFORE UPDATE ON import_batch "
            "BEGIN SELECT RAISE(ABORT, 'import_batch_immutable'); END"
        ),
    }


# --- change capture -----------------------------------------------------------------

# Tables whose rows ARE synchronised entities: (table, entity type, events).
SELF = [
    ("roaster", "roaster", ("insert", "update", "delete")),
    ("coffee", "coffee", ("insert", "update", "delete")),
    ("coffee_bag", "bag", ("insert", "update", "delete")),
    ("equipment", "equipment", ("insert", "update", "delete")),
    ("recipe", "recipe", ("insert", "update", "delete")),
    ("recipe_version", "recipe_version", ("insert", "delete")),
    ("brew_session", "brew", ("insert", "update", "delete")),
    ("brew_observation", "brew_observation", ("insert", "update")),
    ("recipe_favorite", "recipe_favorite", ("insert", "delete")),
]
# Child tables whose changes alter a parent's representation: (table, parent table,
# parent entity type, foreign-key column, events).
CHILD = [
    ("coffee_tasting_note", "coffee", "coffee", "coffee_id", ("insert", "update", "delete")),
    ("coffee_preferred_recipe", "coffee", "coffee", "coffee_id", ("insert", "update", "delete")),
    ("coffee_photo", "coffee", "coffee", "coffee_id", ("insert", "update", "delete")),
    ("inventory_event", "coffee_bag", "bag", "bag_id", ("insert",)),
    ("recipe_step", "recipe_version", "recipe_version", "recipe_version_id", ("insert",)),
    ("brew_review", "brew_session", "brew", "session_id", ("insert", "update", "delete")),
    ("brew_template_run", "brew_session", "brew", "session_id", ("insert",)),
    ("brew_template_run", "brew_observation", "brew_observation", "observation_id", ("insert",)),
]
_TIMING = {"insert": "AFTER INSERT", "update": "AFTER UPDATE", "delete": "AFTER DELETE"}


def _bump(ws: str, etype: str, pid: str, deleted: int, source: str = "", where: str = "") -> str:
    """Two statements: advance the workspace counter, then record the entity at it.
    ``source``/``where`` restrict both to an existing parent row (none -> no-op)."""
    exists = f" WHERE EXISTS (SELECT 1 {source} {where})" if source else ""
    state = (
        "INSERT INTO sync_workspace_state (workspace_id, last_rev, floor_rev, epoch) "
        f"SELECT {ws}, 1, 0, lower(hex(randomblob(16))){exists} "
        "ON CONFLICT(workspace_id) DO UPDATE SET last_rev = last_rev + 1;"
    )
    change = (
        "INSERT INTO sync_change (workspace_id, entity_type, entity_public_id, rev, deleted, changed_at) "
        f"SELECT {ws}, '{etype}', {pid}, s.last_rev, {deleted}, datetime('now') "
        f"FROM sync_workspace_state s {source.replace('FROM', ',') if source else ''} "
        f"WHERE s.workspace_id = {ws}{' AND ' + where.removeprefix('WHERE ') if where else ''} "
        "ON CONFLICT(workspace_id, entity_type, entity_public_id) DO UPDATE SET "
        "rev = excluded.rev, deleted = excluded.deleted, changed_at = excluded.changed_at;"
    )
    return state + " " + change


def capture_triggers() -> dict[str, str]:
    out: dict[str, str] = {}
    for table, etype, events in SELF:
        for ev in events:
            row = "OLD" if ev == "delete" else "NEW"
            name = f"trg_{table}_sync_{ev}"
            body = _bump(f"{row}.workspace_id", etype, f"{row}.public_id", 1 if ev == "delete" else 0)
            out[name] = f"CREATE TRIGGER {name} {_TIMING[ev]} ON {table} BEGIN {body} END"
    for table, parent, etype, column, events in CHILD:
        for ev in events:
            row = "OLD" if ev == "delete" else "NEW"
            suffix = "" if table != "brew_template_run" else ("_session" if parent == "brew_session" else "_observation")
            name = f"trg_{table}_sync_{ev}{suffix}"
            body = _bump(
                "p.workspace_id", etype, "p.public_id", 0,
                source=f"FROM {parent} p", where=f"WHERE p.id = {row}.{column}",
            )
            # the counter statement runs outside the FROM: name the parent's workspace via the row
            body = body.replace("SELECT p.workspace_id, 1, 0", f"SELECT {row}.workspace_id, 1, 0", 1)
            out[name] = f"CREATE TRIGGER {name} {_TIMING[ev]} ON {table} WHEN {row}.{column} IS NOT NULL BEGIN {body} END"
    return out


# Backfill order of entity types within a workspace (parents before children).
_BACKFILL = [
    ("roaster", "roaster"), ("coffee", "coffee"), ("coffee_bag", "bag"), ("equipment", "equipment"),
    ("recipe", "recipe"), ("recipe_version", "recipe_version"), ("brew_session", "brew"),
]


def upgrade() -> None:
    conn = op.get_bind()
    for statement in DDL:
        op.execute(statement)
    union = " UNION ALL ".join(
        f"SELECT workspace_id, '{etype}' AS etype, public_id, {k} AS k, id FROM {table}"
        for k, (table, etype) in enumerate(_BACKFILL)
    )
    conn.execute(text(
        "INSERT INTO sync_change (workspace_id, entity_type, entity_public_id, rev, deleted, changed_at) "
        "SELECT workspace_id, etype, public_id, ROW_NUMBER() OVER (PARTITION BY workspace_id ORDER BY k, id), 0, "
        f"datetime('now') FROM ({union}) WHERE workspace_id IS NOT NULL"
    ))
    conn.execute(text(
        "INSERT INTO sync_workspace_state (workspace_id, last_rev, floor_rev, epoch) "
        "SELECT workspace_id, max(rev), 0, lower(hex(randomblob(16))) FROM sync_change GROUP BY workspace_id"
    ))
    for sql in (*isolation_triggers().values(), *integrity_triggers().values(), *capture_triggers().values()):
        op.execute(sql)
    if conn.execute(text("PRAGMA foreign_key_check")).fetchone() is not None:
        raise RuntimeError("foreign key violations after the sync migration")


def downgrade() -> None:
    conn = op.get_bind()
    for table in ("brew_observation", "import_batch", "sync_operation"):
        if conn.execute(text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar():
            raise RuntimeError(
                f"{table} holds records that the previous schema cannot represent; export them and remove them first."
            )
    for name in (*capture_triggers(), *integrity_triggers(), *isolation_triggers()):
        op.execute(f"DROP TRIGGER IF EXISTS {name}")
    for table in reversed(NEW_TABLES):
        op.execute(f"DROP TABLE {table}")
