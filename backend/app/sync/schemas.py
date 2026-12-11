"""Sync contract v1: entity representations, feed, operations and results.

Every identifier in this contract is a public UUID (``id``, ``coffee_id`` ...); internal
integer keys never appear. Quantities are integer milligrams, times integer seconds,
timestamps RFC 3339 UTC. ``rev`` is the server revision of the entity's latest change
(the only value used for conflict detection; client clocks are informational).
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Annotated, Any, Literal, Optional, Union

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, field_validator

CONTRACT_VERSION = 1
UUID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"


def _lower(value: Any) -> Any:
    """UUIDs are compared in canonical lowercase form (Swift's ``uuidString`` is uppercase)."""
    return value.lower() if isinstance(value, str) else value


Uuid = Annotated[str, BeforeValidator(_lower), StringConstraints(pattern=UUID_PATTERN, min_length=36, max_length=36)]


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- entities ------------------------------------------------------------------------


class RoasterData(_Out):
    id: str
    rev: int
    name: str
    country: Optional[str]
    city: Optional[str]
    website: Optional[str]
    notes: Optional[str]
    is_favorite: bool
    archived_at: Optional[datetime]
    updated_at: datetime


class PreferredRecipeRef(_Out):
    recipe_id: str
    recipe_version_id: Optional[str]


class PhotoRef(_Out):
    id: str
    kind: str
    is_primary: bool
    position: int
    content_type: str
    width: int
    height: int
    sha256: str
    file_url: str = Field(description="Authenticated, workspace-checked download path.")


class CoffeeData(_Out):
    id: str
    rev: int
    roaster_id: Optional[str]
    name: str
    country: Optional[str]
    region: Optional[str]
    farm: Optional[str]
    producer: Optional[str]
    variety: Optional[str]
    process: Optional[str]
    roast_level: Optional[str]
    is_blend: bool
    personal_notes: Optional[str]
    enjoyment_rating: Optional[int]
    repurchase: Optional[str]
    is_favorite: bool
    default_rest_days: Optional[int]
    tasting_notes: list[str]
    preferred_recipe: Optional[PreferredRecipeRef]
    photos: list[PhotoRef]
    archived_at: Optional[datetime]
    updated_at: datetime


class BagData(_Out):
    id: str
    rev: int
    coffee_id: str
    status: Literal["active", "finished", "cancelled"]
    purchased_weight_mg: int
    remaining_mg: int = Field(description="Ledger balance at this revision; never written by clients.")
    purchased_on: Optional[date]
    roast_date: Optional[date]
    opened_on: Optional[date]
    rest_days: Optional[int]
    price_minor: Optional[int]
    currency: Optional[str]
    notes: Optional[str]
    finished_at: Optional[datetime]
    cancelled_at: Optional[datetime]
    updated_at: datetime


class EquipmentData(_Out):
    id: str
    rev: int
    category: str
    name: str
    brand: Optional[str]
    model: Optional[str]
    setting_convention: Optional[str]
    notes: Optional[str]
    archived_at: Optional[datetime]
    updated_at: datetime


class RecipeData(_Out):
    id: str
    rev: int
    name: str
    method: str
    coffee_id: Optional[str]
    origin: str
    parent_recipe_id: Optional[str]
    description: Optional[str]
    current_version_id: Optional[str]
    archived_at: Optional[datetime]
    updated_at: datetime


class StepData(_Out):
    position: int
    kind: str
    start_s: Optional[int]
    water_target_mg: Optional[int]
    instruction: Optional[str]


class RecipeVersionData(_Out):
    """Immutable: a version never changes after creation (new edits are new versions)."""

    id: str
    rev: int
    recipe_id: str
    version_number: int
    dose_mg: int
    water_mg: int
    water_temp_c: Optional[int]
    grind_setting: Optional[str]
    target_time_s: Optional[int]
    brewer_id: Optional[str]
    brewer_name: Optional[str]
    grinder_id: Optional[str]
    grinder_name: Optional[str]
    filter_id: Optional[str]
    filter_name: Optional[str]
    water_note: Optional[str]
    notes: Optional[str]
    change_note: Optional[str]
    steps: list[StepData]
    created_at: datetime


class TemplateRunData(_Out):
    template_id: str
    template_known: bool
    engine_version: int
    inputs: dict[str, Any]
    calculated: Optional[dict[str, Any]]


class QuickReview(_Out):
    enjoyment: Optional[int]
    rating_5: Optional[int] = Field(description="Brew Bench stars 1-5 (mobile sync); null = unrated. A separate scale from enjoyment.")
    observed_notes: list[str]
    notes: Optional[str]


class BrewData(_Out):
    """A brew session. ``completed`` brews own exactly one inventory deduction."""

    id: str
    rev: int
    status: Literal["draft", "completed", "voided"]
    coffee_id: str
    bag_id: str
    recipe_version_id: Optional[str]
    method: str
    dose_mg: Optional[int]
    water_mg: Optional[int]
    water_temp_c: Optional[int]
    grind_setting: Optional[str]
    brew_time_s: Optional[int]
    brewer_id: Optional[str]
    brewer_name: Optional[str]
    grinder_id: Optional[str]
    grinder_name: Optional[str]
    observations: Optional[str]
    brewed_at: datetime
    completed_at: Optional[datetime]
    voided_at: Optional[datetime]
    void_reason: Optional[str]
    review: Optional[QuickReview]
    template_run: Optional[TemplateRunData]
    updated_at: datetime


class SourceRef(_Out):
    system: str
    kind: str
    source_id: str
    batch_id: str


class BrewObservationData(_Out):
    """A recorded brew that is not (or not yet) an inventory transaction."""

    id: str
    rev: int
    origin: Literal["import", "mobile"]
    stock_status: Literal["historical", "not_tracked", "pending", "resolved_deducted", "resolved_no_deduction"]
    coffee_id: Optional[str]
    coffee_name: Optional[str]
    bag_id: Optional[str]
    recipe_version_id: Optional[str]
    template_id: Optional[str]
    template_name: Optional[str]
    template_known: Optional[bool]
    method: Optional[str]
    dose_mg: Optional[int]
    water_mg: Optional[int]
    ratio_milli: Optional[int]
    water_temp_c: Optional[int]
    brew_time_s: Optional[int]
    grind_clicks: Optional[int]
    grind_setting: Optional[str]
    grinder_id: Optional[str]
    grinder_name: Optional[str]
    brewed_at: datetime
    rating_5: Optional[int] = Field(description="Brew Bench stars 1-5 (imports and mobile brews); null = unrated. Never converted to enjoyment.")
    enjoyment: Optional[int] = Field(description="BeanLog enjoyment 1-10 (mobile quick review); a separate scale from rating_5.")
    tags: list[str]
    note: Optional[str]
    stock_conflict: Optional[str]
    resolved_brew_id: Optional[str]
    resolution_reason: Optional[str]
    resolved_at: Optional[datetime]
    source: Optional[SourceRef]
    template_run: Optional[TemplateRunData]
    updated_at: datetime


class RecipeFavoriteData(_Out):
    id: str
    rev: int
    template_id: Optional[str]
    recipe_id: Optional[str]


EntityData = Union[
    RoasterData, CoffeeData, BagData, EquipmentData, RecipeData, RecipeVersionData, BrewData,
    BrewObservationData, RecipeFavoriteData,
]
EntityType = Literal[
    "roaster", "coffee", "bag", "equipment", "recipe", "recipe_version", "brew", "brew_observation",
    "recipe_favorite",
]


# --- feed ----------------------------------------------------------------------------


class Change(_Out):
    rev: int
    type: EntityType
    id: str
    deleted: bool = Field(description="Tombstone: the entity no longer exists; data is null.")
    data: Optional[EntityData]


class ChangePage(_Out):
    changes: list[Change]
    next_cursor: str = Field(description="Opaque. Persist it only after applying every change of this page.")
    has_more: bool
    bootstrap: bool = Field(description="True while the client is still downloading its initial snapshot.")
    server_rev: int


class TemplateSummary(_Out):
    template_id: str
    name: str
    group: str
    kind: str
    dripper: str
    experimental: bool
    method: str
    base_ratio_milli: int


class SyncMeta(_Out):
    contract_version: int
    workspace_id: str
    server_rev: int
    server_time: datetime
    max_page_size: int
    max_operations_per_batch: int
    max_request_bytes: int
    tombstone_retention_days: int
    recipe_engine: str
    recipe_engine_version: int
    features: list[str] = Field(description="Sorted stable capability names, e.g. review_rating_5.")
    templates: list[TemplateSummary]


# --- operations ----------------------------------------------------------------------


_UNSTORABLE = re.compile("[\x00\ud800-\udfff]")


def unstorable(text: str) -> bool:
    """NUL cannot be stored in PostgreSQL text and a lone UTF-16 surrogate cannot be encoded
    as UTF-8; both are refused at the boundary instead of failing later with a 500."""
    return _UNSTORABLE.search(text) is not None


def strip_unstorable(text: str) -> str:
    return _UNSTORABLE.sub("", text)


def check_text(value: Optional[str]) -> Optional[str]:
    if value is not None and unstorable(value):
        raise ValueError("text must not contain NUL characters or unpaired surrogates")
    return value


SafeText = Annotated[str, AfterValidator(check_text)]


class OperationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op_id: str = Field(min_length=1, max_length=64, description="Client-generated UUID, stable across retries.")
    type: SafeText = Field(min_length=1, max_length=40)
    payload: dict[str, Any]

    @field_validator("payload")
    @classmethod
    def _no_nul(cls, value: dict[str, Any]) -> dict[str, Any]:
        """NUL cannot be stored in PostgreSQL text; refuse it in the envelope, not with a 500."""
        stack: list[Any] = [value]
        seen = 0
        while stack:
            item = stack.pop()
            seen += 1
            if seen > 5_000:
                raise ValueError("payload is too deeply nested or too large")
            if isinstance(item, str):
                check_text(item)
            if isinstance(item, dict):
                stack.extend(item.keys())
                stack.extend(item.values())
            elif isinstance(item, list):
                stack.extend(item)
        return value


class OperationBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: Uuid
    device_label: Optional[Annotated[str, StringConstraints(min_length=1, max_length=80, strip_whitespace=True),
                                     AfterValidator(check_text)]] = None
    operations: list[OperationIn] = Field(min_length=1, max_length=50)


class EntityRef(_Out):
    type: EntityType
    id: str
    rev: Optional[int] = None


class OperationError(_Out):
    code: str
    detail: str
    fields: Optional[list[dict[str, Any]]] = None


class OperationResult(_Out):
    op_id: str
    type: str
    outcome: Literal["applied", "recorded_with_conflict", "conflict", "rejected", "retry"]
    replayed: bool = False
    entity: Optional[EntityRef] = None
    related: list[EntityRef] = Field(default_factory=list)
    conflict: Optional[dict[str, Any]] = None
    error: Optional[OperationError] = None
    retry_after_s: Optional[int] = None


class OperationBatchResult(_Out):
    results: list[OperationResult]
    server_rev: int


class AckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: Uuid
    cursor: str = Field(min_length=1, max_length=512)


class AckOut(_Out):
    device_id: str
    acknowledged_rev: int
