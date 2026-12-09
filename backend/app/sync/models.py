"""Synchronization, historical observations and import provenance (Phase 7C, ADR-12).

Tables
- ``sync_workspace_state``: one row per workspace: the last server revision handed out,
  the compaction floor and the cursor epoch. Its row lock orders every change-producing
  transaction of a workspace (docs/sync.md §3).
- ``sync_change``: a *compacted* change log: one row per synchronised entity holding the
  revision of its latest change and a tombstone flag. Written only by database triggers
  on the tracked tables, in the same transaction as the domain change.
- ``sync_device``: device identities seen by the sync API (client-generated UUID, unique
  per workspace) and the highest revision each acknowledged.
- ``sync_operation``: durable outcome of every mobile operation, keyed by
  ``(workspace_id, op_id)``; written in the same transaction as the operation's effect.
- ``brew_observation``: a brew that is NOT a completed inventory transaction: imported
  history, a mobile brew whose stock deduction could not be accepted, or a mobile brew
  without a tracked bag. It has no inventory event by construction.
- ``brew_template_run``: immutable adaptive-recipe template snapshot (template id, engine
  version, inputs, calculated parameters) of a brew session or observation.
- ``recipe_favorite``: favourite adaptive recipe template or BeanLog recipe.
- ``import_batch`` / ``import_source_record``: provenance of committed historical imports.

The Alembic revisions (SQLite ``c4f1a2b9d3e7``, PostgreSQL ``8c2d5e7f1a30``) must carry
exactly the same constraint, index and trigger names.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.clock import utcnow
from app.db.base import Base
from app.db.ownership import HasPublicId, WorkspaceOwned
from app.db.types import IdInteger, PublicId, UTCDateTime

ENTITY_TYPES = (
    "roaster", "coffee", "bag", "equipment", "recipe", "recipe_version", "brew",
    "brew_observation", "recipe_favorite",
)
OUTCOMES = ("applied", "recorded_with_conflict", "conflict", "rejected")
OBSERVATION_ORIGINS = ("import", "mobile")
STOCK_STATUSES = ("historical", "not_tracked", "pending", "resolved_deducted", "resolved_no_deduction")
SOURCE_SYSTEMS = ("brewbench",)
SOURCE_KINDS = ("bean", "brew", "favorite")

MAX_DOSE_MG = 2_000_000
MAX_WATER_MG = 50_000_000
MAX_TIME_S = 172_800
MAX_RATIO_MILLI = 100_000  # 1:100
MAX_CLICKS = 1_000
MAX_TEXT = 4_000
MAX_JSON = 32_000
UNBOUNDED_REV = 2**62


def _in(col: str, values: tuple[str, ...], nullable: bool = False) -> str:
    listed = ",".join(f"'{v}'" for v in values)
    return f"{col} IS NULL OR {col} IN ({listed})" if nullable else f"{col} IN ({listed})"


def _range(col: str, low: int, high: int) -> str:
    return f"{col} IS NULL OR ({col} BETWEEN {low} AND {high})"


def _len(col: str, high: int) -> str:
    return f"{col} IS NULL OR length({col}) BETWEEN 1 AND {high}"


def _workspace_fk() -> Mapped[int]:
    return mapped_column(ForeignKey("workspace.id", ondelete="RESTRICT"), nullable=False, index=True, sort_order=1000)


class SyncWorkspaceState(WorkspaceOwned, Base):
    __tablename__ = "sync_workspace_state"
    __table_args__ = (
        CheckConstraint("last_rev >= 0", name="last_rev_range"),
        CheckConstraint("floor_rev >= 0 AND floor_rev <= last_rev", name="floor_rev_range"),
        CheckConstraint("length(epoch) BETWEEN 8 AND 64", name="epoch_length"),
    )

    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspace.id", ondelete="RESTRICT"), primary_key=True, autoincrement=False
    )
    last_rev: Mapped[int] = mapped_column(IdInteger, nullable=False, default=0)
    floor_rev: Mapped[int] = mapped_column(IdInteger, nullable=False, default=0)
    epoch: Mapped[str] = mapped_column(String, nullable=False)


class SyncChange(WorkspaceOwned, Base):
    __tablename__ = "sync_change"
    __table_args__ = (
        UniqueConstraint("workspace_id", "rev", name="uq_sync_change_workspace_rev"),
        CheckConstraint(_in("entity_type", ENTITY_TYPES), name="entity_type_values"),
        CheckConstraint("rev >= 1", name="rev_range"),
        CheckConstraint("deleted IN (0,1)", name="deleted_flag"),
    )

    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspace.id", ondelete="RESTRICT"), primary_key=True, autoincrement=False
    )
    entity_type: Mapped[str] = mapped_column(String, primary_key=True)
    entity_public_id: Mapped[str] = mapped_column(PublicId(), primary_key=True)
    rev: Mapped[int] = mapped_column(IdInteger, nullable=False)
    deleted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    changed_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class SyncDevice(WorkspaceOwned, Base):
    __tablename__ = "sync_device"
    __table_args__ = (
        UniqueConstraint("workspace_id", "device_id", name="uq_sync_device_workspace_device"),
        CheckConstraint("length(device_id) = 36", name="device_id_length"),
        CheckConstraint(_len("label", 80), name="label_length"),
        CheckConstraint("last_ack_rev >= 0", name="last_ack_rev_range"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    workspace_id: Mapped[int] = _workspace_fk()
    device_id: Mapped[str] = mapped_column(String(36), nullable=False)
    label: Mapped[Optional[str]] = mapped_column(String)
    last_ack_rev: Mapped[int] = mapped_column(IdInteger, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


class SyncOperation(WorkspaceOwned, Base):
    """Durable result of one operation. Only final outcomes are stored: a retryable
    answer (missing dependency, database busy) leaves no row so the retry re-runs."""

    __tablename__ = "sync_operation"
    __table_args__ = (
        CheckConstraint("length(op_id) = 36", name="op_id_length"),
        CheckConstraint("length(request_hash) = 64", name="request_hash_length"),
        CheckConstraint(_in("outcome", OUTCOMES), name="outcome_values"),
        CheckConstraint(f"length(result_json) BETWEEN 2 AND {MAX_JSON * 2}", name="result_json_length"),
    )

    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspace.id", ondelete="RESTRICT"), primary_key=True, autoincrement=False
    )
    op_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_ref: Mapped[Optional[int]] = mapped_column(
        ForeignKey("sync_device.id", ondelete="RESTRICT"), index=True
    )
    op_type: Mapped[str] = mapped_column(String, nullable=False)
    request_hash: Mapped[str] = mapped_column(String, nullable=False)
    outcome: Mapped[str] = mapped_column(String, nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


class ImportBatch(WorkspaceOwned, HasPublicId, Base):
    __tablename__ = "import_batch"
    __table_args__ = (
        CheckConstraint(_in("source_system", SOURCE_SYSTEMS), name="source_system_values"),
        CheckConstraint("length(source_sha256) = 64", name="source_sha256_length"),
        CheckConstraint(_len("source_app", 80), name="source_app_length"),
        CheckConstraint(f"length(report_json) BETWEEN 2 AND {MAX_JSON * 8}", name="report_json_length"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    workspace_id: Mapped[int] = _workspace_fk()
    source_system: Mapped[str] = mapped_column(String, nullable=False)
    source_app: Mapped[Optional[str]] = mapped_column(String)
    source_exported_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    source_sha256: Mapped[str] = mapped_column(String, nullable=False)
    report_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


class ImportSourceRecord(WorkspaceOwned, Base):
    """Original source values of every imported record; the key makes re-imports
    idempotent: ``(workspace, source_system, source_kind, source_id)``."""

    __tablename__ = "import_source_record"
    __table_args__ = (
        CheckConstraint(_in("source_system", SOURCE_SYSTEMS), name="source_system_values"),
        CheckConstraint(_in("source_kind", SOURCE_KINDS), name="source_kind_values"),
        CheckConstraint("length(source_id) BETWEEN 1 AND 64", name="source_id_length"),
        CheckConstraint(_in("entity_type", ENTITY_TYPES), name="entity_type_values"),
        CheckConstraint("length(source_hash) = 64", name="source_hash_length"),
        CheckConstraint(f"length(source_values) BETWEEN 2 AND {MAX_JSON}", name="source_values_length"),
        Index("ix_import_source_record_entity", "workspace_id", "entity_type", "entity_public_id"),
    )

    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspace.id", ondelete="RESTRICT"), primary_key=True, autoincrement=False
    )
    source_system: Mapped[str] = mapped_column(String, primary_key=True)
    source_kind: Mapped[str] = mapped_column(String, primary_key=True)
    source_id: Mapped[str] = mapped_column(String, primary_key=True)
    entity_type: Mapped[str] = mapped_column(String, nullable=False)
    entity_public_id: Mapped[str] = mapped_column(PublicId(), nullable=False)
    batch_id: Mapped[int] = mapped_column(
        ForeignKey("import_batch.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_values: Mapped[str] = mapped_column(Text, nullable=False)
    source_hash: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


class BrewObservation(WorkspaceOwned, HasPublicId, Base):
    """A recorded brew without an inventory transaction of its own.

    ``historical``: imported (``origin='import'``), never deducts, immutable.
    ``not_tracked``: a mobile brew with no bag named; nothing to deduct.
    ``pending``: a mobile brew whose requested deduction was refused (insufficient stock,
    finished or cancelled bag); awaiting an explicit user decision.
    ``resolved_deducted``: the user chose a bag; a normal completed brew session
    (``resolved_session_id``) now carries the deduction.
    ``resolved_no_deduction``: the user recorded it without deduction (reason kept).
    """

    __tablename__ = "brew_observation"
    __table_args__ = (
        CheckConstraint(_in("origin", OBSERVATION_ORIGINS), name="origin_values"),
        CheckConstraint(_in("stock_status", STOCK_STATUSES), name="stock_status_values"),
        CheckConstraint(
            "(origin = 'import') = (stock_status = 'historical')", name="origin_stock_status"
        ),
        CheckConstraint(
            "(stock_status = 'resolved_deducted') = (resolved_session_id IS NOT NULL)",
            name="resolved_session_link",
        ),
        CheckConstraint(
            "(stock_status IN ('pending','resolved_deducted','resolved_no_deduction')) = (stock_conflict IS NOT NULL)",
            name="stock_conflict_recorded",
        ),
        CheckConstraint(
            "(stock_status = 'resolved_no_deduction') = (resolution_reason IS NOT NULL)",
            name="resolution_reason_required",
        ),
        CheckConstraint(
            "(stock_status IN ('resolved_deducted','resolved_no_deduction')) = (resolved_at IS NOT NULL)",
            name="resolved_at_status",
        ),
        CheckConstraint("(origin = 'import') = (import_batch_id IS NOT NULL)", name="import_batch_link"),
        CheckConstraint("origin = 'import' OR rating_5 IS NULL", name="rating_5_import_only"),
        CheckConstraint(
            "stock_conflict IS NULL OR stock_conflict IN ('insufficient_stock','bag_finished','bag_cancelled')",
            name="stock_conflict_values",
        ),
        CheckConstraint("stock_status NOT IN ('pending','resolved_deducted','resolved_no_deduction') OR bag_id IS NOT NULL",
                        name="conflict_bag_required"),
        CheckConstraint("coffee_id IS NOT NULL OR coffee_name IS NOT NULL", name="coffee_named"),
        CheckConstraint(_range("dose_mg", 1, MAX_DOSE_MG), name="dose_mg_range"),
        CheckConstraint(_range("water_mg", 1, MAX_WATER_MG), name="water_mg_range"),
        CheckConstraint(_range("ratio_milli", 1, MAX_RATIO_MILLI), name="ratio_milli_range"),
        CheckConstraint(_range("water_temp_c", 0, 100), name="water_temp_c_range"),
        CheckConstraint(_range("brew_time_s", 1, MAX_TIME_S), name="brew_time_s_range"),
        CheckConstraint(_range("grind_clicks", 0, MAX_CLICKS), name="grind_clicks_range"),
        CheckConstraint(_range("rating_5", 1, 5), name="rating_5_range"),
        CheckConstraint(_range("enjoyment", 1, 10), name="enjoyment_range"),
        CheckConstraint("grinder_id IS NULL OR grinder_name IS NOT NULL", name="grinder_snapshot"),
        CheckConstraint(_len("coffee_name", 200), name="coffee_name_length"),
        CheckConstraint(_len("template_id", 64), name="template_id_length"),
        CheckConstraint(_len("template_name", 200), name="template_name_length"),
        CheckConstraint(_len("grind_setting", 200), name="grind_setting_length"),
        CheckConstraint(_len("note", MAX_TEXT), name="note_length"),
        CheckConstraint(_len("resolution_reason", 500), name="resolution_reason_length"),
        CheckConstraint(f"length(tags) BETWEEN 2 AND {MAX_TEXT}", name="tags_length"),
        CheckConstraint(_in("method", ("pour_over", "immersion", "aeropress", "espresso", "cold_brew", "other"), nullable=True),
                        name="method_values"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    workspace_id: Mapped[int] = _workspace_fk()
    origin: Mapped[str] = mapped_column(String, nullable=False)
    stock_status: Mapped[str] = mapped_column(String, nullable=False)
    coffee_id: Mapped[Optional[int]] = mapped_column(ForeignKey("coffee.id", ondelete="RESTRICT"), index=True)
    coffee_name: Mapped[Optional[str]] = mapped_column(String)
    bag_id: Mapped[Optional[int]] = mapped_column(ForeignKey("coffee_bag.id", ondelete="RESTRICT"), index=True)
    recipe_version_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("recipe_version.id", ondelete="RESTRICT"), index=True
    )
    template_id: Mapped[Optional[str]] = mapped_column(String)
    template_name: Mapped[Optional[str]] = mapped_column(String)
    method: Mapped[Optional[str]] = mapped_column(String)
    dose_mg: Mapped[Optional[int]] = mapped_column(Integer)
    water_mg: Mapped[Optional[int]] = mapped_column(Integer)
    ratio_milli: Mapped[Optional[int]] = mapped_column(Integer)
    water_temp_c: Mapped[Optional[int]] = mapped_column(Integer)
    brew_time_s: Mapped[Optional[int]] = mapped_column(Integer)
    grind_clicks: Mapped[Optional[int]] = mapped_column(Integer)
    grind_setting: Mapped[Optional[str]] = mapped_column(String)
    grinder_id: Mapped[Optional[int]] = mapped_column(ForeignKey("equipment.id", ondelete="RESTRICT"), index=True)
    grinder_name: Mapped[Optional[str]] = mapped_column(String)
    brewed_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    rating_5: Mapped[Optional[int]] = mapped_column(Integer)
    enjoyment: Mapped[Optional[int]] = mapped_column(Integer)
    tags: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    note: Mapped[Optional[str]] = mapped_column(Text)
    stock_conflict: Mapped[Optional[str]] = mapped_column(String)
    resolved_session_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("brew_session.id", ondelete="RESTRICT"), unique=True
    )
    resolution_reason: Mapped[Optional[str]] = mapped_column(Text)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    import_batch_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("import_batch.id", ondelete="RESTRICT"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow)


class BrewTemplateRun(WorkspaceOwned, Base):
    """Immutable adaptive-recipe snapshot of exactly one brew (session or observation)."""

    __tablename__ = "brew_template_run"
    __table_args__ = (
        CheckConstraint("(session_id IS NULL) <> (observation_id IS NULL)", name="one_brew"),
        CheckConstraint("length(template_id) BETWEEN 1 AND 64", name="template_id_length"),
        CheckConstraint("engine_version BETWEEN 1 AND 1000000", name="engine_version_range"),
        CheckConstraint(f"length(inputs_json) BETWEEN 2 AND {MAX_JSON}", name="inputs_json_length"),
        CheckConstraint(f"calculated_json IS NULL OR length(calculated_json) BETWEEN 2 AND {MAX_JSON}",
                        name="calculated_json_length"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    workspace_id: Mapped[int] = _workspace_fk()
    session_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("brew_session.id", ondelete="RESTRICT"), unique=True
    )
    observation_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("brew_observation.id", ondelete="RESTRICT"), unique=True
    )
    template_id: Mapped[str] = mapped_column(String, nullable=False)
    engine_version: Mapped[int] = mapped_column(Integer, nullable=False)
    inputs_json: Mapped[str] = mapped_column(Text, nullable=False)
    calculated_json: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


class RecipeFavorite(WorkspaceOwned, HasPublicId, Base):
    """A favourite adaptive template (``template_id``) or BeanLog recipe (``recipe_id``).
    The row's existence is the favourite; unfavouriting deletes it (a tombstone syncs)."""

    __tablename__ = "recipe_favorite"
    __table_args__ = (
        CheckConstraint("(template_id IS NULL) <> (recipe_id IS NULL)", name="one_target"),
        CheckConstraint(_len("template_id", 64), name="template_id_length"),
        UniqueConstraint("workspace_id", "template_id", name="uq_recipe_favorite_template"),
        UniqueConstraint("workspace_id", "recipe_id", name="uq_recipe_favorite_recipe"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    workspace_id: Mapped[int] = _workspace_fk()
    template_id: Mapped[Optional[str]] = mapped_column(String)
    recipe_id: Mapped[Optional[int]] = mapped_column(ForeignKey("recipe.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
