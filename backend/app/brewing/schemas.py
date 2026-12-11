"""Request/response schemas for the Brewing Lab. Messages are constants (no input echo).

Units: ``*_mg`` integer milligrams, ``*_c`` whole degrees Celsius, ``*_s`` seconds.
"""

from datetime import datetime
from typing import Annotated, Any, Literal, Optional

from pydantic import BaseModel, Field, StrictBool, model_validator

from app.brewing.models import (
    EQUIPMENT_CATEGORIES,
    INTENSITY_MAX,
    MAX_DOSE_MG,
    MAX_STEPS,
    MAX_TIME_S,
    MAX_WATER_MG,
    METHODS,
    OBJECTIVES,
)
from app.inventory.schemas import FreshnessRead, Reason, Timestamp
from app.library.schemas import (
    MAX_ID,
    LongText,
    Name,
    ReadModel,
    RequestModel,
    ResponseWarning,
    ShortText,
    TastingNotes,
)

Category = Literal["brewer", "grinder", "filter", "scale", "kettle", "other"]
Method = Literal["pour_over", "immersion", "aeropress", "espresso", "cold_brew", "other"]
StepKind = Literal["bloom", "pour", "stir", "swirl", "wait", "press", "drawdown", "other"]
Objective = Literal[
    "sweetness", "clarity", "floral", "acidity", "body",
    "less_bitterness", "less_astringency", "tasting_note", "custom",
]  # fmt: skip
ObjectiveResult = Literal["yes", "partly", "no"]
SessionStatus = Literal["draft", "completed", "voided"]
assert set(EQUIPMENT_CATEGORIES) == set(Category.__args__)  # type: ignore[attr-defined]
assert set(METHODS) == set(Method.__args__)  # type: ignore[attr-defined]
assert set(OBJECTIVES) == set(Objective.__args__)  # type: ignore[attr-defined]

Id = Annotated[int, Field(strict=True, ge=1, le=MAX_ID)]
DoseMg = Annotated[int, Field(strict=True, ge=1, le=MAX_DOSE_MG)]
WaterMg = Annotated[int, Field(strict=True, ge=1, le=MAX_WATER_MG)]
TempC = Annotated[int, Field(strict=True, ge=0, le=100)]
Seconds = Annotated[int, Field(strict=True, ge=1, le=MAX_TIME_S)]
Offset = Annotated[int, Field(strict=True, ge=0, le=MAX_TIME_S)]
Intensity = Annotated[int, Field(strict=True, ge=0, le=INTENSITY_MAX)]
Enjoyment = Annotated[int, Field(strict=True, ge=1, le=10)]
Grind = ShortText  # model-specific text (e.g. "24 clicks"); never compared across grinders

NULL_MSG = "This field cannot be null."
OBJECTIVE_TEXT_MSG = "A tasting-note or custom objective needs objective_text."
OBJECTIVE_TEXT_NA_MSG = "objective_text only applies to tasting-note or custom objectives."


def _reject_nulls(data: Any, fields: tuple[str, ...]) -> Any:
    if isinstance(data, dict):
        for name in fields:
            if name in data and data[name] is None:
                raise ValueError(f"{name}: {NULL_MSG}")
    return data


def _check_objective(objective: Optional[str], text: Optional[str]) -> None:
    if objective in ("tasting_note", "custom") and text is None:
        raise ValueError(OBJECTIVE_TEXT_MSG)
    if objective not in ("tasting_note", "custom") and text is not None:
        raise ValueError(OBJECTIVE_TEXT_NA_MSG)


# --- equipment ---------------------------------------------------------------


class EquipmentCreate(RequestModel):
    category: Category
    name: Name
    brand: ShortText = None
    model: ShortText = None
    setting_convention: LongText = None
    calibration_notes: LongText = None
    notes: LongText = None


class EquipmentUpdate(RequestModel):
    name: Optional[Name] = None
    brand: ShortText = None
    model: ShortText = None
    setting_convention: LongText = None
    calibration_notes: LongText = None
    notes: LongText = None

    @model_validator(mode="before")
    @classmethod
    def _required(cls, data: Any) -> Any:
        return _reject_nulls(data, ("name",))


class EquipmentRead(ReadModel):
    id: int
    category: Category
    name: str
    brand: Optional[str]
    model: Optional[str]
    setting_convention: Optional[str]
    calibration_notes: Optional[str]
    notes: Optional[str]
    is_archived: bool
    archived_at: Optional[datetime]
    usage_count: int = 0
    created_at: datetime
    updated_at: datetime


# --- recipes -----------------------------------------------------------------


class StepIn(RequestModel):
    kind: StepKind
    start_s: Optional[Offset] = None
    water_target_mg: Optional[WaterMg] = None
    instruction: LongText = None


