"""Request and read models for the Sensory Journal, cupping and visits (ADR-8)."""

from datetime import date, datetime
from typing import Annotated, Any, Literal, Optional

from pydantic import Field, StrictBool, model_validator

from app.brewing.schemas import DoseMg, Enjoyment, Grind, Id, Intensity, TempC, WaterMg, _reject_nulls
from app.core.validation import ReadModel, RequestModel
from app.inventory.schemas import Timestamp
from app.library.schemas import LongText, Name, ShortText, TastingNotes, Website
from app.sensory.models import CUPPING_STATUSES, MAX_STAGES, TASTING_CONTEXTS, VISIT_KINDS

Context = Literal["home", "cafe", "roastery", "cupping", "event", "other"]
VisitKind = Literal["roastery", "cafe", "festival", "cupping_event", "other"]
CuppingStatus = Literal["draft", "completed"]
Balance = Annotated[int, Field(strict=True, ge=1, le=5)]
assert set(TASTING_CONTEXTS) == set(Context.__args__)  # type: ignore[attr-defined]
assert set(VISIT_KINDS) == set(VisitKind.__args__)  # type: ignore[attr-defined]
assert set(CUPPING_STATUSES) == set(CuppingStatus.__args__)  # type: ignore[attr-defined]


# --- assessment ----------------------------------------------------------------


class Stage(RequestModel):
    """An optional observation stage. ``label`` is the user's own ("hot", "warm",
    "cool" are suggestions); ``temperature_c`` only when actually measured."""

    label: Name
    temperature_c: Optional[TempC] = None
    observed_notes: TastingNotes = []
    notes: LongText = None


class StageRead(ReadModel):
    label: str
    temperature_c: Optional[int]
    observed_notes: list[str]
    notes: Optional[str]


class Assessment(RequestModel):
    """Every value optional; omitted or null means "not assessed" (never zero)."""

    aroma: Optional[Intensity] = None
    sweetness: Optional[Intensity] = None
    acidity: Optional[Intensity] = None
    body: Optional[Intensity] = None
    clarity: Optional[Intensity] = None
    bitterness: Optional[Intensity] = None
    astringency: Optional[Intensity] = None
    aftertaste: Optional[Intensity] = None
    balance: Optional[Balance] = None
    enjoyment: Optional[Enjoyment] = None
    observed_notes: TastingNotes = []
    stages: Annotated[list[Stage], Field(max_length=MAX_STAGES)] = []
    notes: LongText = None
    would_repeat: Optional[StrictBool] = None
    would_buy: Optional[StrictBool] = None


class TastingCreate(Assessment):
    tasted_on: Optional[date] = None  # local date; defaults to today
    tasted_at: Optional[Timestamp] = None  # exact time, when known (wins over tasted_on)
    context: Context = "home"
    coffee_id: Optional[Id] = None
    roaster_id: Optional[Id] = None
    coffee_label: ShortText = None
    roaster_label: ShortText = None
    visit_id: Optional[Id] = None
    method: ShortText = None
    preparation: LongText = None
    purchased: StrictBool = False

    @model_validator(mode="after")
    def _context(self) -> "TastingCreate":
        if self.context == "cupping":
            raise ValueError("context: cupping samples are added to a cupping session.")
        return self


class TastingUpdate(RequestModel):
    """Partial update; ``null`` clears an optional value."""

    tasted_on: Optional[date] = None
    tasted_at: Optional[Timestamp] = None
    context: Optional[Context] = None
    coffee_id: Optional[Id] = None
    roaster_id: Optional[Id] = None
    coffee_label: ShortText = None
    roaster_label: ShortText = None
    visit_id: Optional[Id] = None
    sample_label: ShortText = None
    method: ShortText = None
    preparation: LongText = None
    aroma: Optional[Intensity] = None
    sweetness: Optional[Intensity] = None
    acidity: Optional[Intensity] = None
    body: Optional[Intensity] = None
    clarity: Optional[Intensity] = None
    bitterness: Optional[Intensity] = None
    astringency: Optional[Intensity] = None
    aftertaste: Optional[Intensity] = None
    balance: Optional[Balance] = None
    enjoyment: Optional[Enjoyment] = None
    observed_notes: Optional[TastingNotes] = None
    stages: Optional[Annotated[list[Stage], Field(max_length=MAX_STAGES)]] = None
    notes: LongText = None
    would_repeat: Optional[StrictBool] = None
    would_buy: Optional[StrictBool] = None
    purchased: Optional[StrictBool] = None

    @model_validator(mode="before")
    @classmethod
    def _required(cls, data: Any) -> Any:
        return _reject_nulls(data, ("context", "observed_notes", "stages", "purchased", "tasted_on", "tasted_at", "sample_label"))


class Ref(ReadModel):
    id: int
    name: str


class CuppingRef(ReadModel):
    id: int
    title: str
    blind: bool
    revealed: bool
    status: CuppingStatus


