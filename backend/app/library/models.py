"""Roaster, Coffee and CoffeeTastingNote tables.

Every CHECK also asserts the SQLite storage class (typeof) because SQLite's
flexible typing would otherwise accept e.g. the text '5' in an integer column.
The Alembic revision must carry exactly the same constraints and names.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.clock import utcnow
from app.core.validation import flag as _flag
from app.core.validation import int_range as _int_range
from app.core.validation import not_blank as _not_blank
from app.db.base import Base
from app.db.ownership import HasPublicId, WorkspaceOwned
from app.db.types import IdInteger, UTCDateTime


class Roaster(WorkspaceOwned, HasPublicId, Base):
    __tablename__ = "roaster"
    __table_args__ = (
        CheckConstraint(_not_blank("name"), name="name_not_blank"),
        CheckConstraint(_flag("is_favorite"), name="is_favorite_flag"),
        # Never reuse ids of deleted rows: ids are externally referenced.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    country: Mapped[Optional[str]] = mapped_column(String)
    city: Mapped[Optional[str]] = mapped_column(String)
    website: Mapped[Optional[str]] = mapped_column(String)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    is_favorite: Mapped[bool] = mapped_column(default=False, nullable=False)
    archived_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )

    @property
    def is_archived(self) -> bool:
        return self.archived_at is not None


class Coffee(WorkspaceOwned, HasPublicId, Base):
    __tablename__ = "coffee"
    __table_args__ = (
        CheckConstraint(_not_blank("name"), name="name_not_blank"),
        CheckConstraint(_int_range("enjoyment_rating", 1, 10), name="enjoyment_rating_range"),
        CheckConstraint(
            "repurchase IS NULL OR (typeof(repurchase)='text' "
            "AND repurchase IN ('yes','maybe','no'))",
            name="repurchase_values",
        ),
        CheckConstraint(_int_range("altitude_min_m", 0, 9000), name="altitude_min_m_range"),
        CheckConstraint(_int_range("altitude_max_m", 0, 9000), name="altitude_max_m_range"),
        CheckConstraint(
            "altitude_min_m IS NULL OR altitude_max_m IS NULL OR altitude_min_m <= altitude_max_m",
            name="altitude_order",
        ),
        CheckConstraint(_int_range("harvest_year", 1900, 2100), name="harvest_year_range"),
        CheckConstraint(_int_range("default_rest_days", 0, 365), name="default_rest_days_range"),
        CheckConstraint(_flag("is_favorite"), name="is_favorite_flag"),
        CheckConstraint(_flag("is_blend"), name="is_blend_flag"),
        CheckConstraint(
            "wishlist_note IS NULL OR wishlisted_at IS NOT NULL",
            name="wishlist_note_requires_wishlist",
        ),
        # Never reuse ids of deleted rows: ids are externally referenced.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    roaster_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("roaster.id", ondelete="RESTRICT"), index=True
    )
    name: Mapped[str] = mapped_column(String, nullable=False)
    country: Mapped[Optional[str]] = mapped_column(String)
    region: Mapped[Optional[str]] = mapped_column(String)
    farm: Mapped[Optional[str]] = mapped_column(String)
    producer: Mapped[Optional[str]] = mapped_column(String)
    cooperative: Mapped[Optional[str]] = mapped_column(String)
    lot: Mapped[Optional[str]] = mapped_column(String)
    variety: Mapped[Optional[str]] = mapped_column(String)
    process: Mapped[Optional[str]] = mapped_column(String)
    process_detail: Mapped[Optional[str]] = mapped_column(String)
    altitude_min_m: Mapped[Optional[int]] = mapped_column(Integer)
    altitude_max_m: Mapped[Optional[int]] = mapped_column(Integer)
    harvest_year: Mapped[Optional[int]] = mapped_column(Integer)
    harvest_note: Mapped[Optional[str]] = mapped_column(String)
    roast_level: Mapped[Optional[str]] = mapped_column(String)
    is_blend: Mapped[bool] = mapped_column(default=False, nullable=False)
    blend_description: Mapped[Optional[str]] = mapped_column(Text)
    roaster_description: Mapped[Optional[str]] = mapped_column(Text)
    personal_notes: Mapped[Optional[str]] = mapped_column(Text)
    default_rest_days: Mapped[Optional[int]] = mapped_column(Integer)
    enjoyment_rating: Mapped[Optional[int]] = mapped_column(Integer)
    repurchase: Mapped[Optional[str]] = mapped_column(String)
    is_favorite: Mapped[bool] = mapped_column(default=False, nullable=False)
    wishlisted_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    wishlist_note: Mapped[Optional[str]] = mapped_column(Text)
    archived_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )

    roaster: Mapped[Optional[Roaster]] = relationship()
    tasting_notes: Mapped[list["CoffeeTastingNote"]] = relationship(
        order_by="CoffeeTastingNote.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    @property
    def is_archived(self) -> bool:
        return self.archived_at is not None

    @property
    def is_wishlisted(self) -> bool:
        return self.wishlisted_at is not None


class CoffeeTastingNote(WorkspaceOwned, Base):
    __tablename__ = "coffee_tasting_note"
    __table_args__ = (
        UniqueConstraint("coffee_id", "position", name="uq_coffee_tasting_note_coffee_id_position"),
        CheckConstraint(_not_blank("note"), name="note_not_blank"),
        CheckConstraint("typeof(position)='integer' AND position >= 0", name="position_range"),
        # Never reuse ids of deleted rows: ids are externally referenced.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    coffee_id: Mapped[int] = mapped_column(
        ForeignKey("coffee.id", ondelete="CASCADE"), nullable=False
    )
    note: Mapped[str] = mapped_column(String, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
