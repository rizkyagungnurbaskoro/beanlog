"""CoffeeBag, InventoryEvent and IdempotencyKey tables.

Weights are integer milligrams. A bag's balance is the sum of its events'
``delta_mg``; the ledger is append-only and protected by SQLite triggers that
live only in the Alembic revision (create_all does not create them).
Every CHECK also asserts the SQLite storage class (typeof). The Alembic
revision must carry exactly the same constraint, index and trigger names.
"""

from datetime import date, datetime
from typing import Optional

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.clock import utcnow
from app.db.base import Base
from app.db.ownership import HasPublicId, WorkspaceOwned
from app.db.types import IdInteger, UTCDateTime
from app.library.models import _int_range, _not_blank

MAX_WEIGHT_MG = 50_000_000  # 50 kg: per event, per purchase and per bag balance
MAX_PRICE_MINOR = 10**13
EVENT_TYPES = (
    "purchase",
    "consumption",
    "discard",
    "adjustment",
    "correction",
    "cancellation",
)


def _date_text(col: str) -> str:
    return f"{col} IS NULL OR (typeof({col})='text' AND date({col},'+0 days') IS {col})"


_EVENT_TYPE_LIST = ",".join(f"'{t}'" for t in EVENT_TYPES)


class CoffeeBag(WorkspaceOwned, HasPublicId, Base):
    __tablename__ = "coffee_bag"
    __table_args__ = (
        CheckConstraint(
            f"typeof(purchased_weight_mg)='integer' "
            f"AND purchased_weight_mg BETWEEN 1 AND {MAX_WEIGHT_MG}",
            name="purchased_weight_mg_range",
        ),
        CheckConstraint(_date_text("purchased_on"), name="purchased_on_date"),
        CheckConstraint(_date_text("roast_date"), name="roast_date_date"),
        CheckConstraint(_date_text("opened_on"), name="opened_on_date"),
        CheckConstraint(_int_range("rest_days", 0, 365), name="rest_days_range"),
        CheckConstraint(_int_range("price_minor", 0, MAX_PRICE_MINOR), name="price_minor_range"),
        CheckConstraint(
            "currency IS NULL OR (typeof(currency)='text' AND length(currency)=3 "
            "AND currency GLOB '[A-Z][A-Z][A-Z]')",
            name="currency_format",
        ),
        CheckConstraint(
            "(price_minor IS NULL) = (currency IS NULL)", name="price_currency_pair"
        ),
        CheckConstraint(f"notes IS NULL OR ({_not_blank('notes')})", name="notes_not_blank"),
        CheckConstraint(
            "opened_on IS NULL OR roast_date IS NULL OR opened_on >= roast_date",
            name="opened_after_roast",
        ),
        CheckConstraint(
            "finished_at IS NULL OR cancelled_at IS NULL", name="not_finished_and_cancelled"
        ),
        # Never reuse ids of deleted rows: ids are externally referenced.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    coffee_id: Mapped[int] = mapped_column(
        ForeignKey("coffee.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    purchased_weight_mg: Mapped[int] = mapped_column(Integer, nullable=False)
    purchased_on: Mapped[Optional[date]] = mapped_column(Date)
    roast_date: Mapped[Optional[date]] = mapped_column(Date)
    opened_on: Mapped[Optional[date]] = mapped_column(Date)
    rest_days: Mapped[Optional[int]] = mapped_column(Integer)
    # Up to MAX_PRICE_MINOR (> 2**31): bigint on PostgreSQL; SQLite INTEGER is 64-bit already.
    price_minor: Mapped[Optional[int]] = mapped_column(Integer().with_variant(BigInteger(), "postgresql"))
    currency: Mapped[Optional[str]] = mapped_column(String)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    finished_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class InventoryEvent(WorkspaceOwned, HasPublicId, Base):
    __tablename__ = "inventory_event"
    __table_args__ = (
        CheckConstraint(f"event_type IN ({_EVENT_TYPE_LIST})", name="event_type_values"),
        CheckConstraint(
            f"typeof(delta_mg)='integer' AND ABS(delta_mg)<={MAX_WEIGHT_MG} AND delta_mg<>0",
            name="delta_mg_range",
        ),
        CheckConstraint(
            "CASE event_type WHEN 'purchase' THEN delta_mg>0 "
            "WHEN 'consumption' THEN delta_mg<0 "
            "WHEN 'discard' THEN delta_mg<0 "
            "WHEN 'cancellation' THEN delta_mg<0 "
            "ELSE 1 END",
            name="delta_mg_sign",
        ),
        CheckConstraint(
            "(event_type='correction') = (corrects_event_id IS NOT NULL)",
            name="correction_link",
        ),
        CheckConstraint(
            f"event_type NOT IN ('adjustment','correction') OR ({_not_blank('reason')})",
            name="reason_required",
        ),
        CheckConstraint("reason IS NULL OR typeof(reason)='text'", name="reason_text"),
        Index(
            "uq_inventory_event_one_purchase",
            "bag_id",
            unique=True,
            sqlite_where=text("event_type = 'purchase'"),
        ),
        Index(
            "ix_inventory_event_corrects_event_id",
            "corrects_event_id",
            sqlite_where=text("corrects_event_id IS NOT NULL"),
        ),
        # Never reuse ids of deleted rows: ids are externally referenced.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    bag_id: Mapped[int] = mapped_column(
        ForeignKey("coffee_bag.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String, nullable=False)
    delta_mg: Mapped[int] = mapped_column(Integer, nullable=False)
    # Self-FK keeps the default NO ACTION (RESTRICT would block in-statement checks).
    corrects_event_id: Mapped[Optional[int]] = mapped_column(ForeignKey("inventory_event.id"))
    reason: Mapped[Optional[str]] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


class IdempotencyKey(WorkspaceOwned, Base):
    """Stored response of a completed write, replayed for a repeated key. Kept indefinitely."""

    __tablename__ = "idempotency_key"
    __table_args__ = (
        CheckConstraint(
            "typeof(key)='text' AND length(key) BETWEEN 8 AND 64 "
            "AND key NOT GLOB '*[^A-Za-z0-9_-]*'",
            name="key_format",
        ),
        CheckConstraint(
            "typeof(request_hash)='text' AND length(request_hash)=64", name="request_hash_length"
        ),
        CheckConstraint(
            "typeof(status_code)='integer' AND status_code BETWEEN 200 AND 299",
            name="status_code_range",
        ),
    )

    # Keys are scoped to a workspace (ADR-10): one workspace can never replay, or
    # learn about, another workspace's stored response.
    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspace.id", ondelete="RESTRICT"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String, primary_key=True)
    operation: Mapped[str] = mapped_column(String, nullable=False)
    request_hash: Mapped[str] = mapped_column(String, nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