class TastingRead(ReadModel):
    id: int
    tasted_at: datetime
    time_known: bool
    context: Context
    coffee: Optional[Ref]  # catalogue link (current name); null when unknown or hidden
    roaster: Optional[Ref]
    coffee_label: Optional[str]  # as recorded
    roaster_label: Optional[str]
    identity_hidden: bool  # blind cupping sample whose identity is not revealed yet
    visit: Optional[Ref]
    cupping: Optional[CuppingRef]
    sample_label: Optional[str]
    sample_position: int
    is_preferred: bool
    method: Optional[str]
    preparation: Optional[str]
    aroma: Optional[int]
    sweetness: Optional[int]
    acidity: Optional[int]
    body: Optional[int]
    clarity: Optional[int]
    bitterness: Optional[int]
    astringency: Optional[int]
    aftertaste: Optional[int]
    balance: Optional[int]
    enjoyment: Optional[int]
    observed_notes: list[str]
    roaster_notes: list[str]  # the linked coffee's roaster notes; empty when hidden
    stages: list[StageRead]
    notes: Optional[str]
    would_repeat: Optional[bool]
    would_buy: Optional[bool]
    purchased: bool
    is_archived: bool
    created_at: datetime
    updated_at: datetime


# --- journal -------------------------------------------------------------------

Source = Literal["brew", "tasting", "observation"]  # observation: synced/imported brew outside the ledger (7C)
Origin = Literal["brew", "tasting", "cupping", "visit", "history"]


class JournalEntry(ReadModel):
    source: Source  # authoritative record: brew_review (edit in the Brewing Lab) or tasting
    id: int  # brew session id or tasting id
    origin: Origin
    tasted_at: datetime
    time_known: bool
    context: Literal["brew", "home", "cafe", "roastery", "cupping", "event", "other"]
    coffee: Optional[Ref]
    roaster: Optional[Ref]
    coffee_label: Optional[str]
    roaster_label: Optional[str]
    identity_hidden: bool
    detail: Optional[str]  # recipe, sample label, venue — whatever names the occasion
    visit: Optional[Ref]
    cupping: Optional[Ref]
    aroma: Optional[int]
    sweetness: Optional[int]
    acidity: Optional[int]
    body: Optional[int]
    clarity: Optional[int]
    bitterness: Optional[int]
    astringency: Optional[int]
    aftertaste: Optional[int]
    balance: Optional[int]
    enjoyment: Optional[int]
    observed_notes: list[str]
    notes: Optional[str]
    is_archived: bool


class JournalPage(ReadModel):
    items: list[JournalEntry]
    total: int
    limit: int
    offset: int


class Count(ReadModel):
    label: str
    count: int


class Highlight(ReadModel):
    source: Source
    id: int
    tasted_at: datetime
    name: str
    enjoyment: int
    origin: Origin


class Summary(ReadModel):
    entries: int  # journal entries (brew reviews + tastings, not archived)
    brew_reviews: int
    tastings: int
    rated: int  # entries with an enjoyment value
    coffees_tasted: int  # distinct catalogue coffees across entries
    unidentified: int  # entries without a catalogue coffee
    cupping_sessions: int
    visits: int
    descriptors_basis: int  # entries with at least one observed note
    top_descriptors: list[Count]
    countries: list[Count]  # among distinct catalogue coffees tasted
    processes: list[Count]
    highest_rated: list[Highlight]
    recent_enjoyed: list[Highlight]  # enjoyment >= 8, newest first
    favorite_coffees: list[Ref]


class Descriptor(ReadModel):
    text: str
    source: Literal["yours", "roaster", "common"]
    count: int  # your uses (0 for roaster/common suggestions)


class ProfileStat(ReadModel):
    dimension: str
    mean: Optional[str]  # one decimal, text (no float drift); null when n == 0
    n: int


class Evidence(ReadModel):
    kind: Literal["brew", "tasting", "cupping"]
    count: int
    rated: int
    mean_enjoyment: Optional[str]
    profile: list[ProfileStat]
    first: Optional[datetime]
    last: Optional[datetime]


class CompareColumn(ReadModel):
    kind: Literal["coffee", "tasting"]
    id: int
    name: str
    roaster: Optional[str]
    country: Optional[str]
    region: Optional[str]
    variety: Optional[str]
    process: Optional[str]
    roast_level: Optional[str]
    roaster_notes: list[str]
    observed_notes: list[Count]  # with how many entries mention each
    contexts: list[Count]
    evidence: list[Evidence]  # kept separate by kind: never pooled into one score
    entries: int


class Comparison(ReadModel):
    columns: list[CompareColumn]
    caution: str


class CoffeeSensory(ReadModel):
    coffee_id: int
    entries: list[JournalEntry]  # tastings and cupping samples (brew reviews: see Brewing)
    brew_review_count: int
    observed_notes: list[Count]
    enjoyment_history: list[Highlight]  # all sources, oldest first
    visits: list[Ref]
    cupping: list[Ref]


