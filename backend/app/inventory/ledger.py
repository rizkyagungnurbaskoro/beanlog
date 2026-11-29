"""Append-only bag ledger operations.

Every function requires an active ``write_transaction`` (``require_write``),
only flushes and never commits, so a caller (a bag use case now, a brew
session later) composes several of them inside one transaction. Rules are
checked here first with domain errors; the SQLite triggers are the backstop.
"""

from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import ConflictError, DomainValidationError, NotFoundError
from app.db.session import require_write
from app.inventory.models import MAX_WEIGHT_MG, CoffeeBag, InventoryEvent

MAX_FUTURE = timedelta(days=1)
_CORRECTABLE = ("consumption", "discard", "adjustment")
_DISPOSITION_EVENT = {"consumed": "consumption", "discarded": "discard", "adjusted": "adjustment"}


def field_error(field: str, code: str, message: str) -> dict[str, str]:
    return {"in": "body", "field": field, "code": code, "message": message}


def bag_remaining_mg(db: Session, bag_id: int) -> int:
    """The bag's balance: always the SUM of its events, never stored."""
    return int(
        db.scalar(
            select(func.coalesce(func.sum(InventoryEvent.delta_mg), 0)).where(
                InventoryEvent.bag_id == bag_id
            )
        )
        or 0
    )


def get_bag(db: Session, bag_id: int) -> CoffeeBag:
    bag = db.get(CoffeeBag, bag_id)
    if bag is None:
        raise NotFoundError("Bag")
    return bag


def assert_not_cancelled(bag: CoffeeBag) -> None:
    if bag.cancelled_at is not None:
        raise ConflictError("bag_cancelled", "This bag was cancelled and is read-only.")


def assert_accepts_events(bag: CoffeeBag) -> None:
    assert_not_cancelled(bag)
    if bag.finished_at is not None:
        raise ConflictError("bag_finished", "This bag is finished; reopen it first.")


def _resolve_occurred_at(occurred_at: Optional[datetime]) -> datetime:
    now = clock.utcnow()
    if occurred_at is None:
        return now
    if occurred_at.tzinfo is None or occurred_at.utcoffset() is None:
        raise DomainValidationError(
            [field_error("occurred_at", "timezone_required", "Timestamp needs a timezone.")]
        )
    if occurred_at > now + MAX_FUTURE:
        raise DomainValidationError(
            [field_error("occurred_at", "date_in_future", "Timestamp is too far in the future.")]
        )
    return occurred_at


def check_balance(db: Session, bag_id: int, delta_mg: int) -> None:
    balance = bag_remaining_mg(db, bag_id)
    if balance + delta_mg < 0:
        raise ConflictError("insufficient_stock", "The bag does not have enough coffee left.")
    if balance + delta_mg > MAX_WEIGHT_MG:
        raise ConflictError("stock_limit_exceeded", "A bag cannot hold more than 50 kg.")


def _insert_event(
    db: Session,
    bag_id: int,
    event_type: str,
    delta_mg: int,
    reason: Optional[str],
    occurred_at: datetime,
    corrects_event_id: Optional[int] = None,
) -> InventoryEvent:
    event = InventoryEvent(
        bag_id=bag_id,
        event_type=event_type,
        delta_mg=delta_mg,
        reason=reason,
        corrects_event_id=corrects_event_id,
        occurred_at=occurred_at,
        created_at=clock.utcnow(),
    )
    db.add(event)
    db.flush()
    return event


def _require_reason(reason: Optional[str]) -> str:
    if reason is None:
        raise DomainValidationError(
            [field_error("reason", "reason_required", "A reason is required.")]
        )
    return reason


def add_purchase(db: Session, bag: CoffeeBag) -> InventoryEvent:
    """The one purchase event of a freshly inserted (flushed) bag."""
    require_write(db)
    return _insert_event(
        db, bag.id, "purchase", bag.purchased_weight_mg, None, clock.utcnow()
    )


def _record_removal(
    db: Session,
    event_type: str,
    bag_id: int,
    weight_mg: int,
    reason: Optional[str],
    occurred_at: Optional[datetime],
) -> InventoryEvent:
    require_write(db)
    when = _resolve_occurred_at(occurred_at)
    assert_accepts_events(get_bag(db, bag_id))
    check_balance(db, bag_id, -weight_mg)
    return _insert_event(db, bag_id, event_type, -weight_mg, reason, when)


def record_consumption(
    db: Session,
    bag_id: int,
    weight_mg: int,
    reason: Optional[str] = None,
    occurred_at: Optional[datetime] = None,
) -> InventoryEvent:
    return _record_removal(db, "consumption", bag_id, weight_mg, reason, occurred_at)


def record_discard(
    db: Session,
    bag_id: int,
    weight_mg: int,
    reason: Optional[str] = None,
    occurred_at: Optional[datetime] = None,
) -> InventoryEvent:
    return _record_removal(db, "discard", bag_id, weight_mg, reason, occurred_at)


def record_adjustment(
    db: Session,
    bag_id: int,
    delta_mg: int,
    reason: Optional[str],
    occurred_at: Optional[datetime] = None,
) -> InventoryEvent:
    require_write(db)
    when = _resolve_occurred_at(occurred_at)
    text = _require_reason(reason)
    assert_accepts_events(get_bag(db, bag_id))
    check_balance(db, bag_id, delta_mg)
    return _insert_event(db, bag_id, "adjustment", delta_mg, text, when)


