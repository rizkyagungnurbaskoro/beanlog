"""Brewing Lab tables (Phase 4, ADR-7).

Units: coffee and water are integer milligrams (water is weighed, 1 g = 1 mL is
never assumed), temperature whole degrees Celsius 0..100, times integer seconds.
Ratios are derived from dose and water, never stored.

Identity vs history: ``recipe`` is a mutable shell (name, description, archive);
``recipe_version`` and ``recipe_step`` rows are immutable (triggers) and carry an
equipment-name snapshot. A ``brew_session`` stores its own planned and actual
parameter snapshot, so neither recipe edits nor equipment edits rewrite history.

Inventory: a completed session owns exactly one consumption event
(``consumption_event_id`` UNIQUE) and its dose always equals that event's
effective quantity (original + corrections), enforced by triggers that live only
in the Alembic revision. The Alembic revision must carry exactly the same
constraint, index and trigger names.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.clock import utcnow
from app.db.base import Base
from app.db.ownership import HasPublicId, WorkspaceOwned
from app.db.types import IdInteger, UTCDateTime
from app.library.models import _flag, _int_range, _not_blank

EQUIPMENT_CATEGORIES = ("brewer", "grinder", "filter", "scale", "kettle", "other")
METHODS = ("pour_over", "immersion", "aeropress", "espresso", "cold_brew", "other")
RECIPE_ORIGINS = ("original", "duplicate", "variation", "recommendation")
STEP_KINDS = ("bloom", "pour", "stir", "swirl", "wait", "press", "drawdown", "other")
OBJECTIVES = (
    "sweetness",
    "clarity",
    "floral",
    "acidity",
    "body",
    "less_bitterness",
    "less_astringency",
    "tasting_note",
    "custom",
)
SESSION_STATUSES = ("draft", "completed", "voided")
EXPERIMENT_STATUSES = ("active", "concluded")
OBJECTIVE_RESULTS = ("yes", "partly", "no")

MAX_DOSE_MG = 2_000_000  # 2 kg (batch cold brew)
MAX_WATER_MG = 50_000_000  # 50 kg
MAX_TIME_S = 172_800  # 48 h
MAX_STEPS = 30
INTENSITY_MAX = 5  # sensory intensity 0 (not perceived) .. 5 (very intense)


def _in(col: str, values: tuple[str, ...], nullable: bool = False) -> str:
    listed = ",".join(f"'{v}'" for v in values)
    expr = f"{col} IN ({listed})"
    return f"{col} IS NULL OR {expr}" if nullable else expr


def _opt_text(col: str) -> str:
    return f"{col} IS NULL OR ({_not_blank(col)})"


def _req_int(col: str, low: int, high: int) -> str:
    return f"typeof({col})='integer' AND {col} BETWEEN {low} AND {high}"


class Equipment(WorkspaceOwned, HasPublicId, Base):
    __tablename__ = "equipment"
    __table_args__ = (
        CheckConstraint(_in("category", EQUIPMENT_CATEGORIES), name="category_values"),
        CheckConstraint(_not_blank("name"), name="name_not_blank"),
        CheckConstraint(
            "category='grinder' OR (setting_convention IS NULL AND calibration_notes IS NULL)",
            name="grinder_fields",
        ),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    category: Mapped[str] = mapped_column(String, nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    brand: Mapped[Optional[str]] = mapped_column(String)
    model: Mapped[Optional[str]] = mapped_column(String)
    setting_convention: Mapped[Optional[str]] = mapped_column(Text)
    calibration_notes: Mapped[Optional[str]] = mapped_column(Text)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    archived_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class Recipe(WorkspaceOwned, HasPublicId, Base):
    __tablename__ = "recipe"
    __table_args__ = (
        CheckConstraint(_not_blank("name"), name="name_not_blank"),
        CheckConstraint(_in("method", METHODS), name="method_values"),
        CheckConstraint(_in("origin", RECIPE_ORIGINS), name="origin_values"),
        CheckConstraint(
            "(origin IN ('duplicate','variation')) = (parent_recipe_id IS NOT NULL)",
            name="parent_link",
        ),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    method: Mapped[str] = mapped_column(String, nullable=False)
    coffee_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("coffee.id", ondelete="RESTRICT"), index=True
    )
    origin: Mapped[str] = mapped_column(String, nullable=False)
    parent_recipe_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("recipe.id", ondelete="RESTRICT"), index=True
    )
    description: Mapped[Optional[str]] = mapped_column(Text)
    archived_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class RecipeVersion(WorkspaceOwned, HasPublicId, Base):
    """Immutable parameter set. A new edit is a new row with the next number."""

    __tablename__ = "recipe_version"
    __table_args__ = (
        UniqueConstraint("recipe_id", "version_number", name="uq_recipe_version_number"),
        CheckConstraint(_req_int("version_number", 1, 100_000), name="version_number_range"),
        CheckConstraint(_req_int("dose_mg", 1, MAX_DOSE_MG), name="dose_mg_range"),
        CheckConstraint(_req_int("water_mg", 1, MAX_WATER_MG), name="water_mg_range"),
        CheckConstraint(_int_range("water_temp_c", 0, 100), name="water_temp_c_range"),
        CheckConstraint(_int_range("target_time_s", 1, MAX_TIME_S), name="target_time_s_range"),
        CheckConstraint(_opt_text("grind_setting"), name="grind_setting_not_blank"),
        CheckConstraint("brewer_id IS NULL OR brewer_name IS NOT NULL", name="brewer_snapshot"),
        CheckConstraint("grinder_id IS NULL OR grinder_name IS NOT NULL", name="grinder_snapshot"),
        CheckConstraint("filter_id IS NULL OR filter_name IS NOT NULL", name="filter_snapshot"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    recipe_id: Mapped[int] = mapped_column(
        ForeignKey("recipe.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    dose_mg: Mapped[int] = mapped_column(Integer, nullable=False)
    water_mg: Mapped[int] = mapped_column(Integer, nullable=False)
    water_temp_c: Mapped[Optional[int]] = mapped_column(Integer)
    grind_setting: Mapped[Optional[str]] = mapped_column(String)
    target_time_s: Mapped[Optional[int]] = mapped_column(Integer)
    brewer_id: Mapped[Optional[int]] = mapped_column(ForeignKey("equipment.id", ondelete="RESTRICT"))
    grinder_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("equipment.id", ondelete="RESTRICT")
    )
    filter_id: Mapped[Optional[int]] = mapped_column(ForeignKey("equipment.id", ondelete="RESTRICT"))
    brewer_name: Mapped[Optional[str]] = mapped_column(String)
    grinder_name: Mapped[Optional[str]] = mapped_column(String)
    filter_name: Mapped[Optional[str]] = mapped_column(String)
    water_note: Mapped[Optional[str]] = mapped_column(Text)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    change_note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


class RecipeStep(WorkspaceOwned, Base):
    __tablename__ = "recipe_step"
    __table_args__ = (
        UniqueConstraint("recipe_version_id", "position", name="uq_recipe_step_position"),
        CheckConstraint(_req_int("position", 0, MAX_STEPS - 1), name="position_range"),
        CheckConstraint(_in("kind", STEP_KINDS), name="kind_values"),
        CheckConstraint(_int_range("start_s", 0, MAX_TIME_S), name="start_s_range"),
        CheckConstraint(_int_range("water_target_mg", 1, MAX_WATER_MG), name="water_target_range"),
        CheckConstraint(_opt_text("instruction"), name="instruction_not_blank"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    recipe_version_id: Mapped[int] = mapped_column(
        ForeignKey("recipe_version.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    start_s: Mapped[Optional[int]] = mapped_column(Integer)
    water_target_mg: Mapped[Optional[int]] = mapped_column(Integer)
    instruction: Mapped[Optional[str]] = mapped_column(Text)


class CoffeePreferredRecipe(WorkspaceOwned, Base):
    """At most one preferred recipe (optionally a pinned version) per coffee."""

    __tablename__ = "coffee_preferred_recipe"

    coffee_id: Mapped[int] = mapped_column(
        ForeignKey("coffee.id", ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    recipe_id: Mapped[int] = mapped_column(
        ForeignKey("recipe.id", ondelete="CASCADE"), nullable=False, index=True
    )
    recipe_version_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("recipe_version.id", ondelete="CASCADE"), index=True
    )
    set_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


class BrewExperiment(WorkspaceOwned, HasPublicId, Base):
    __tablename__ = "brew_experiment"
    __table_args__ = (
        CheckConstraint(_not_blank("title"), name="title_not_blank"),
        CheckConstraint(_in("objective", OBJECTIVES), name="objective_values"),
        CheckConstraint(
            "(objective IN ('tasting_note','custom')) = (objective_text IS NOT NULL)",
            name="objective_text_required",
        ),
        CheckConstraint(_opt_text("objective_text"), name="objective_text_not_blank"),
        CheckConstraint(_in("status", EXPERIMENT_STATUSES), name="status_values"),
        CheckConstraint(
            "(status='concluded') = (concluded_at IS NOT NULL)", name="concluded_at_status"
        ),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    coffee_id: Mapped[int] = mapped_column(
        ForeignKey("coffee.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String, nullable=False)
    objective: Mapped[str] = mapped_column(String, nullable=False)
    objective_text: Mapped[Optional[str]] = mapped_column(String)
    hypothesis: Mapped[Optional[str]] = mapped_column(Text)
    baseline_version_id: Mapped[int] = mapped_column(
        ForeignKey("recipe_version.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String, nullable=False, default="active")
    conclusion: Mapped[Optional[str]] = mapped_column(Text)
    preferred_version_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("recipe_version.id", ondelete="RESTRICT")
    )
    concluded_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class ExperimentVariant(WorkspaceOwned, Base):
    __tablename__ = "experiment_variant"
    __table_args__ = (
        UniqueConstraint("experiment_id", "recipe_version_id", name="uq_experiment_variant_version"),
        CheckConstraint(_not_blank("label"), name="label_not_blank"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    experiment_id: Mapped[int] = mapped_column(
        ForeignKey("brew_experiment.id", ondelete="CASCADE"), nullable=False
    )
    recipe_version_id: Mapped[int] = mapped_column(
        ForeignKey("recipe_version.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    label: Mapped[str] = mapped_column(String, nullable=False)
    hypothesis: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


class BrewSession(WorkspaceOwned, HasPublicId, Base):
    __tablename__ = "brew_session"
    __table_args__ = (
        CheckConstraint(_in("status", SESSION_STATUSES), name="status_values"),
        CheckConstraint(_in("method", METHODS), name="method_values"),
        CheckConstraint(
            "(status='draft') = (consumption_event_id IS NULL)", name="event_status_link"
        ),
        CheckConstraint("(status='draft') = (completed_at IS NULL)", name="completed_at_status"),
        CheckConstraint("(status='voided') = (voided_at IS NOT NULL)", name="voided_at_status"),
        CheckConstraint("status='draft' OR dose_mg IS NOT NULL", name="dose_required"),
        CheckConstraint(_int_range("planned_dose_mg", 1, MAX_DOSE_MG), name="planned_dose_range"),
        CheckConstraint(_int_range("planned_water_mg", 1, MAX_WATER_MG), name="planned_water_range"),
        CheckConstraint(_int_range("planned_temp_c", 0, 100), name="planned_temp_range"),
        CheckConstraint(_int_range("planned_time_s", 1, MAX_TIME_S), name="planned_time_range"),
        CheckConstraint(_int_range("dose_mg", 1, MAX_DOSE_MG), name="dose_mg_range"),
        CheckConstraint(_int_range("water_mg", 1, MAX_WATER_MG), name="water_mg_range"),
        CheckConstraint(_int_range("water_temp_c", 0, 100), name="water_temp_c_range"),
        CheckConstraint(_int_range("brew_time_s", 1, MAX_TIME_S), name="brew_time_s_range"),
        CheckConstraint(_opt_text("grind_setting"), name="grind_setting_not_blank"),
        CheckConstraint(_opt_text("planned_grind_setting"), name="planned_grind_not_blank"),
        CheckConstraint(_in("objective", OBJECTIVES, nullable=True), name="objective_values"),
        CheckConstraint(
            "objective IS NULL OR (objective IN ('tasting_note','custom')) = "
            "(objective_text IS NOT NULL)",
            name="objective_text_required",
        ),
        CheckConstraint("brewer_id IS NULL OR brewer_name IS NOT NULL", name="brewer_snapshot"),
        CheckConstraint("grinder_id IS NULL OR grinder_name IS NOT NULL", name="grinder_snapshot"),
        CheckConstraint("filter_id IS NULL OR filter_name IS NOT NULL", name="filter_snapshot"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    coffee_id: Mapped[int] = mapped_column(
        ForeignKey("coffee.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    bag_id: Mapped[int] = mapped_column(
        ForeignKey("coffee_bag.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    recipe_version_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("recipe_version.id", ondelete="RESTRICT"), index=True
    )
    experiment_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("brew_experiment.id", ondelete="RESTRICT"), index=True
    )
    status: Mapped[str] = mapped_column(String, nullable=False, default="draft")
    method: Mapped[str] = mapped_column(String, nullable=False)
    objective: Mapped[Optional[str]] = mapped_column(String)
    objective_text: Mapped[Optional[str]] = mapped_column(String)
    planned_dose_mg: Mapped[Optional[int]] = mapped_column(Integer)
    planned_water_mg: Mapped[Optional[int]] = mapped_column(Integer)
    planned_temp_c: Mapped[Optional[int]] = mapped_column(Integer)
    planned_grind_setting: Mapped[Optional[str]] = mapped_column(String)
    planned_time_s: Mapped[Optional[int]] = mapped_column(Integer)
    dose_mg: Mapped[Optional[int]] = mapped_column(Integer)
    water_mg: Mapped[Optional[int]] = mapped_column(Integer)
    water_temp_c: Mapped[Optional[int]] = mapped_column(Integer)
    grind_setting: Mapped[Optional[str]] = mapped_column(String)
    brew_time_s: Mapped[Optional[int]] = mapped_column(Integer)
    brewer_id: Mapped[Optional[int]] = mapped_column(ForeignKey("equipment.id", ondelete="RESTRICT"))
    grinder_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("equipment.id", ondelete="RESTRICT")
    )
    filter_id: Mapped[Optional[int]] = mapped_column(ForeignKey("equipment.id", ondelete="RESTRICT"))
    brewer_name: Mapped[Optional[str]] = mapped_column(String)
    grinder_name: Mapped[Optional[str]] = mapped_column(String)
    filter_name: Mapped[Optional[str]] = mapped_column(String)
    water_note: Mapped[Optional[str]] = mapped_column(Text)
    observations: Mapped[Optional[str]] = mapped_column(Text)
    brewed_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    consumption_event_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("inventory_event.id"), unique=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    voided_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    void_reason: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class BrewReview(WorkspaceOwned, Base):
    """Personal post-brew review: intensities 0..5, enjoyment 1..10. Not a cupping score."""

    __tablename__ = "brew_review"
    __table_args__ = (
        *(
            CheckConstraint(_int_range(c, 0, INTENSITY_MAX), name=f"{c}_range")
            for c in ("aroma", "sweetness", "acidity", "body", "clarity", "bitterness", "astringency")
        ),
        CheckConstraint(_int_range("enjoyment", 1, 10), name="enjoyment_range"),
        CheckConstraint(_int_range("rating_5", 1, 5), name="rating_5_range"),
        CheckConstraint(
            "typeof(observed_notes)='text' AND json_valid(observed_notes) "
            "AND json_type(observed_notes)='array'",
            name="observed_notes_json",
        ),
        CheckConstraint(_in("objective_met", OBJECTIVE_RESULTS, nullable=True), name="objective_met_values"),
        CheckConstraint(f"would_repeat IS NULL OR ({_flag('would_repeat')})", name="would_repeat_flag"),
        CheckConstraint(
            "compared_to_session_id IS NULL OR compared_to_session_id <> session_id",
            name="compared_not_self",
        ),
    )

    session_id: Mapped[int] = mapped_column(
        ForeignKey("brew_session.id", ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    aroma: Mapped[Optional[int]] = mapped_column(Integer)
    sweetness: Mapped[Optional[int]] = mapped_column(Integer)
    acidity: Mapped[Optional[int]] = mapped_column(Integer)
    body: Mapped[Optional[int]] = mapped_column(Integer)
    clarity: Mapped[Optional[int]] = mapped_column(Integer)
    bitterness: Mapped[Optional[int]] = mapped_column(Integer)
    astringency: Mapped[Optional[int]] = mapped_column(Integer)
    enjoyment: Mapped[Optional[int]] = mapped_column(Integer)
    # Brew Bench's original 1-5 stars (mobile sync only; Phase 7E). A separate scale: never
    # converted to or from ``enjoyment`` and not writable through the desktop review API.
    rating_5: Mapped[Optional[int]] = mapped_column(Integer)
    observed_notes: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    objective_met: Mapped[Optional[str]] = mapped_column(String)
    would_repeat: Mapped[Optional[bool]] = mapped_column()
    next_time: Mapped[Optional[str]] = mapped_column(Text)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    compared_to_session_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("brew_session.id"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class BrewCorrectionGrant(WorkspaceOwned, Base):
    """Single-use permission for the brew service to correct a brew-owned consumption event.

    Written by ``sessions._correct``/``_void`` inside their write transaction just
    before the correction; a trigger refuses any correction of a brew-owned event
    without a grant, and another trigger consumes the grant as the correction is
    inserted. The session row is then updated and its ledger trigger re-checks that
    dose and effective consumption agree. Rows never outlive a transaction in normal
    operation (ADR-7, "Brew-owned corrections").
    """

    __tablename__ = "brew_correction_grant"

    event_id: Mapped[int] = mapped_column(
        ForeignKey("inventory_event.id"), primary_key=True, autoincrement=False
    )
