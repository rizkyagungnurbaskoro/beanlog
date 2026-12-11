"""PostgreSQL: Brew Bench 1-5 stars for mobile brews (Phase 7E)

Revision ID: 9e4b7a2d6c15
Revises: 8c2d5e7f1a30
Create Date: 2026-12-10 18:00:00

Twin of SQLite ``d6a3f8c1e592``, written natively:

* ``brew_review.rating_5`` (nullable, CHECK 1..5); the runtime role's table-level DML on
  ``brew_review`` already covers the new column;
* ``brew_observation``: the CHECK ``rating_5_import_only`` is dropped (a mobile observation
  may carry stars); ``rating_5`` leaves the OBSERVED columns of
  ``trg_brew_observation_immutable`` (imported rows stay immutable through
  ``OLD.origin = 'import'``); the runtime role may UPDATE ``rating_5`` (column grant).

``rating_5`` is Brew Bench's own scale: never converted to or from ``enjoyment``.
Downgrade is refused like the other PostgreSQL revisions; restore a backup instead.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "9e4b7a2d6c15"
down_revision: Union[str, None] = "8c2d5e7f1a30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

APP = "beanlog_app"
OBSERVED = (
    "origin", "coffee_id", "coffee_name", "bag_id", "recipe_version_id", "template_id", "template_name",
    "method", "dose_mg", "water_mg", "ratio_milli", "water_temp_c", "brew_time_s", "grind_clicks",
    "grind_setting", "grinder_id", "grinder_name", "brewed_at", "stock_conflict",
    "import_batch_id", "created_at",
)
_RESOLVED = "('resolved_deducted','resolved_no_deduction')"


def abort_trigger(name: str, timing: str, token: str, when: str = "") -> str:
    clause = f"\nWHEN ({when})" if when else ""
    return f"CREATE TRIGGER {name} {timing} FOR EACH ROW{clause}\nEXECUTE FUNCTION beanlog_abort('{token}')"


_changed = " OR ".join(f"NEW.{c} IS DISTINCT FROM OLD.{c}" for c in OBSERVED)
IMMUTABLE = abort_trigger(
    "trg_brew_observation_immutable", "BEFORE UPDATE ON brew_observation", "observation_immutable",
    f"OLD.origin = 'import' OR {_changed} "
    f"OR (OLD.stock_status IN {_RESOLVED} AND (NEW.stock_status IS DISTINCT FROM OLD.stock_status "
    "OR NEW.resolved_session_id IS DISTINCT FROM OLD.resolved_session_id "
    "OR NEW.resolution_reason IS DISTINCT FROM OLD.resolution_reason "
    "OR NEW.resolved_at IS DISTINCT FROM OLD.resolved_at)) "
    "OR (OLD.stock_status = 'not_tracked' AND NEW.stock_status IS DISTINCT FROM OLD.stock_status) "
    "OR (OLD.stock_status = 'pending' AND NEW.stock_status NOT IN ('pending','resolved_deducted','resolved_no_deduction'))",
)

STATEMENTS = [
    "ALTER TABLE brew_review ADD COLUMN rating_5 integer "
    "CONSTRAINT ck_brew_review_rating_5_range CHECK (rating_5 IS NULL OR (rating_5 BETWEEN 1 AND 5))",
    "ALTER TABLE brew_observation DROP CONSTRAINT ck_brew_observation_rating_5_import_only",
    "DROP TRIGGER trg_brew_observation_immutable ON brew_observation",
    IMMUTABLE,
    f"GRANT UPDATE (rating_5) ON brew_observation TO {APP}",
]


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise RuntimeError(
        "The PostgreSQL rating_5 revision cannot be downgraded in place: restore a backup taken before it instead."
    )
