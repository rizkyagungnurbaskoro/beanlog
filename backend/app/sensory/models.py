"""Sensory Journal, cupping and exploration tables (Phase 5, ADR-8).

One assessment model: every tasting experience that is not a Brewing Lab review is
a ``tasting`` row, whether it happened at home, in a cafe, at a roastery visit or
as a cupping sample. Brew reviews stay authoritative in ``brew_review``; the
journal is a read model over both (``app.sensory.journal``), so nothing is copied
and no experience is counted twice.

Scales (shared with ``brew_review``): intensities 0 (not perceived) .. 5 (very
intense), NULL = not assessed; ``balance`` 1..5 is a separate subjective judgement
of how well the attributes fit together; ``enjoyment`` 1..10 is personal liking.
None of these is a quality or SCA score.

Identity and history: ``coffee_label``/``roaster_label`` keep the names as recorded;
``coffee_id``/``roaster_id`` link to the catalogue when known (SET NULL if that record
is deleted, so the tasting survives with its recorded names).

Inventory: no table here touches the ledger. Tastings never deduct stock.
"""

from datetime import date, datetime
from typing import Optional

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.brewing.models import INTENSITY_MAX, MAX_DOSE_MG, MAX_WATER_MG, _in, _opt_text
from app.core.clock import utcnow
from app.db.base import Base
from app.db.ownership import HasPublicId, WorkspaceOwned
from app.db.types import IdInteger, IntFlag, UTCDateTime
from app.library.models import _flag, _int_range, _not_blank
from app.photos.models import CONTENT_TYPES, MAX_DIMENSION, MAX_PHOTO_BYTES, STORAGE_KEY_GLOB

TASTING_CONTEXTS = ("home", "cafe", "roastery", "cupping", "event", "other")
INTENSITY_FIELDS = ("aroma", "sweetness", "acidity", "body", "clarity", "bitterness", "astringency", "aftertaste")
CUPPING_STATUSES = ("draft", "completed")
VISIT_KINDS = ("roastery", "cafe", "festival", "cupping_event", "other")
MAX_STAGES = 6
MAX_VISIT_PHOTOS = 10

_TYPE_LIST = ",".join(f"'{t}'" for t in CONTENT_TYPES)


def _json_array(col: str) -> str:
    return f"typeof({col})='text' AND json_valid({col}) AND json_type({col})='array'"


