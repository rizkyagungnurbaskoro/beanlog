"""Request/response schemas for the library feature.

Validator messages are constants and never echo submitted input.
"""

import unicodedata
from datetime import datetime
from typing import Annotated, Any, Generic, Literal, Optional, TypeVar
from urllib.parse import urlparse

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    field_validator,
)

MAX_ID = 2**63 - 1
MAX_SHORT = 200
MAX_WEBSITE = 500
MAX_LONG = 5000
MAX_NOTE = 100
MAX_NOTES = 30
MAX_RAW_NOTES = 200  # raw entries accepted before normalization drops blanks/duplicates

BLANK_NAME_MSG = "Name must not be blank."
NULL_MSG = "This field cannot be null."
URL_MSG = "Must be an http or https URL."
NOTE_TOO_LONG_MSG = f"Each tasting note must be at most {MAX_NOTE} characters."
TOO_MANY_NOTES_MSG = f"At most {MAX_NOTES} tasting notes are allowed."


# Characters that render as nothing: controls, format characters (zero-width space,
# joiners, direction marks, BOM), separators, surrogates and unassigned code points.
# Text made ONLY of these has no meaningful content; text that merely contains some
# (e.g. a ZWNJ inside a Persian name) is left untouched.
_INVISIBLE_CATEGORIES = frozenset({"Cc", "Cf", "Zs", "Zl", "Zp", "Cs", "Cn"})


def _has_content(value: str) -> bool:
    return any(unicodedata.category(ch) not in _INVISIBLE_CATEGORIES for ch in value)


def _collapse(value: str) -> str:
    collapsed = " ".join(value.split())
    return collapsed if _has_content(collapsed) else ""


def _single_line(value: Any) -> Any:
    """Collapse whitespace; blank becomes None. Non-strings are left for pydantic."""
    if not isinstance(value, str):
        return value
    return _collapse(value) or None