# --- cupping -------------------------------------------------------------------


class CuppingCreate(RequestModel):
    title: Name
    held_at: Optional[Timestamp] = None
    location: ShortText = None
    visit_id: Optional[Id] = None
    purpose: LongText = None
    notes: LongText = None
    blind: StrictBool = False
    dose_mg: Optional[DoseMg] = None
    water_mg: Optional[WaterMg] = None
    water_temp_c: Optional[TempC] = None
    grind_setting: Grind = None
    prep_notes: LongText = None


class CuppingUpdate(RequestModel):
    title: Optional[Name] = None
    held_at: Optional[Timestamp] = None
    location: ShortText = None
    visit_id: Optional[Id] = None
    purpose: LongText = None
    notes: LongText = None
    blind: Optional[StrictBool] = None
    dose_mg: Optional[DoseMg] = None
    water_mg: Optional[WaterMg] = None
    water_temp_c: Optional[TempC] = None
    grind_setting: Grind = None
    prep_notes: LongText = None
    conclusion: LongText = None
    preferred_sample_id: Optional[Id] = None

    @model_validator(mode="before")
    @classmethod
    def _required(cls, data: Any) -> Any:
        return _reject_nulls(data, ("title", "held_at", "blind"))


class SampleCreate(RequestModel):
    sample_label: Optional[Name] = None  # default: next letter (A, B, C…)
    coffee_id: Optional[Id] = None
    roaster_id: Optional[Id] = None
    coffee_label: ShortText = None
    roaster_label: ShortText = None
    preparation: LongText = None


class CuppingComplete(RequestModel):
    conclusion: LongText = None
    preferred_sample_id: Optional[Id] = None


class CuppingRead(ReadModel):
    id: int
    title: str
    held_at: datetime
    location: Optional[str]
    visit: Optional[Ref]
    purpose: Optional[str]
    notes: Optional[str]
    blind: bool
    revealed_at: Optional[datetime]
    identity_hidden: bool
    dose_mg: Optional[int]
    water_mg: Optional[int]
    water_temp_c: Optional[int]
    grind_setting: Optional[str]
    prep_notes: Optional[str]
    ratio: Optional[str]
    status: CuppingStatus
    completed_at: Optional[datetime]
    conclusion: Optional[str]
    preferred_sample_id: Optional[int]
    sample_count: int
    assessed_count: int  # samples with at least one recorded value
    is_archived: bool
    created_at: datetime
    updated_at: datetime
    samples: list[TastingRead]


class CuppingSummaryRead(ReadModel):
    id: int
    title: str
    held_at: datetime
    location: Optional[str]
    status: CuppingStatus
    blind: bool
    sample_count: int
    visit: Optional[Ref]
    is_archived: bool


# --- visits --------------------------------------------------------------------


class VisitCreate(RequestModel):
    venue_name: Name
    kind: VisitKind = "cafe"
    roaster_id: Optional[Id] = None
    visited_on: Optional[date] = None
    city: ShortText = None
    country: ShortText = None
    address: LongText = None
    website: Website = None
    notes: LongText = None
    enjoyment: Optional[Enjoyment] = None
    would_return: Optional[StrictBool] = None
    is_favorite: StrictBool = False


class VisitUpdate(RequestModel):
    venue_name: Optional[Name] = None
    kind: Optional[VisitKind] = None
    roaster_id: Optional[Id] = None
    visited_on: Optional[date] = None
    city: ShortText = None
    country: ShortText = None
    address: LongText = None
    website: Website = None
    notes: LongText = None
    enjoyment: Optional[Enjoyment] = None
    would_return: Optional[StrictBool] = None
    is_favorite: Optional[StrictBool] = None

    @model_validator(mode="before")
    @classmethod
    def _required(cls, data: Any) -> Any:
        return _reject_nulls(data, ("venue_name", "kind", "visited_on", "is_favorite"))


class VisitPhotoRead(ReadModel):
    id: int
    visit_id: int
    caption: Optional[str]
    content_type: str
    byte_size: int
    width: int
    height: int
    original_filename: Optional[str]
    position: int
    created_at: datetime


class VisitPhotoUpdate(RequestModel):
    caption: ShortText = None


class VisitRead(ReadModel):
    id: int
    venue_name: str
    kind: VisitKind
    roaster: Optional[Ref]
    visited_on: date
    city: Optional[str]
    country: Optional[str]
    address: Optional[str]
    website: Optional[str]
    notes: Optional[str]
    enjoyment: Optional[int]
    would_return: Optional[bool]
    is_favorite: bool
    is_archived: bool
    tasting_count: int
    photo_count: int
    cover_photo_id: Optional[int]
    created_at: datetime
    updated_at: datetime


class VisitDetail(VisitRead):
    tastings: list[TastingRead]
    cupping: list[CuppingSummaryRead]
    photos: list[VisitPhotoRead]