class Visit(WorkspaceOwned, HasPublicId, Base):
    """A visit to a roastery, cafe, festival or cupping event. The venue is free text:
    a cafe is not a roaster; ``roaster_id`` links only when the venue IS a known roaster."""

    __tablename__ = "visit"
    __table_args__ = (
        CheckConstraint(_not_blank("venue_name"), name="venue_name_not_blank"),
        CheckConstraint(_in("kind", VISIT_KINDS), name="kind_values"),
        CheckConstraint(_int_range("enjoyment", 1, 10), name="enjoyment_range"),
        CheckConstraint(f"would_return IS NULL OR ({_flag('would_return')})", name="would_return_flag"),
        CheckConstraint(_flag("is_favorite"), name="is_favorite_flag"),
        *(CheckConstraint(_opt_text(c), name=f"{c}_not_blank") for c in ("city", "country", "address", "website", "notes")),
        Index("ix_visit_visited_on", "visited_on"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    venue_name: Mapped[str] = mapped_column(String, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    roaster_id: Mapped[Optional[int]] = mapped_column(ForeignKey("roaster.id", ondelete="SET NULL"), index=True)
    visited_on: Mapped[date] = mapped_column(Date, nullable=False)
    city: Mapped[Optional[str]] = mapped_column(String)
    country: Mapped[Optional[str]] = mapped_column(String)
    address: Mapped[Optional[str]] = mapped_column(Text)
    website: Mapped[Optional[str]] = mapped_column(String)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    enjoyment: Mapped[Optional[int]] = mapped_column(Integer)
    would_return: Mapped[Optional[bool]] = mapped_column(IntFlag())
    is_favorite: Mapped[bool] = mapped_column(IntFlag(), nullable=False, default=False)
    archived_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow)


class CuppingSession(WorkspaceOwned, HasPublicId, Base):
    """A personal cupping table. Samples are ``tasting`` rows (context 'cupping').
    Draft: samples can be added and removed. Completed: samples are fixed (trigger)
    but their observations stay editable. Blind mode hides sample identity in the API
    until ``revealed_at`` is set; it is a personal aid, not a secure protocol."""

    __tablename__ = "cupping_session"
    __table_args__ = (
        CheckConstraint(_not_blank("title"), name="title_not_blank"),
        CheckConstraint(_in("status", CUPPING_STATUSES), name="status_values"),
        CheckConstraint("(status='completed') = (completed_at IS NOT NULL)", name="completed_at_status"),
        CheckConstraint(_flag("blind"), name="blind_flag"),
        CheckConstraint("revealed_at IS NULL OR blind = 1", name="revealed_needs_blind"),
        CheckConstraint(f"dose_mg IS NULL OR (typeof(dose_mg)='integer' AND dose_mg BETWEEN 1 AND {MAX_DOSE_MG})", name="dose_range"),
        CheckConstraint(f"water_mg IS NULL OR (typeof(water_mg)='integer' AND water_mg BETWEEN 1 AND {MAX_WATER_MG})", name="water_range"),
        CheckConstraint(_int_range("water_temp_c", 0, 100), name="water_temp_range"),
        *(CheckConstraint(_opt_text(c), name=f"{c}_not_blank") for c in ("location", "purpose", "notes", "grind_setting", "prep_notes", "conclusion")),
        Index("ix_cupping_session_held_at", "held_at"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    title: Mapped[str] = mapped_column(String, nullable=False)
    held_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    location: Mapped[Optional[str]] = mapped_column(String)
    visit_id: Mapped[Optional[int]] = mapped_column(ForeignKey("visit.id", ondelete="RESTRICT"), index=True)
    purpose: Mapped[Optional[str]] = mapped_column(Text)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    blind: Mapped[bool] = mapped_column(IntFlag(), nullable=False, default=False)
    revealed_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    dose_mg: Mapped[Optional[int]] = mapped_column(Integer)
    water_mg: Mapped[Optional[int]] = mapped_column(Integer)
    water_temp_c: Mapped[Optional[int]] = mapped_column(Integer)
    grind_setting: Mapped[Optional[str]] = mapped_column(String)
    prep_notes: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String, nullable=False, default="draft")
    completed_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    conclusion: Mapped[Optional[str]] = mapped_column(Text)
    archived_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow)


class Tasting(WorkspaceOwned, HasPublicId, Base):
    """One tasting experience outside the Brewing Lab (see module docstring)."""

    __tablename__ = "tasting"
    __table_args__ = (
        CheckConstraint(_in("context", TASTING_CONTEXTS), name="context_values"),
        *(CheckConstraint(_int_range(c, 0, INTENSITY_MAX), name=f"{c}_range") for c in INTENSITY_FIELDS),
        CheckConstraint(_int_range("balance", 1, 5), name="balance_range"),
        CheckConstraint(_int_range("enjoyment", 1, 10), name="enjoyment_range"),
        CheckConstraint(_json_array("observed_notes"), name="observed_notes_json"),
        CheckConstraint(_json_array("stages"), name="stages_json"),
        CheckConstraint(f"json_array_length(stages) <= {MAX_STAGES}", name="stages_count"),
        CheckConstraint(f"would_repeat IS NULL OR ({_flag('would_repeat')})", name="would_repeat_flag"),
        CheckConstraint(f"would_buy IS NULL OR ({_flag('would_buy')})", name="would_buy_flag"),
        CheckConstraint(_flag("purchased"), name="purchased_flag"),
        CheckConstraint(_flag("time_known"), name="time_known_flag"),
        CheckConstraint(_flag("is_preferred"), name="is_preferred_flag"),
        CheckConstraint(
            "(cupping_session_id IS NULL) = (sample_label IS NULL)"
            " AND (cupping_session_id IS NULL OR context='cupping')"
            " AND (cupping_session_id IS NOT NULL OR is_preferred = 0)",
            name="cupping_sample",
        ),
        *(
            CheckConstraint(_opt_text(c), name=f"{c}_not_blank")
            for c in ("coffee_label", "roaster_label", "sample_label", "method", "preparation", "notes")
        ),
        UniqueConstraint("cupping_session_id", "sample_label", name="uq_tasting_cupping_sample_label"),
        Index("uq_tasting_one_preferred_sample", "cupping_session_id", unique=True, sqlite_where=text("is_preferred = 1")),
        Index("ix_tasting_tasted_at", "tasted_at"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    tasted_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    time_known: Mapped[bool] = mapped_column(IntFlag(), nullable=False, default=False)
    context: Mapped[str] = mapped_column(String, nullable=False)
    coffee_id: Mapped[Optional[int]] = mapped_column(ForeignKey("coffee.id", ondelete="SET NULL"), index=True)
    roaster_id: Mapped[Optional[int]] = mapped_column(ForeignKey("roaster.id", ondelete="SET NULL"), index=True)
    coffee_label: Mapped[Optional[str]] = mapped_column(String)
    roaster_label: Mapped[Optional[str]] = mapped_column(String)
    visit_id: Mapped[Optional[int]] = mapped_column(ForeignKey("visit.id", ondelete="RESTRICT"), index=True)
    cupping_session_id: Mapped[Optional[int]] = mapped_column(ForeignKey("cupping_session.id", ondelete="CASCADE"), index=True)
    sample_label: Mapped[Optional[str]] = mapped_column(String)
    sample_position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_preferred: Mapped[bool] = mapped_column(IntFlag(), nullable=False, default=False)
    method: Mapped[Optional[str]] = mapped_column(String)
    preparation: Mapped[Optional[str]] = mapped_column(Text)
    aroma: Mapped[Optional[int]] = mapped_column(Integer)
    sweetness: Mapped[Optional[int]] = mapped_column(Integer)
    acidity: Mapped[Optional[int]] = mapped_column(Integer)
    body: Mapped[Optional[int]] = mapped_column(Integer)
    clarity: Mapped[Optional[int]] = mapped_column(Integer)
    bitterness: Mapped[Optional[int]] = mapped_column(Integer)
    astringency: Mapped[Optional[int]] = mapped_column(Integer)
    aftertaste: Mapped[Optional[int]] = mapped_column(Integer)
    balance: Mapped[Optional[int]] = mapped_column(Integer)
    enjoyment: Mapped[Optional[int]] = mapped_column(Integer)
    observed_notes: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    stages: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    notes: Mapped[Optional[str]] = mapped_column(Text)
    would_repeat: Mapped[Optional[bool]] = mapped_column(IntFlag())
    would_buy: Mapped[Optional[bool]] = mapped_column(IntFlag())
    purchased: Mapped[bool] = mapped_column(IntFlag(), nullable=False, default=False)
    archived_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow)


class VisitPhoto(WorkspaceOwned, HasPublicId, Base):
    """A photo of a visit. Same storage, limits and validation as coffee photos
    (shared ``app.photos.storage``); the maintenance report counts both tables."""

    __tablename__ = "visit_photo"
    __table_args__ = (
        CheckConstraint(f"content_type IN ({_TYPE_LIST})", name="content_type_values"),
        CheckConstraint(
            f"typeof(storage_key)='text' AND storage_key GLOB '{STORAGE_KEY_GLOB}' "
            "AND substr(storage_key, 34) IN ('jpg','png','webp')",
            name="storage_key_format",
        ),
        CheckConstraint(f"typeof(byte_size)='integer' AND byte_size BETWEEN 1 AND {MAX_PHOTO_BYTES}", name="byte_size_range"),
        CheckConstraint(
            f"typeof(width)='integer' AND width BETWEEN 1 AND {MAX_DIMENSION} "
            f"AND typeof(height)='integer' AND height BETWEEN 1 AND {MAX_DIMENSION}",
            name="dimensions_range",
        ),
        CheckConstraint("typeof(sha256)='text' AND length(sha256)=64 AND sha256 NOT GLOB '*[^0-9a-f]*'", name="sha256_format"),
        CheckConstraint("typeof(position)='integer' AND position >= 0", name="position_range"),
        CheckConstraint(_opt_text("caption"), name="caption_not_blank"),
        CheckConstraint(_opt_text("original_filename"), name="original_filename_not_blank"),
        UniqueConstraint("storage_key", name="uq_visit_photo_storage_key"),
        UniqueConstraint("visit_id", "sha256", name="uq_visit_photo_visit_sha256"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    visit_id: Mapped[int] = mapped_column(ForeignKey("visit.id", ondelete="CASCADE"), nullable=False, index=True)
    caption: Mapped[Optional[str]] = mapped_column(String)
    storage_key: Mapped[str] = mapped_column(String, nullable=False)
    content_type: Mapped[str] = mapped_column(String, nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String, nullable=False)
    original_filename: Mapped[Optional[str]] = mapped_column(String)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
