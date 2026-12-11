"""Brew Bench 1-5 stars for mobile brews: brew_review.rating_5, mobile observations may carry it (Phase 7E)

Revision ID: d6a3f8c1e592
Revises: c4f1a2b9d3e7
Create Date: 2026-12-10 18:00:00

Additive for clients (sync contract version stays 1): ``rating_5`` is Brew Bench's own 1-5
scale, stored apart from BeanLog's 1-10 ``enjoyment`` and never converted to or from it.

* ``brew_review.rating_5`` (nullable, CHECK 1..5). The desktop review API neither writes nor
  drops it.
* ``brew_observation``: the CHECK ``rating_5_import_only`` is lifted (a mobile observation
  may carry stars) and ``rating_5`` leaves the immutable OBSERVED columns of
  ``trg_brew_observation_immutable`` (a mobile observation's review is editable; imported rows
  stay fully immutable through ``OLD.origin = 'import'``).

SQLite cannot drop a CHECK, so ``brew_observation`` is rebuilt inside this transaction.
``brew_template_run.observation_id`` references it (ON DELETE RESTRICT) with foreign keys ON,
and a RENAME would rewrite that reference, so the rows are stashed, the table dropped and
recreated under its own name with ``PRAGMA defer_foreign_keys`` (the references are checked
again at COMMIT, and explicitly below). Nothing is renamed, so triggers on other tables
that mention ``brew_observation`` keep working. Ids (and the AUTOINCREMENT counter) are kept,
so a public id or row id is never reused. Every index and trigger of the table is recreated
verbatim, except the immutability trigger.

Downgrade refuses when any rating would be lost (a mobile observation or a review holding
``rating_5``); imported ratings are kept.
"""
import hashlib
from typing import Sequence, Union

from alembic import op
from sqlalchemy import text

revision: str = "d6a3f8c1e592"
down_revision: Union[str, None] = "c4f1a2b9d3e7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

IMPORT_ONLY = "\tCONSTRAINT ck_brew_observation_rating_5_import_only CHECK (origin = 'import' OR rating_5 IS NULL),\n"

# The CREATE TABLE of c4f1a2b9d3e7, with the lifted constraint marked.
OBSERVATION_DDL = """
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
@@IMPORT_ONLY@@	CONSTRAINT ck_brew_observation_stock_conflict_values CHECK (stock_conflict IS NULL OR stock_conflict IN ('insufficient_stock','bag_finished','bag_cancelled')),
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

"""

# Observed values of a brew observation never change; imported rows never change at all.
OBSERVED_OLD = (
    "origin", "coffee_id", "coffee_name", "bag_id", "recipe_version_id", "template_id", "template_name",
    "method", "dose_mg", "water_mg", "ratio_milli", "water_temp_c", "brew_time_s", "grind_clicks",
    "grind_setting", "grinder_id", "grinder_name", "brewed_at", "rating_5", "stock_conflict",
    "import_batch_id", "created_at",
)
OBSERVED_NEW = tuple(c for c in OBSERVED_OLD if c != "rating_5")
_RESOLVED = "('resolved_deducted','resolved_no_deduction')"

REVIEW_COLUMN = (
    "ALTER TABLE brew_review ADD COLUMN rating_5 INTEGER CONSTRAINT ck_brew_review_rating_5_range "
    "CHECK (rating_5 IS NULL OR (typeof(rating_5)='integer' AND rating_5 BETWEEN 1 AND 5))"
)


def observation_ddl(import_only: bool) -> str:
    return OBSERVATION_DDL.replace("@@IMPORT_ONLY@@", IMPORT_ONLY if import_only else "").strip("\n")


def immutable_trigger(observed: Sequence[str]) -> str:
    changed = " OR ".join(f"NEW.{c} IS NOT OLD.{c}" for c in observed)
    return (
        "CREATE TRIGGER trg_brew_observation_immutable BEFORE UPDATE ON brew_observation WHEN "
        f"OLD.origin = 'import' OR {changed} "
        f"OR (OLD.stock_status IN {_RESOLVED} AND (NEW.stock_status IS NOT OLD.stock_status "
        "OR NEW.resolved_session_id IS NOT OLD.resolved_session_id OR NEW.resolution_reason IS NOT OLD.resolution_reason "
        "OR NEW.resolved_at IS NOT OLD.resolved_at)) "
        f"OR (OLD.stock_status = 'not_tracked' AND NEW.stock_status IS NOT OLD.stock_status) "
        f"OR (OLD.stock_status = 'pending' AND NEW.stock_status NOT IN ('pending','resolved_deducted','resolved_no_deduction')) "
        "BEGIN SELECT RAISE(ABORT, 'observation_immutable'); END"
    )


def _fingerprint(conn) -> tuple[int, str]:
    h = hashlib.sha256()
    n = 0
    for row in conn.exec_driver_sql("SELECT * FROM brew_observation ORDER BY id"):
        h.update(repr(tuple(row)).encode())
        n += 1
    return n, h.hexdigest()


