"""brewing lab: equipment, versioned recipes, brew sessions, experiments, reviews

Revision ID: b7d4e2a9c613
Revises: e3a9d7c41f58
Create Date: 2026-12-02 16:00:00

Purely additive: no existing table, trigger or index is touched. The DDL is
frozen SQL (generated once from app/brewing/models.py and checked by the
metadata-drift tests); the revision never imports application code.

WARNING: downgrading past this revision DESTROYS all equipment, recipes, recipe
versions, brew sessions, experiments and reviews. Inventory events written by
brew completions stay in the ledger (they are ordinary consumption/correction
events) but lose their link to a brew session.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "b7d4e2a9c613"
down_revision: Union[str, None] = "e3a9d7c41f58"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ['equipment', 'recipe', 'recipe_version', 'recipe_step', 'coffee_preferred_recipe', 'brew_experiment', 'experiment_variant', 'brew_session', 'brew_review']

DDL = [
    """
CREATE TABLE equipment (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    category VARCHAR NOT NULL,
    name VARCHAR NOT NULL,
    brand VARCHAR,
    model VARCHAR,
    setting_convention TEXT,
    calibration_notes TEXT,
    notes TEXT,
    archived_at DATETIME,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    CONSTRAINT ck_equipment_category_values CHECK (category IN ('brewer','grinder','filter','scale','kettle','other')),
    CONSTRAINT ck_equipment_name_not_blank CHECK (typeof(name)='text' AND length(trim(name, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0),
    CONSTRAINT ck_equipment_grinder_fields CHECK (category='grinder' OR (setting_convention IS NULL AND calibration_notes IS NULL))
)
""",
    """
CREATE TABLE recipe (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    name VARCHAR NOT NULL,
    method VARCHAR NOT NULL,
    coffee_id INTEGER,
    origin VARCHAR NOT NULL,
    parent_recipe_id INTEGER,
    description TEXT,
    archived_at DATETIME,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    CONSTRAINT ck_recipe_name_not_blank CHECK (typeof(name)='text' AND length(trim(name, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0),
    CONSTRAINT ck_recipe_method_values CHECK (method IN ('pour_over','immersion','aeropress','espresso','cold_brew','other')),
    CONSTRAINT ck_recipe_origin_values CHECK (origin IN ('original','duplicate','variation','recommendation')),
    CONSTRAINT ck_recipe_parent_link CHECK ((origin IN ('duplicate','variation')) = (parent_recipe_id IS NOT NULL)),
    CONSTRAINT fk_recipe_coffee_id_coffee FOREIGN KEY(coffee_id) REFERENCES coffee (id) ON DELETE RESTRICT,
    CONSTRAINT fk_recipe_parent_recipe_id_recipe FOREIGN KEY(parent_recipe_id) REFERENCES recipe (id) ON DELETE RESTRICT
)
""",
    """
CREATE INDEX ix_recipe_coffee_id ON recipe (coffee_id)
""",
    """
CREATE INDEX ix_recipe_parent_recipe_id ON recipe (parent_recipe_id)
""",
    """
CREATE TABLE recipe_version (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    recipe_id INTEGER NOT NULL,
    version_number INTEGER NOT NULL,
    dose_mg INTEGER NOT NULL,
    water_mg INTEGER NOT NULL,
    water_temp_c INTEGER,
    grind_setting VARCHAR,
    target_time_s INTEGER,
    brewer_id INTEGER,
    grinder_id INTEGER,
    filter_id INTEGER,
    brewer_name VARCHAR,
    grinder_name VARCHAR,
    filter_name VARCHAR,
    water_note TEXT,
    notes TEXT,
    change_note TEXT,
    created_at DATETIME NOT NULL,
    CONSTRAINT uq_recipe_version_number UNIQUE (recipe_id, version_number),
    CONSTRAINT ck_recipe_version_version_number_range CHECK (typeof(version_number)='integer' AND version_number BETWEEN 1 AND 100000),
    CONSTRAINT ck_recipe_version_dose_mg_range CHECK (typeof(dose_mg)='integer' AND dose_mg BETWEEN 1 AND 2000000),
    CONSTRAINT ck_recipe_version_water_mg_range CHECK (typeof(water_mg)='integer' AND water_mg BETWEEN 1 AND 50000000),
    CONSTRAINT ck_recipe_version_water_temp_c_range CHECK (water_temp_c IS NULL OR (typeof(water_temp_c)='integer' AND water_temp_c BETWEEN 0 AND 100)),
    CONSTRAINT ck_recipe_version_target_time_s_range CHECK (target_time_s IS NULL OR (typeof(target_time_s)='integer' AND target_time_s BETWEEN 1 AND 172800)),
    CONSTRAINT ck_recipe_version_grind_setting_not_blank CHECK (grind_setting IS NULL OR (typeof(grind_setting)='text' AND length(trim(grind_setting, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_recipe_version_brewer_snapshot CHECK (brewer_id IS NULL OR brewer_name IS NOT NULL),
    CONSTRAINT ck_recipe_version_grinder_snapshot CHECK (grinder_id IS NULL OR grinder_name IS NOT NULL),
    CONSTRAINT ck_recipe_version_filter_snapshot CHECK (filter_id IS NULL OR filter_name IS NOT NULL),
    CONSTRAINT fk_recipe_version_recipe_id_recipe FOREIGN KEY(recipe_id) REFERENCES recipe (id) ON DELETE CASCADE,
    CONSTRAINT fk_recipe_version_brewer_id_equipment FOREIGN KEY(brewer_id) REFERENCES equipment (id) ON DELETE RESTRICT,
    CONSTRAINT fk_recipe_version_grinder_id_equipment FOREIGN KEY(grinder_id) REFERENCES equipment (id) ON DELETE RESTRICT,
    CONSTRAINT fk_recipe_version_filter_id_equipment FOREIGN KEY(filter_id) REFERENCES equipment (id) ON DELETE RESTRICT
)
""",
    """
CREATE INDEX ix_recipe_version_recipe_id ON recipe_version (recipe_id)
""",
    """
CREATE TABLE recipe_step (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    recipe_version_id INTEGER NOT NULL,
    position INTEGER NOT NULL,
    kind VARCHAR NOT NULL,
    start_s INTEGER,
    water_target_mg INTEGER,
    instruction TEXT,
    CONSTRAINT uq_recipe_step_position UNIQUE (recipe_version_id, position),
    CONSTRAINT ck_recipe_step_position_range CHECK (typeof(position)='integer' AND position BETWEEN 0 AND 29),
    CONSTRAINT ck_recipe_step_kind_values CHECK (kind IN ('bloom','pour','stir','swirl','wait','press','drawdown','other')),
    CONSTRAINT ck_recipe_step_start_s_range CHECK (start_s IS NULL OR (typeof(start_s)='integer' AND start_s BETWEEN 0 AND 172800)),
    CONSTRAINT ck_recipe_step_water_target_range CHECK (water_target_mg IS NULL OR (typeof(water_target_mg)='integer' AND water_target_mg BETWEEN 1 AND 50000000)),
    CONSTRAINT ck_recipe_step_instruction_not_blank CHECK (instruction IS NULL OR (typeof(instruction)='text' AND length(trim(instruction, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT fk_recipe_step_recipe_version_id_recipe_version FOREIGN KEY(recipe_version_id) REFERENCES recipe_version (id) ON DELETE CASCADE
)
""",
    """
CREATE TABLE coffee_preferred_recipe (
    coffee_id INTEGER NOT NULL,
    recipe_id INTEGER NOT NULL,
    recipe_version_id INTEGER,
    set_at DATETIME NOT NULL,
    CONSTRAINT pk_coffee_preferred_recipe PRIMARY KEY (coffee_id),
    CONSTRAINT fk_coffee_preferred_recipe_coffee_id_coffee FOREIGN KEY(coffee_id) REFERENCES coffee (id) ON DELETE CASCADE,
    CONSTRAINT fk_coffee_preferred_recipe_recipe_id_recipe FOREIGN KEY(recipe_id) REFERENCES recipe (id) ON DELETE CASCADE,
    CONSTRAINT fk_coffee_preferred_recipe_recipe_version_id_recipe_version FOREIGN KEY(recipe_version_id) REFERENCES recipe_version (id) ON DELETE CASCADE
)
""",
    """
CREATE INDEX ix_coffee_preferred_recipe_recipe_id ON coffee_preferred_recipe (recipe_id)
""",
    """
CREATE INDEX ix_coffee_preferred_recipe_recipe_version_id ON coffee_preferred_recipe (recipe_version_id)
""",
    """
CREATE TABLE brew_experiment (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    coffee_id INTEGER NOT NULL,
    title VARCHAR NOT NULL,
    objective VARCHAR NOT NULL,
    objective_text VARCHAR,
    hypothesis TEXT,
    baseline_version_id INTEGER NOT NULL,
    status VARCHAR NOT NULL,
    conclusion TEXT,
    preferred_version_id INTEGER,
    concluded_at DATETIME,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    CONSTRAINT ck_brew_experiment_title_not_blank CHECK (typeof(title)='text' AND length(trim(title, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0),
    CONSTRAINT ck_brew_experiment_objective_values CHECK (objective IN ('sweetness','clarity','floral','acidity','body','less_bitterness','less_astringency','tasting_note','custom')),
    CONSTRAINT ck_brew_experiment_objective_text_required CHECK ((objective IN ('tasting_note','custom')) = (objective_text IS NOT NULL)),
    CONSTRAINT ck_brew_experiment_objective_text_not_blank CHECK (objective_text IS NULL OR (typeof(objective_text)='text' AND length(trim(objective_text, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_brew_experiment_status_values CHECK (status IN ('active','concluded')),
    CONSTRAINT ck_brew_experiment_concluded_at_status CHECK ((status='concluded') = (concluded_at IS NOT NULL)),
    CONSTRAINT fk_brew_experiment_coffee_id_coffee FOREIGN KEY(coffee_id) REFERENCES coffee (id) ON DELETE RESTRICT,
    CONSTRAINT fk_brew_experiment_baseline_version_id_recipe_version FOREIGN KEY(baseline_version_id) REFERENCES recipe_version (id) ON DELETE RESTRICT,
    CONSTRAINT fk_brew_experiment_preferred_version_id_recipe_version FOREIGN KEY(preferred_version_id) REFERENCES recipe_version (id) ON DELETE RESTRICT
)
""",
    """
CREATE INDEX ix_brew_experiment_baseline_version_id ON brew_experiment (baseline_version_id)
""",
    """
CREATE INDEX ix_brew_experiment_coffee_id ON brew_experiment (coffee_id)
""",
    """
CREATE TABLE experiment_variant (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    experiment_id INTEGER NOT NULL,
    recipe_version_id INTEGER NOT NULL,
    label VARCHAR NOT NULL,
    hypothesis TEXT,
    created_at DATETIME NOT NULL,
    CONSTRAINT uq_experiment_variant_version UNIQUE (experiment_id, recipe_version_id),
    CONSTRAINT ck_experiment_variant_label_not_blank CHECK (typeof(label)='text' AND length(trim(label, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0),
    CONSTRAINT fk_experiment_variant_experiment_id_brew_experiment FOREIGN KEY(experiment_id) REFERENCES brew_experiment (id) ON DELETE CASCADE,
    CONSTRAINT fk_experiment_variant_recipe_version_id_recipe_version FOREIGN KEY(recipe_version_id) REFERENCES recipe_version (id) ON DELETE RESTRICT
)
""",
    """
CREATE INDEX ix_experiment_variant_recipe_version_id ON experiment_variant (recipe_version_id)
""",
    """
CREATE TABLE brew_session (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    coffee_id INTEGER NOT NULL,
    bag_id INTEGER NOT NULL,
    recipe_version_id INTEGER,
    experiment_id INTEGER,
    status VARCHAR NOT NULL,
    method VARCHAR NOT NULL,
    objective VARCHAR,
    objective_text VARCHAR,
    planned_dose_mg INTEGER,
    planned_water_mg INTEGER,
    planned_temp_c INTEGER,
    planned_grind_setting VARCHAR,
    planned_time_s INTEGER,
    dose_mg INTEGER,
    water_mg INTEGER,
    water_temp_c INTEGER,
    grind_setting VARCHAR,
    brew_time_s INTEGER,
    brewer_id INTEGER,
    grinder_id INTEGER,
    filter_id INTEGER,
    brewer_name VARCHAR,
    grinder_name VARCHAR,
    filter_name VARCHAR,
    water_note TEXT,
    observations TEXT,
    brewed_at DATETIME NOT NULL,
    consumption_event_id INTEGER,
    completed_at DATETIME,
    voided_at DATETIME,
    void_reason TEXT,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    CONSTRAINT ck_brew_session_status_values CHECK (status IN ('draft','completed','voided')),
    CONSTRAINT ck_brew_session_method_values CHECK (method IN ('pour_over','immersion','aeropress','espresso','cold_brew','other')),
    CONSTRAINT ck_brew_session_event_status_link CHECK ((status='draft') = (consumption_event_id IS NULL)),
    CONSTRAINT ck_brew_session_completed_at_status CHECK ((status='draft') = (completed_at IS NULL)),
    CONSTRAINT ck_brew_session_voided_at_status CHECK ((status='voided') = (voided_at IS NOT NULL)),
    CONSTRAINT ck_brew_session_dose_required CHECK (status='draft' OR dose_mg IS NOT NULL),
    CONSTRAINT ck_brew_session_planned_dose_range CHECK (planned_dose_mg IS NULL OR (typeof(planned_dose_mg)='integer' AND planned_dose_mg BETWEEN 1 AND 2000000)),
    CONSTRAINT ck_brew_session_planned_water_range CHECK (planned_water_mg IS NULL OR (typeof(planned_water_mg)='integer' AND planned_water_mg BETWEEN 1 AND 50000000)),
    CONSTRAINT ck_brew_session_planned_temp_range CHECK (planned_temp_c IS NULL OR (typeof(planned_temp_c)='integer' AND planned_temp_c BETWEEN 0 AND 100)),
    CONSTRAINT ck_brew_session_planned_time_range CHECK (planned_time_s IS NULL OR (typeof(planned_time_s)='integer' AND planned_time_s BETWEEN 1 AND 172800)),
    CONSTRAINT ck_brew_session_dose_mg_range CHECK (dose_mg IS NULL OR (typeof(dose_mg)='integer' AND dose_mg BETWEEN 1 AND 2000000)),
    CONSTRAINT ck_brew_session_water_mg_range CHECK (water_mg IS NULL OR (typeof(water_mg)='integer' AND water_mg BETWEEN 1 AND 50000000)),
    CONSTRAINT ck_brew_session_water_temp_c_range CHECK (water_temp_c IS NULL OR (typeof(water_temp_c)='integer' AND water_temp_c BETWEEN 0 AND 100)),
    CONSTRAINT ck_brew_session_brew_time_s_range CHECK (brew_time_s IS NULL OR (typeof(brew_time_s)='integer' AND brew_time_s BETWEEN 1 AND 172800)),
    CONSTRAINT ck_brew_session_grind_setting_not_blank CHECK (grind_setting IS NULL OR (typeof(grind_setting)='text' AND length(trim(grind_setting, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_brew_session_planned_grind_not_blank CHECK (planned_grind_setting IS NULL OR (typeof(planned_grind_setting)='text' AND length(trim(planned_grind_setting, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_brew_session_objective_values CHECK (objective IS NULL OR objective IN ('sweetness','clarity','floral','acidity','body','less_bitterness','less_astringency','tasting_note','custom')),
    CONSTRAINT ck_brew_session_objective_text_required CHECK (objective IS NULL OR (objective IN ('tasting_note','custom')) = (objective_text IS NOT NULL)),
    CONSTRAINT ck_brew_session_brewer_snapshot CHECK (brewer_id IS NULL OR brewer_name IS NOT NULL),
    CONSTRAINT ck_brew_session_grinder_snapshot CHECK (grinder_id IS NULL OR grinder_name IS NOT NULL),
    CONSTRAINT ck_brew_session_filter_snapshot CHECK (filter_id IS NULL OR filter_name IS NOT NULL),
    CONSTRAINT fk_brew_session_coffee_id_coffee FOREIGN KEY(coffee_id) REFERENCES coffee (id) ON DELETE RESTRICT,
    CONSTRAINT fk_brew_session_bag_id_coffee_bag FOREIGN KEY(bag_id) REFERENCES coffee_bag (id) ON DELETE RESTRICT,
    CONSTRAINT fk_brew_session_recipe_version_id_recipe_version FOREIGN KEY(recipe_version_id) REFERENCES recipe_version (id) ON DELETE RESTRICT,
    CONSTRAINT fk_brew_session_experiment_id_brew_experiment FOREIGN KEY(experiment_id) REFERENCES brew_experiment (id) ON DELETE RESTRICT,
    CONSTRAINT fk_brew_session_brewer_id_equipment FOREIGN KEY(brewer_id) REFERENCES equipment (id) ON DELETE RESTRICT,
    CONSTRAINT fk_brew_session_grinder_id_equipment FOREIGN KEY(grinder_id) REFERENCES equipment (id) ON DELETE RESTRICT,
    CONSTRAINT fk_brew_session_filter_id_equipment FOREIGN KEY(filter_id) REFERENCES equipment (id) ON DELETE RESTRICT,
    CONSTRAINT uq_brew_session_consumption_event_id UNIQUE (consumption_event_id),
    CONSTRAINT fk_brew_session_consumption_event_id_inventory_event FOREIGN KEY(consumption_event_id) REFERENCES inventory_event (id)
)
""",
    """
CREATE INDEX ix_brew_session_bag_id ON brew_session (bag_id)
""",
    """
CREATE INDEX ix_brew_session_brewed_at ON brew_session (brewed_at)
""",
    """
CREATE INDEX ix_brew_session_coffee_id ON brew_session (coffee_id)
""",
    """
CREATE INDEX ix_brew_session_experiment_id ON brew_session (experiment_id)
""",
    """
CREATE INDEX ix_brew_session_recipe_version_id ON brew_session (recipe_version_id)
""",
    """
CREATE TABLE brew_review (
    session_id INTEGER NOT NULL,
    aroma INTEGER,
    sweetness INTEGER,
    acidity INTEGER,
    body INTEGER,
    clarity INTEGER,
    bitterness INTEGER,
    astringency INTEGER,
    enjoyment INTEGER,
    observed_notes TEXT NOT NULL,
    objective_met VARCHAR,
    would_repeat BOOLEAN,
    next_time TEXT,
    notes TEXT,
    compared_to_session_id INTEGER,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    CONSTRAINT pk_brew_review PRIMARY KEY (session_id),
    CONSTRAINT ck_brew_review_aroma_range CHECK (aroma IS NULL OR (typeof(aroma)='integer' AND aroma BETWEEN 0 AND 5)),
    CONSTRAINT ck_brew_review_sweetness_range CHECK (sweetness IS NULL OR (typeof(sweetness)='integer' AND sweetness BETWEEN 0 AND 5)),
    CONSTRAINT ck_brew_review_acidity_range CHECK (acidity IS NULL OR (typeof(acidity)='integer' AND acidity BETWEEN 0 AND 5)),
    CONSTRAINT ck_brew_review_body_range CHECK (body IS NULL OR (typeof(body)='integer' AND body BETWEEN 0 AND 5)),
    CONSTRAINT ck_brew_review_clarity_range CHECK (clarity IS NULL OR (typeof(clarity)='integer' AND clarity BETWEEN 0 AND 5)),
    CONSTRAINT ck_brew_review_bitterness_range CHECK (bitterness IS NULL OR (typeof(bitterness)='integer' AND bitterness BETWEEN 0 AND 5)),
    CONSTRAINT ck_brew_review_astringency_range CHECK (astringency IS NULL OR (typeof(astringency)='integer' AND astringency BETWEEN 0 AND 5)),
    CONSTRAINT ck_brew_review_enjoyment_range CHECK (enjoyment IS NULL OR (typeof(enjoyment)='integer' AND enjoyment BETWEEN 1 AND 10)),
    CONSTRAINT ck_brew_review_observed_notes_json CHECK (typeof(observed_notes)='text' AND json_valid(observed_notes) AND json_type(observed_notes)='array'),
    CONSTRAINT ck_brew_review_objective_met_values CHECK (objective_met IS NULL OR objective_met IN ('yes','partly','no')),
    CONSTRAINT ck_brew_review_would_repeat_flag CHECK (would_repeat IS NULL OR (typeof(would_repeat)='integer' AND would_repeat IN (0,1))),
    CONSTRAINT ck_brew_review_compared_not_self CHECK (compared_to_session_id IS NULL OR compared_to_session_id <> session_id),
    CONSTRAINT fk_brew_review_session_id_brew_session FOREIGN KEY(session_id) REFERENCES brew_session (id) ON DELETE CASCADE,
    CONSTRAINT fk_brew_review_compared_to_session_id_brew_session FOREIGN KEY(compared_to_session_id) REFERENCES brew_session (id)
)
""",
    """
CREATE INDEX ix_brew_review_compared_to_session_id ON brew_review (compared_to_session_id)
""",
]

_LOCKED = (
    "coffee_id", "bag_id", "recipe_version_id", "experiment_id", "method", "brewed_at",
    "objective", "objective_text", "planned_dose_mg", "planned_water_mg", "planned_temp_c",
    "planned_grind_setting", "planned_time_s",
)
_LOCKED_CHANGED = " OR ".join(f"NEW.{c} IS NOT OLD.{c}" for c in _LOCKED)

# Effective quantity of the session's consumption event (original + corrections),
# as a positive number of milligrams.
_EFFECTIVE = (
    "-((SELECT delta_mg FROM inventory_event WHERE id=NEW.consumption_event_id)"
    " + (SELECT coalesce(sum(delta_mg),0) FROM inventory_event"
    " WHERE corrects_event_id=NEW.consumption_event_id))"
)
_LEDGER_MISMATCH = (
    "NEW.status<>'draft' AND "
    f"(CASE NEW.status WHEN 'completed' THEN NEW.dose_mg ELSE 0 END) IS NOT {_EFFECTIVE}"
)
_EVENT_MISMATCH = (
    "NEW.consumption_event_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM inventory_event"
    " WHERE id=NEW.consumption_event_id AND bag_id=NEW.bag_id AND event_type='consumption')"
)
_ARM_MISMATCH = (
    "NEW.experiment_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM brew_experiment e"
    " WHERE e.id=NEW.experiment_id AND e.coffee_id=NEW.coffee_id AND"
    " (e.baseline_version_id IS NEW.recipe_version_id OR EXISTS (SELECT 1 FROM"
    " experiment_variant v WHERE v.experiment_id=e.id AND v.recipe_version_id IS NEW.recipe_version_id)))"
)
_PREFERRED_MISMATCH = (
    "(NEW.recipe_version_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM recipe_version"
    " WHERE id=NEW.recipe_version_id AND recipe_id=NEW.recipe_id))"
    " OR EXISTS (SELECT 1 FROM recipe WHERE id=NEW.recipe_id"
    " AND coffee_id IS NOT NULL AND coffee_id<>NEW.coffee_id)"
)


def _trigger(name: str, timing: str, when: str, token: str) -> str:
    return f"CREATE TRIGGER {name} {timing}\nWHEN {when}\nBEGIN\n SELECT RAISE(ABORT, '{token}');\nEND"


TRIGGERS = {
    "trg_recipe_version_immutable": _trigger(
        "trg_recipe_version_immutable", "BEFORE UPDATE ON recipe_version", "1",
        "brew_recipe_version_immutable",
    ),
    "trg_recipe_step_immutable": _trigger(
        "trg_recipe_step_immutable", "BEFORE UPDATE ON recipe_step", "1",
        "brew_recipe_step_immutable",
    ),
    "trg_coffee_preferred_recipe_insert": _trigger(
        "trg_coffee_preferred_recipe_insert", "BEFORE INSERT ON coffee_preferred_recipe",
        _PREFERRED_MISMATCH, "brew_preferred_recipe_mismatch",
    ),
    "trg_coffee_preferred_recipe_update": _trigger(
        "trg_coffee_preferred_recipe_update", "BEFORE UPDATE ON coffee_preferred_recipe",
        _PREFERRED_MISMATCH, "brew_preferred_recipe_mismatch",
    ),
    "trg_brew_session_bag_insert": _trigger(
        "trg_brew_session_bag_insert", "BEFORE INSERT ON brew_session",
        "NOT EXISTS (SELECT 1 FROM coffee_bag WHERE id=NEW.bag_id AND coffee_id=NEW.coffee_id)",
        "brew_session_bag_mismatch",
    ),
    "trg_brew_session_bag_update": _trigger(
        "trg_brew_session_bag_update", "BEFORE UPDATE OF bag_id, coffee_id ON brew_session",
        "NOT EXISTS (SELECT 1 FROM coffee_bag WHERE id=NEW.bag_id AND coffee_id=NEW.coffee_id)",
        "brew_session_bag_mismatch",
    ),
    "trg_brew_session_arm_insert": _trigger(
        "trg_brew_session_arm_insert", "BEFORE INSERT ON brew_session", _ARM_MISMATCH,
        "brew_session_experiment_arm",
    ),
    "trg_brew_session_arm_update": _trigger(
        "trg_brew_session_arm_update",
        "BEFORE UPDATE OF experiment_id, recipe_version_id, coffee_id ON brew_session",
        _ARM_MISMATCH, "brew_session_experiment_arm",
    ),
    "trg_brew_session_locked": _trigger(
        "trg_brew_session_locked", "BEFORE UPDATE ON brew_session",
        f"OLD.status<>'draft' AND ({_LOCKED_CHANGED})", "brew_session_locked",
    ),
    "trg_brew_session_status": _trigger(
        "trg_brew_session_status", "BEFORE UPDATE OF status ON brew_session",
        "NEW.status IS NOT OLD.status AND NOT ((OLD.status='draft' AND NEW.status='completed')"
        " OR (OLD.status='completed' AND NEW.status='voided'))",
        "brew_session_status_transition",
    ),
    "trg_brew_session_event_insert": _trigger(
        "trg_brew_session_event_insert", "BEFORE INSERT ON brew_session", _EVENT_MISMATCH,
        "brew_session_event_mismatch",
    ),
    "trg_brew_session_event_update": _trigger(
        "trg_brew_session_event_update", "BEFORE UPDATE OF consumption_event_id ON brew_session",
        "(OLD.consumption_event_id IS NOT NULL AND NEW.consumption_event_id IS NOT"
        f" OLD.consumption_event_id) OR ({_EVENT_MISMATCH})",
        "brew_session_event_mismatch",
    ),
    "trg_brew_session_ledger_insert": _trigger(
        "trg_brew_session_ledger_insert", "AFTER INSERT ON brew_session", _LEDGER_MISMATCH,
        "brew_session_ledger_mismatch",
    ),
    "trg_brew_session_ledger_update": _trigger(
        "trg_brew_session_ledger_update", "AFTER UPDATE ON brew_session", _LEDGER_MISMATCH,
        "brew_session_ledger_mismatch",
    ),
    "trg_brew_session_undeletable": _trigger(
        "trg_brew_session_undeletable", "BEFORE DELETE ON brew_session",
        "OLD.status<>'draft'", "brew_session_undeletable",
    ),
    "trg_brew_review_completed": _trigger(
        "trg_brew_review_completed", "BEFORE INSERT ON brew_review",
        "(SELECT status FROM brew_session WHERE id=NEW.session_id) IS NOT 'completed'",
        "brew_review_requires_completed",
    ),
}


def upgrade() -> None:
    for statement in DDL:
        op.execute(statement)
    for sql in TRIGGERS.values():
        op.execute(sql)


def downgrade() -> None:
    for name in TRIGGERS:
        op.execute(f"DROP TRIGGER IF EXISTS {name}")
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE {table}")