def record_correction(
    db: Session,
    bag_id: int,
    event_id: int,
    delta_mg: int,
    reason: Optional[str],
    occurred_at: Optional[datetime] = None,
) -> InventoryEvent:
    """Amend a consumption/discard/adjustment without rewriting history.

    The target's effective delta (original + all corrections) keeps its sign
    (zero, a full reversal, is fine) and stays within the per-event limit.
    """
    require_write(db)
    when = _resolve_occurred_at(occurred_at)
    text = _require_reason(reason)
    bag = get_bag(db, bag_id)
    target = db.get(InventoryEvent, event_id)
    if target is None or target.bag_id != bag_id:
        raise NotFoundError("Event")
    assert_accepts_events(bag)
    if target.event_type not in _CORRECTABLE:
        raise ConflictError(
            "invalid_correction", "Only consumption, discard and adjustment events can be corrected."
        )
    prior = db.scalar(
        select(func.coalesce(func.sum(InventoryEvent.delta_mg), 0)).where(
            InventoryEvent.corrects_event_id == event_id
        )
    )
    effective = target.delta_mg + int(prior or 0) + delta_mg
    if effective * target.delta_mg < 0 or abs(effective) > MAX_WEIGHT_MG:
        raise ConflictError(
            "invalid_correction", "The correction would flip the event's direction or exceed limits."
        )
    check_balance(db, bag_id, delta_mg)
    return _insert_event(db, bag_id, "correction", delta_mg, text, when, event_id)


def open_bag(db: Session, bag: CoffeeBag) -> None:
    """Persist an opened_on change already set on ``bag``."""
    require_write(db)
    bag.updated_at = clock.utcnow()
    db.flush()


def finish_bag(
    db: Session, bag_id: int, disposition: Optional[str], reason: Optional[str]
) -> list[InventoryEvent]:
    """Close a bag. Leftover stock needs a disposition, which writes one event first."""
    require_write(db)
    bag = get_bag(db, bag_id)
    assert_accepts_events(bag)
    remaining = bag_remaining_mg(db, bag_id)
    events: list[InventoryEvent] = []
    if remaining == 0:
        if reason is not None:
            raise DomainValidationError(
                [
                    field_error(
                        "reason",
                        "reason_not_applicable",
                        "No inventory event is written for an empty bag; a reason cannot be stored.",
                    )
                ]
            )
        if disposition is not None:
            raise DomainValidationError(
                [
                    field_error(
                        "disposition",
                        "disposition_not_applicable",
                        "The bag is empty; no disposition is needed.",
                    )
                ]
            )
    else:
        if disposition is None:
            raise ConflictError(
                "finish_requires_disposition",
                "The bag still has coffee; say whether it was consumed, discarded or adjusted.",
            )
        if disposition == "adjusted":
            reason = _require_reason(reason)
        events.append(
            _insert_event(
                db, bag_id, _DISPOSITION_EVENT[disposition], -remaining, reason, clock.utcnow()
            )
        )
    now = clock.utcnow()
    bag.finished_at = now
    bag.updated_at = now
    db.flush()
    return events


def reopen_bag(
    db: Session, bag_id: int, restore_weight_mg: Optional[int], reason: Optional[str]
) -> list[InventoryEvent]:
    """Reopen a finished bag with zero stock, or restore ``restore_weight_mg`` via a
    positive adjustment. The previous ``finished_at`` is not audited."""
    require_write(db)
    bag = get_bag(db, bag_id)
    assert_not_cancelled(bag)
    if bag.finished_at is None:
        raise ConflictError("bag_not_finished", "Only a finished bag can be reopened.")
    if restore_weight_mg is None and reason is not None:
        raise DomainValidationError(
            [
                field_error(
                    "reason",
                    "reason_not_applicable",
                    "A reason is only stored when stock is restored.",
                )
            ]
        )
    text = _require_reason(reason) if restore_weight_mg is not None else None
    bag.finished_at = None
    bag.updated_at = clock.utcnow()
    db.flush()
    if restore_weight_mg is None:
        return []
    check_balance(db, bag_id, restore_weight_mg)
    return [_insert_event(db, bag_id, "adjustment", restore_weight_mg, text, clock.utcnow())]


def cancel_bag(db: Session, bag_id: int, reason: Optional[str]) -> InventoryEvent:
    """Cancel a never-used purchase (wrongly entered bag). Permanent."""
    require_write(db)
    bag = get_bag(db, bag_id)
    assert_not_cancelled(bag)
    event_count = db.scalar(
        select(func.count()).select_from(InventoryEvent).where(InventoryEvent.bag_id == bag_id)
    )
    if bag.finished_at is not None or bag.opened_on is not None or event_count != 1:
        raise ConflictError(
            "cancellation_not_allowed",
            "Only an active, unopened bag with no other activity can be cancelled.",
        )
    now = clock.utcnow()
    event = _insert_event(db, bag_id, "cancellation", -bag.purchased_weight_mg, reason, now)
    bag.cancelled_at = now
    bag.updated_at = now
    db.flush()
    return event