class StepRead(ReadModel):
    position: int
    kind: StepKind
    start_s: Optional[int]
    water_target_mg: Optional[int]
    instruction: Optional[str]


class Parameters(RequestModel):
    """One immutable parameter set (a recipe version)."""

    dose_mg: DoseMg
    water_mg: WaterMg
    water_temp_c: Optional[TempC] = None
    grind_setting: Grind = None
    target_time_s: Optional[Seconds] = None
    brewer_id: Optional[Id] = None
    grinder_id: Optional[Id] = None
    filter_id: Optional[Id] = None
    water_note: LongText = None
    notes: LongText = None
    steps: Annotated[list[StepIn], Field(max_length=MAX_STEPS)] = []


class RecipeCreate(Parameters):
    name: Name
    method: Method = "pour_over"
    coffee_id: Optional[Id] = None
    description: LongText = None
    from_recommendation: StrictBool = False


class RecipeUpdate(RequestModel):
    """Identity only. Parameters change through a new version."""

    name: Optional[Name] = None
    description: LongText = None

    @model_validator(mode="before")
    @classmethod
    def _required(cls, data: Any) -> Any:
        return _reject_nulls(data, ("name",))


class VersionCreate(Parameters):
    change_note: LongText = None


class RecipeDuplicate(RequestModel):
    name: Name
    coffee_id: Optional[Id] = None
    version_id: Optional[Id] = None


class VersionRead(ReadModel):
    id: int
    recipe_id: int
    version_number: int
    dose_mg: int
    water_mg: int
    ratio: Optional[str]
    water_temp_c: Optional[int]
    grind_setting: Optional[str]
    target_time_s: Optional[int]
    brewer_id: Optional[int]
    grinder_id: Optional[int]
    filter_id: Optional[int]
    brewer_name: Optional[str]
    grinder_name: Optional[str]
    filter_name: Optional[str]
    water_note: Optional[str]
    notes: Optional[str]
    change_note: Optional[str]
    steps: list[StepRead]
    session_count: int = 0
    created_at: datetime


class RecipeRef(BaseModel):
    id: int
    name: str


class RecipeRead(BaseModel):
    id: int
    name: str
    method: Method
    coffee_id: Optional[int]
    coffee_name: Optional[str]
    origin: Literal["original", "duplicate", "variation", "recommendation"]
    parent: Optional[RecipeRef]
    description: Optional[str]
    is_archived: bool
    is_preferred: bool
    version_count: int
    session_count: int
    current_version: VersionRead
    created_at: datetime
    updated_at: datetime


class RecipeSummary(BaseModel):
    id: int
    name: str
    method: Method
    coffee_id: Optional[int]
    coffee_name: Optional[str]
    origin: str
    parent: Optional[RecipeRef]
    is_archived: bool
    is_preferred: bool
    version_count: int
    session_count: int
    current_version_id: int
    current_version_number: int
    dose_mg: int
    water_mg: int
    ratio: Optional[str]
    best_enjoyment: Optional[int]
    updated_at: datetime


class PreferredSet(RequestModel):
    recipe_id: Id
    recipe_version_id: Optional[Id] = None


class PreferredRead(BaseModel):
    coffee_id: int
    recipe_id: int
    recipe_name: str
    recipe_version_id: Optional[int]
    version: VersionRead
    set_at: datetime


# --- sessions ----------------------------------------------------------------


class SessionCreate(RequestModel):
    """A draft brew. Planned values come from the recipe version unless overridden;
    a manual brew (no recipe) gives them directly."""

    bag_id: Id
    recipe_version_id: Optional[Id] = None
    experiment_id: Optional[Id] = None
    method: Optional[Method] = None
    objective: Optional[Objective] = None
    objective_text: ShortText = None
    planned_dose_mg: Optional[DoseMg] = None
    planned_water_mg: Optional[WaterMg] = None
    planned_temp_c: Optional[TempC] = None
    planned_grind_setting: Grind = None
    planned_time_s: Optional[Seconds] = None
    brewer_id: Optional[Id] = None
    grinder_id: Optional[Id] = None
    filter_id: Optional[Id] = None
    water_note: LongText = None
    observations: LongText = None
    brewed_at: Optional[Timestamp] = None


class _Actuals(RequestModel):
    water_mg: Optional[WaterMg] = None
    water_temp_c: Optional[TempC] = None
    grind_setting: Grind = None
    brew_time_s: Optional[Seconds] = None
    brewer_id: Optional[Id] = None
    grinder_id: Optional[Id] = None
    filter_id: Optional[Id] = None
    water_note: LongText = None
    observations: LongText = None