def _schema_objects(conn) -> dict[str, str]:
    return {
        name: sql for name, sql in conn.exec_driver_sql(
            "SELECT name, sql FROM sqlite_master WHERE tbl_name = 'brew_observation' "
            "AND type IN ('index', 'trigger') AND sql IS NOT NULL ORDER BY type, name"
        )
    }


COLUMNS = (
    "id", "origin", "stock_status", "coffee_id", "coffee_name", "bag_id", "recipe_version_id", "template_id",
    "template_name", "method", "dose_mg", "water_mg", "ratio_milli", "water_temp_c", "brew_time_s", "grind_clicks",
    "grind_setting", "grinder_id", "grinder_name", "brewed_at", "rating_5", "enjoyment", "tags", "note",
    "stock_conflict", "resolved_session_id", "resolution_reason", "resolved_at", "import_batch_id", "created_at",
    "updated_at", "workspace_id", "public_id",
)


def rebuild_observation(conn, ddl: str, immutable_sql: str) -> None:
    """Recreate ``brew_observation`` from ``ddl`` keeping every row, id, index and trigger."""
    # The copy is positional (INSERT ... SELECT *): refuse a table whose columns are not exactly
    # the ones this revision's DDL declares, in the same order.
    found = tuple(r[1] for r in conn.exec_driver_sql("PRAGMA table_info(brew_observation)"))
    if found != COLUMNS:
        raise RuntimeError(f"brew_observation has an unexpected column layout; refusing to rebuild it: {found}")
    before_rows = _fingerprint(conn)
    objects = _schema_objects(conn)
    before_names = set(objects)
    seq = conn.exec_driver_sql("SELECT seq FROM sqlite_sequence WHERE name = 'brew_observation'").scalar()
    conn.exec_driver_sql("PRAGMA defer_foreign_keys = ON")
    conn.exec_driver_sql("CREATE TEMP TABLE brew_observation_stash AS SELECT * FROM brew_observation")
    conn.exec_driver_sql("DROP TABLE brew_observation")
    conn.exec_driver_sql(ddl)
    conn.exec_driver_sql("INSERT INTO brew_observation SELECT * FROM brew_observation_stash")
    conn.exec_driver_sql("DROP TABLE brew_observation_stash")
    if seq is None:  # an empty INSERT ... SELECT still opens the counter at 0: keep "never used"
        conn.exec_driver_sql("DELETE FROM sqlite_sequence WHERE name = 'brew_observation'")
    else:  # DROP TABLE removed the AUTOINCREMENT counter; ids are never reused
        if not conn.exec_driver_sql("UPDATE sqlite_sequence SET seq = ? WHERE name = 'brew_observation'", (seq,)).rowcount:
            conn.exec_driver_sql("INSERT INTO sqlite_sequence (name, seq) VALUES ('brew_observation', ?)", (seq,))
    for name, sql in objects.items():
        conn.exec_driver_sql(immutable_sql if name == "trg_brew_observation_immutable" else sql)
    if _fingerprint(conn) != before_rows:
        raise RuntimeError("brew_observation rows changed during the rebuild")
    if set(_schema_objects(conn)) != before_names:
        raise RuntimeError("brew_observation indexes or triggers changed during the rebuild")
    if conn.exec_driver_sql("SELECT seq FROM sqlite_sequence WHERE name = 'brew_observation'").scalar() != seq:
        raise RuntimeError("brew_observation autoincrement counter changed during the rebuild")
    if conn.exec_driver_sql("PRAGMA foreign_key_check").fetchone() is not None:
        raise RuntimeError("foreign key violations after rebuilding brew_observation")
    if conn.exec_driver_sql("PRAGMA quick_check").scalar() != "ok":
        raise RuntimeError("integrity check failed after rebuilding brew_observation")


def upgrade() -> None:
    conn = op.get_bind()
    op.execute(REVIEW_COLUMN)
    rebuild_observation(conn, observation_ddl(import_only=False), immutable_trigger(OBSERVED_NEW))


def downgrade() -> None:
    conn = op.get_bind()
    if conn.execute(text("SELECT EXISTS (SELECT 1 FROM brew_observation WHERE origin <> 'import' AND rating_5 IS NOT NULL)")).scalar():
        raise RuntimeError(
            "Mobile brew observations hold 1-5 star ratings that the previous schema cannot store; "
            "export or clear them first."
        )
    if conn.execute(text("SELECT EXISTS (SELECT 1 FROM brew_review WHERE rating_5 IS NOT NULL)")).scalar():
        raise RuntimeError(
            "Brew reviews hold 1-5 star ratings that the previous schema cannot store; export or clear them first."
        )
    rebuild_observation(conn, observation_ddl(import_only=True), immutable_trigger(OBSERVED_OLD))
    op.execute("ALTER TABLE brew_review DROP COLUMN rating_5")