def _single_line_required(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    collapsed = _collapse(value)
    if not collapsed:
        raise ValueError(BLANK_NAME_MSG)
    return collapsed


def _long_text(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    stripped = value.strip()
    return stripped if _has_content(stripped) else None


def _website(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    stripped = value.strip()
    if not stripped:
        return None
    try:
        parsed = urlparse(stripped)
        has_host = bool(parsed.hostname)
    except ValueError:
        raise ValueError(URL_MSG) from None
    if parsed.scheme not in ("http", "https") or not has_host or len(stripped.split()) != 1:
        raise ValueError(URL_MSG)
    return stripped


def _tasting_notes(value: Any) -> Any:
    if not isinstance(value, list) or not all(isinstance(n, str) for n in value):
        return value  # let pydantic report the type error
    if len(value) > MAX_RAW_NOTES:  # bound work before normalizing
        raise ValueError(TOO_MANY_NOTES_MSG)
    result: list[str] = []
    seen: set[str] = set()
    for raw in value:
        note = _collapse(raw)
        if not note:
            continue
        if len(note) > MAX_NOTE:
            raise ValueError(NOTE_TOO_LONG_MSG)
        key = note.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(note)
    if len(result) > MAX_NOTES:
        raise ValueError(TOO_MANY_NOTES_MSG)
    return result


_Short = Annotated[str, StringConstraints(max_length=MAX_SHORT)]
Name = Annotated[_Short, BeforeValidator(_single_line_required)]
ShortText = Annotated[Optional[_Short], BeforeValidator(_single_line)]
LongText = Annotated[
    Optional[Annotated[str, StringConstraints(max_length=MAX_LONG)]],
    BeforeValidator(_long_text),
]
Website = Annotated[
    Optional[Annotated[str, StringConstraints(max_length=MAX_WEBSITE)]],
    BeforeValidator(_website),
]
TastingNotes = Annotated[list[str], BeforeValidator(_tasting_notes)]

Altitude = Annotated[int, Field(strict=True, ge=0, le=9000)]
HarvestYear = Annotated[int, Field(strict=True, ge=1900, le=2100)]
RestDays = Annotated[int, Field(strict=True, ge=0, le=365)]
Rating = Annotated[int, Field(strict=True, ge=1, le=10)]
RoasterId = Annotated[int, Field(strict=True, ge=1, le=MAX_ID)]
Repurchase = Literal["yes", "maybe", "no"]

CoffeeSort = Literal[
    "name", "-name",
    "created_at", "-created_at",
    "updated_at", "-updated_at",
    "enjoyment_rating", "-enjoyment_rating",
    "harvest_year", "-harvest_year",
]  # fmt: skip
RoasterSort = Literal[
    "name", "-name", "created_at", "-created_at", "updated_at", "-updated_at"
]
StatusFilter = Literal["active", "archived", "all"]


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReadModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Roaster ---------------------------------------------------------------


class RoasterCreate(RequestModel):
    name: Name
    country: ShortText = None
    city: ShortText = None
    website: Website = None
    notes: LongText = None
    is_favorite: StrictBool = False


class RoasterUpdate(RequestModel):
    name: Optional[Name] = None
    country: ShortText = None
    city: ShortText = None
    website: Website = None
    notes: LongText = None
    is_favorite: Optional[StrictBool] = None

    @field_validator("name", "is_favorite", mode="before")
    @classmethod
    def _not_null(cls, value: Any) -> Any:
        if value is None:
            raise ValueError(NULL_MSG)
        return value


class RoasterSummary(ReadModel):
    id: int
    name: str
    is_archived: bool


class RoasterRead(ReadModel):
    id: int
    name: str
    country: Optional[str]
    city: Optional[str]
    website: Optional[str]
    notes: Optional[str]
    is_favorite: bool
    archived_at: Optional[datetime]
    is_archived: bool
    created_at: datetime
    updated_at: datetime


class ResponseWarning(BaseModel):
    code: str
    detail: str
    existing_id: Optional[int] = None


class RoasterWriteResult(RoasterRead):
    warnings: list[ResponseWarning] = []


# --- Coffee ----------------------------------------------------------------


class CoffeeCreate(RequestModel):
    roaster_id: Optional[RoasterId] = None
    name: Name
    country: ShortText = None
    region: ShortText = None
    farm: ShortText = None
    producer: ShortText = None
    cooperative: ShortText = None
    lot: ShortText = None
    variety: ShortText = None
    process: ShortText = None
    process_detail: ShortText = None
    altitude_min_m: Optional[Altitude] = None
    altitude_max_m: Optional[Altitude] = None
    harvest_year: Optional[HarvestYear] = None
    harvest_note: ShortText = None
    roast_level: ShortText = None
    is_blend: StrictBool = False
    blend_description: LongText = None
    roaster_description: LongText = None
    personal_notes: LongText = None
    default_rest_days: Optional[RestDays] = None
    enjoyment_rating: Optional[Rating] = None
    repurchase: Optional[Repurchase] = None
    is_favorite: StrictBool = False
    is_wishlisted: StrictBool = False
    wishlist_note: LongText = None
    tasting_notes: Optional[TastingNotes] = None


class CoffeeUpdate(RequestModel):
    roaster_id: Optional[RoasterId] = None
    name: Optional[Name] = None
    country: ShortText = None
    region: ShortText = None
    farm: ShortText = None
    producer: ShortText = None
    cooperative: ShortText = None
    lot: ShortText = None
    variety: ShortText = None
    process: ShortText = None
    process_detail: ShortText = None
    altitude_min_m: Optional[Altitude] = None
    altitude_max_m: Optional[Altitude] = None
    harvest_year: Optional[HarvestYear] = None
    harvest_note: ShortText = None
    roast_level: ShortText = None
    is_blend: Optional[StrictBool] = None
    blend_description: LongText = None
    roaster_description: LongText = None
    personal_notes: LongText = None
    default_rest_days: Optional[RestDays] = None
    enjoyment_rating: Optional[Rating] = None
    repurchase: Optional[Repurchase] = None
    is_favorite: Optional[StrictBool] = None
    is_wishlisted: Optional[StrictBool] = None
    wishlist_note: LongText = None
    tasting_notes: Optional[TastingNotes] = None

    @field_validator("name", "is_blend", "is_favorite", "is_wishlisted", mode="before")
    @classmethod
    def _not_null(cls, value: Any) -> Any:
        if value is None:
            raise ValueError(NULL_MSG)
        return value


class TastingNoteRead(ReadModel):
    id: int
    note: str
    position: int


class CoffeeRead(ReadModel):
    id: int
    roaster_id: Optional[int]
    roaster: Optional[RoasterSummary]
    name: str
    country: Optional[str]
    region: Optional[str]
    farm: Optional[str]
    producer: Optional[str]
    cooperative: Optional[str]
    lot: Optional[str]
    variety: Optional[str]
    process: Optional[str]
    process_detail: Optional[str]
    altitude_min_m: Optional[int]
    altitude_max_m: Optional[int]
    harvest_year: Optional[int]
    harvest_note: Optional[str]
    roast_level: Optional[str]
    is_blend: bool
    blend_description: Optional[str]
    roaster_description: Optional[str]
    personal_notes: Optional[str]
    default_rest_days: Optional[int]
    enjoyment_rating: Optional[int]
    repurchase: Optional[str]
    is_favorite: bool
    wishlisted_at: Optional[datetime]
    wishlist_note: Optional[str]
    is_wishlisted: bool
    archived_at: Optional[datetime]
    is_archived: bool
    tasting_notes: list[TastingNoteRead]
    # Lifecycle-active bags only (not finished, not cancelled), attached by the service.
    active_bag_count: int = 0
    remaining_weight_mg: int = 0
    # Display photo (Phase 3D), attached by the service; null when the coffee has none.
    primary_photo_id: Optional[int] = None
    photo_count: int = 0
    created_at: datetime
    updated_at: datetime


class CoffeeFacets(BaseModel):
    countries: list[str]
    processes: list[str]
    roast_levels: list[str]
    varieties: list[str]


class CoffeeWriteResult(CoffeeRead):
    warnings: list[ResponseWarning] = []


T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int