class SessionUpdate(_Actuals):
    """Draft: any field. Completed: only actual non-dose values, equipment and notes
    (no inventory effect). The dose changes only through ``correct-dose``."""

    bag_id: Optional[Id] = None
    planned_dose_mg: Optional[DoseMg] = None
    planned_water_mg: Optional[WaterMg] = None
    planned_temp_c: Optional[TempC] = None
    planned_grind_setting: Grind = None
    planned_time_s: Optional[Seconds] = None
    dose_mg: Optional[DoseMg] = None
    brewed_at: Optional[Timestamp] = None

    @model_validator(mode="before")
    @classmethod
    def _required(cls, data: Any) -> Any:
        return _reject_nulls(data, ("bag_id", "brewed_at"))


class SessionComplete(_Actuals):
    dose_mg: DoseMg
    brewed_at: Optional[Timestamp] = None  # omit to keep the draft's time; null is refused

    @model_validator(mode="before")
    @classmethod
    def _required(cls, data: Any) -> Any:
        return _reject_nulls(data, ("brewed_at",))


class DoseCorrection(RequestModel):
    dose_mg: DoseMg
    reason: Annotated[str, Field(min_length=1, max_length=1000)]


class SessionVoid(RequestModel):
    reason: Reason = None


class ReviewIn(RequestModel):
    aroma: Optional[Intensity] = None
    sweetness: Optional[Intensity] = None
    acidity: Optional[Intensity] = None
    body: Optional[Intensity] = None
    clarity: Optional[Intensity] = None
    bitterness: Optional[Intensity] = None
    astringency: Optional[Intensity] = None
    enjoyment: Optional[Enjoyment] = None
    observed_notes: TastingNotes = []
    objective_met: Optional[ObjectiveResult] = None
    would_repeat: Optional[StrictBool] = None
    next_time: LongText = None
    notes: LongText = None
    compared_to_session_id: Optional[Id] = None


class ReviewRead(ReadModel):
    aroma: Optional[int]
    sweetness: Optional[int]
    acidity: Optional[int]
    body: Optional[int]
    clarity: Optional[int]
    bitterness: Optional[int]
    astringency: Optional[int]
    enjoyment: Optional[int]
    rating_5: Optional[int] = None  # Brew Bench stars (mobile sync); read-only here, never derived from enjoyment
    observed_notes: list[str]
    objective_met: Optional[ObjectiveResult]
    would_repeat: Optional[bool]
    next_time: Optional[str]
    notes: Optional[str]
    compared_to_session_id: Optional[int]
    created_at: datetime
    updated_at: datetime


class BagContext(BaseModel):
    id: int
    status: str
    remaining_weight_mg: int
    purchased_weight_mg: int
    roast_date: Optional[str]
    freshness: FreshnessRead


class SessionRead(BaseModel):
    id: int
    status: SessionStatus
    coffee_id: int
    coffee_name: str
    roaster_name: Optional[str]
    bag: BagContext
    recipe_id: Optional[int]
    recipe_name: Optional[str]
    recipe_version_id: Optional[int]
    recipe_version_number: Optional[int]
    experiment_id: Optional[int]
    experiment_title: Optional[str]
    arm_label: Optional[str]
    method: Method
    objective: Optional[Objective]
    objective_text: Optional[str]
    planned_dose_mg: Optional[int]
    planned_water_mg: Optional[int]
    planned_temp_c: Optional[int]
    planned_grind_setting: Optional[str]
    planned_time_s: Optional[int]
    planned_ratio: Optional[str]
    dose_mg: Optional[int]
    water_mg: Optional[int]
    water_temp_c: Optional[int]
    grind_setting: Optional[str]
    brew_time_s: Optional[int]
    ratio: Optional[str]
    brewer_id: Optional[int]
    grinder_id: Optional[int]
    filter_id: Optional[int]
    brewer_name: Optional[str]
    grinder_name: Optional[str]
    filter_name: Optional[str]
    water_note: Optional[str]
    observations: Optional[str]
    brewed_at: datetime
    roast_age_days: Optional[int]
    consumption_event_id: Optional[int]
    deducted_mg: int
    completed_at: Optional[datetime]
    voided_at: Optional[datetime]
    void_reason: Optional[str]
    review: Optional[ReviewRead]
    steps: list[StepRead]
    created_at: datetime
    updated_at: datetime


class SessionResult(BaseModel):
    """A ledger-changing result: the session plus the bag's confirmed balance."""

    session: SessionRead
    bag_remaining_weight_mg: int
    inventory_event_ids: list[int]
    warnings: list[ResponseWarning] = []


# --- experiments -------------------------------------------------------------


class ExperimentCreate(RequestModel):
    coffee_id: Id
    title: Name
    objective: Objective
    objective_text: ShortText = None
    hypothesis: LongText = None
    baseline_version_id: Id

    @model_validator(mode="after")
    def _objective(self) -> "ExperimentCreate":
        _check_objective(self.objective, self.objective_text)
        return self


