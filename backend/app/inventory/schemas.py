"""Request/response schemas for bag inventory. Messages are constants (no input echo)."""

import re
from datetime import date, datetime
from typing import Annotated, Any, Literal, Optional

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    Field,
    StrictBool,
    StringConstraints,
    field_validator,
)

from app.core.validation import ReadModel, RequestModel
from app.inventory.freshness import BagStatus, OpeningState, RestSource
from app.inventory.models import EVENT_TYPES, MAX_WEIGHT_MG
from app.library.schemas import (
    LongText,
    ResponseWarning,
    _long_text,
)

MAX_REASON = 1000
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_PRICE_MAX_LEN = 32

DATE_MSG = "Must be a date in YYYY-MM-DD format."
DATETIME_MSG = "Must be an ISO 8601 timestamp with a timezone."
NONZERO_MSG = "Must not be zero."


def _iso_date(value: Any) -> Any:
    """Strings only: pydantic's lax date would also accept numbers."""
    if not isinstance(value, str) or _ISO_DATE.fullmatch(value) is None:
        raise ValueError(DATE_MSG)
    return value


def _iso_datetime(value: Any) -> Any:
    if not isinstance(value, str):
        raise ValueError(DATETIME_MSG)
    return value


IsoDate = Annotated[date, BeforeValidator(_iso_date)]
Timestamp = Annotated[AwareDatetime, BeforeValidator(_iso_datetime)]
WeightMg = Annotated[int, Field(strict=True, ge=1, le=MAX_WEIGHT_MG)]
DeltaMg = Annotated[int, Field(strict=True, ge=-MAX_WEIGHT_MG, le=MAX_WEIGHT_MG)]
RestDays = Annotated[int, Field(strict=True, ge=0, le=365)]
Reason = Annotated[
    Optional[Annotated[str, StringConstraints(max_length=MAX_REASON)]],
    BeforeValidator(_long_text),
]
PriceText = Annotated[str, StringConstraints(max_length=_PRICE_MAX_LEN)]
CurrencyText = Annotated[str, StringConstraints(max_length=3)]

Disposition = Literal["consumed", "discarded", "adjusted"]
StatusFilter = Literal["active", "finished", "cancelled", "all"]
EventType = Literal["purchase", "consumption", "discard", "adjustment", "correction", "cancellation"]
BagSort = Literal[
    "purchased_on", "-purchased_on",
    "roast_date", "-roast_date",
    "remaining_weight_mg", "-remaining_weight_mg",
    "created_at", "-created_at",
]  # fmt: skip
EventSort = Literal["occurred_at", "-occurred_at", "id", "-id"]
assert set(EVENT_TYPES) == set(EventType.__args__)  # type: ignore[attr-defined]


# --- requests ---------------------------------------------------------------


class BagCreate(RequestModel):
    purchased_weight_mg: WeightMg
    purchased_on: Optional[IsoDate] = None
    roast_date: Optional[IsoDate] = None
    opened_on: Optional[IsoDate] = None
    rest_days: Optional[RestDays] = None
    price: Optional[PriceText] = None
    currency: Optional[CurrencyText] = None
    notes: LongText = None
    clear_wishlist: StrictBool = False


class BagUpdate(RequestModel):
    purchased_on: Optional[IsoDate] = None
    roast_date: Optional[IsoDate] = None
    opened_on: Optional[IsoDate] = None
    rest_days: Optional[RestDays] = None
    price: Optional[PriceText] = None
    currency: Optional[CurrencyText] = None
    notes: LongText = None


class BagOpen(RequestModel):
    opened_on: Optional[IsoDate] = None


class _TimedEvent(RequestModel):
    occurred_at: Optional[Timestamp] = None


class ConsumptionCreate(_TimedEvent):
    weight_mg: WeightMg
    reason: Reason = None


class DiscardCreate(ConsumptionCreate):
    pass


class AdjustmentCreate(_TimedEvent):
    delta_mg: DeltaMg
    reason: Reason = None  # required: enforced in the service with a field-level error

    @field_validator("delta_mg")
    @classmethod
    def _nonzero(cls, value: int) -> int:
        if value == 0:
            raise ValueError(NONZERO_MSG)
        return value


class CorrectionCreate(AdjustmentCreate):
    pass


class BagFinish(RequestModel):
    disposition: Optional[Disposition] = None
    reason: Reason = None


class BagReopen(RequestModel):
    restore_weight_mg: Optional[WeightMg] = None
    reason: Reason = None


class BagCancel(RequestModel):
    reason: Reason = None


# --- read models --------------------------------------------------------------


class CoffeeSummary(BaseModel):
    id: int
    name: str
    roaster_id: Optional[int]
    is_archived: bool
    roaster_name: Optional[str] = None
    country: Optional[str] = None
    primary_photo_id: Optional[int] = None


class FreshnessRead(BaseModel):
    days_since_roast: Optional[int]
    effective_rest_days: Optional[int]
    rest_source: Optional[RestSource]
    ready_from: Optional[date]
    rest_period_reached: Optional[bool]


class BagRead(BaseModel):
    id: int
    coffee: CoffeeSummary
    purchased_weight_mg: int
    remaining_weight_mg: int
    status: BagStatus
    opening_state: OpeningState
    purchased_on: Optional[date]
    roast_date: Optional[date]
    opened_on: Optional[date]
    rest_days: Optional[int]
    price: Optional[str]
    price_minor: Optional[int]
    currency: Optional[str]
    notes: Optional[str]
    finished_at: Optional[datetime]
    cancelled_at: Optional[datetime]
    freshness: FreshnessRead
    created_at: datetime
    updated_at: datetime


class EventRead(ReadModel):
    id: int
    bag_id: int
    event_type: EventType
    delta_mg: int
    reason: Optional[str]
    corrects_event_id: Optional[int]
    occurred_at: datetime
    created_at: datetime
    effective_delta_mg: Optional[int] = None
    brew_session_id: Optional[int] = None  # set on a brew's consumption and its corrections


class BagWriteResult(BaseModel):
    bag: BagRead
    warnings: list[ResponseWarning] = []


class BagOperationResult(BagWriteResult):
    events: list[EventRead] = []


class BagCreateResult(BagOperationResult):
    wishlist_cleared: bool = False


class InventorySummary(BaseModel):
    """Overview aggregates over lifecycle-active bags (no spending figures)."""

    active_bag_count: int
    coffees_in_stock: int
    remaining_weight_mg: int
    resting_bag_count: int
    ready_bag_count: int
    unknown_freshness_count: int
    low_stock_bag_count: int
    low_stock_fraction: float
    low_stock: list[BagRead]
    resting: list[BagRead]