class ExperimentUpdate(RequestModel):
    title: Optional[Name] = None
    hypothesis: LongText = None
    conclusion: LongText = None

    @model_validator(mode="before")
    @classmethod
    def _required(cls, data: Any) -> Any:
        return _reject_nulls(data, ("title",))


class ParameterOverrides(RequestModel):
    dose_mg: Optional[DoseMg] = None
    water_mg: Optional[WaterMg] = None
    water_temp_c: Optional[TempC] = None
    grind_setting: Grind = None
    target_time_s: Optional[Seconds] = None
    brewer_id: Optional[Id] = None
    grinder_id: Optional[Id] = None
    filter_id: Optional[Id] = None
    water_note: LongText = None
    steps: Optional[Annotated[list[StepIn], Field(max_length=MAX_STEPS)]] = None


class VariantCreate(RequestModel):
    label: Name
    hypothesis: LongText = None
    changes: ParameterOverrides


class ExperimentConclude(RequestModel):
    conclusion: Annotated[str, Field(min_length=1, max_length=5000)]
    preferred_version_id: Optional[Id] = None


class ArmStats(BaseModel):
    brew_count: int
    reviewed_count: int
    mean_enjoyment: Optional[str]
    objective_met: dict[str, int]


class ArmRead(BaseModel):
    role: Literal["baseline", "variant"]
    variant_id: Optional[int]
    label: str
    hypothesis: Optional[str]
    recipe_id: int
    recipe_name: str
    version: VersionRead
    changed_variables: list[str]
    stats: ArmStats
    sessions: list[SessionRead]


class ExperimentRead(BaseModel):
    id: int
    coffee_id: int
    coffee_name: str
    title: str
    objective: Objective
    objective_text: Optional[str]
    hypothesis: Optional[str]
    status: Literal["active", "concluded"]
    conclusion: Optional[str]
    preferred_version_id: Optional[int]
    baseline_version_id: int
    concluded_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    arm_count: int
    brew_count: int
    arms: list[ArmRead] = []
    caution: Optional[str] = None


class VariantResult(BaseModel):
    experiment: ExperimentRead
    variant_id: int
    recipe_id: int
    warnings: list[ResponseWarning] = []


# --- recommendations ---------------------------------------------------------

Basis = Literal["general_guidance", "coffee_information", "your_preference", "personal_history", "hypothesis"]


class RecommendationRequest(RequestModel):
    coffee_id: Id
    method: Method = "pour_over"
    objective: Optional[Objective] = None
    objective_text: ShortText = None
    bag_id: Optional[Id] = None
    brewer_id: Optional[Id] = None
    grinder_id: Optional[Id] = None
    filter_id: Optional[Id] = None

    @model_validator(mode="after")
    def _objective(self) -> "RecommendationRequest":
        if self.objective is not None:
            _check_objective(self.objective, self.objective_text)
        elif self.objective_text is not None:
            raise ValueError(OBJECTIVE_TEXT_NA_MSG)
        return self


class RecommendationReason(BaseModel):
    parameter: str
    basis: Basis
    text: str


class Suggestion(BaseModel):
    variable: str
    direction: str
    change: dict[str, Any]
    rationale: str
    basis: Basis


class RecommendedStep(BaseModel):
    kind: StepKind
    start_s: Optional[int]
    water_target_mg: Optional[int]
    instruction: Optional[str]


class Recommendation(BaseModel):
    coffee_id: int
    method: Method
    name: str
    is_generic: bool
    dose_mg: int
    water_mg: int
    ratio: str
    water_temp_c: Optional[int]
    grind_guidance: str
    grind_setting: Optional[str]
    target_time_s: Optional[int]
    brewer_id: Optional[int]
    grinder_id: Optional[int]
    filter_id: Optional[int]
    steps: list[RecommendedStep]
    reasons: list[RecommendationReason]
    suggestions: list[Suggestion]
    known: dict[str, Optional[str]]
    missing: list[str]
    cautions: list[str]


# --- comparison --------------------------------------------------------------


class CompareRow(BaseModel):
    key: str
    label: str
    unit: Optional[str]
    values: list[Optional[Any]]
    differs: bool


class Comparison(BaseModel):
    kind: Literal["sessions", "versions"]
    ids: list[int]
    columns: list[str]
    rows: list[CompareRow]
    caution: str


class CoffeeBrewing(BaseModel):
    """Everything the coffee page needs about brewing."""

    coffee_id: int
    preferred: Optional[PreferredRead]
    recipes: list[RecipeSummary]
    recent_sessions: list[SessionRead]
    best_sessions: list[SessionRead]
    experiments: list[ExperimentRead]
    session_count: int


class LabOverview(BaseModel):
    recent_sessions: list[SessionRead]
    drafts: list[SessionRead]
    recipes: list[RecipeSummary]
    active_experiments: list[ExperimentRead]
    preferred: list[PreferredRead]
    equipment_count: int
    session_count: int
    reviewed_count: int
