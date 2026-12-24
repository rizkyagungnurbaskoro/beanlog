"""Bag use cases. Each ledger-changing call is ONE write transaction opened before the
first read (see ``write_transaction``); validation happens here, triggers are the backstop.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any, Optional

from fastapi.responses import Response
from sqlalchemy import Select, case, func, select
from sqlalchemy.orm import Session, aliased, joinedload

from app.brewing.models import BrewSession
from app.core import clock
from app.core.errors import ConflictError, DomainValidationError, NotFoundError, guarded
from app.db.ownership import exists_in
from app.db.session import write_transaction
from app.inventory import freshness, ledger
from app.inventory.idempotency import run_idempotent
from app.inventory.models import CoffeeBag, InventoryEvent
from app.inventory.money import CURRENCIES, MoneyError, format_price, parse_price
from app.inventory.schemas import (
    InventorySummary,
    AdjustmentCreate,
    BagCancel,
    BagCreate,
    BagCreateResult,
    BagFinish,
    BagOpen,
    BagOperationResult,
    BagRead,
    BagReopen,
    BagUpdate,
    BagWriteResult,
    CoffeeSummary,
    ConsumptionCreate,
    CorrectionCreate,
    DiscardCreate,
    EventRead,
    FreshnessRead,
)
from app.library.models import Coffee
from app.photos.models import CoffeePhoto
from app.library.schemas import ResponseWarning

_CORRECTABLE = ("consumption", "discard", "adjustment")
_DATE_MESSAGES = {
    "date_in_future": "Date is too far in the future.",
    "opened_before_roast": "Opened date is before the roast date.",
    "roast_after_purchase": "Roast date is after the purchase date.",
    "roast_long_before_purchase": "Roast date is more than a year before the purchase date.",
    "opened_before_purchase": "Opened date is before the purchase date.",
}


# --- read models ------------------------------------------------------------


def _bag_select() -> Select[Any]:
    remaining = (
        select(func.coalesce(func.sum(InventoryEvent.delta_mg), 0))
        .where(InventoryEvent.bag_id == CoffeeBag.id)
        .correlate(CoffeeBag)
        .scalar_subquery()
    )
    others = (
        # "others" = usage events (consumption/discard): only these imply the bag was opened.
        # Positive adjustments and cancellations do not.
        select(func.count())
        .where(
            InventoryEvent.bag_id == CoffeeBag.id,
            InventoryEvent.event_type.in_(("consumption", "discard")),
        )
        .correlate(CoffeeBag)
        .scalar_subquery()
    )
    photo = (
        select(CoffeePhoto.id)
        .where(CoffeePhoto.coffee_id == CoffeeBag.coffee_id, CoffeePhoto.is_primary.is_(True))
        .correlate(CoffeeBag)
        .scalar_subquery()
    )
    return (
        select(
            CoffeeBag, Coffee, remaining.label("remaining"), others.label("others"),
            photo.label("photo"),
        )
        .join(Coffee, Coffee.id == CoffeeBag.coffee_id)
        .options(joinedload(Coffee.roaster))
    )  # fmt: skip


def _to_read(row: Any) -> BagRead:
    bag, coffee, remaining, others, photo = row
    fresh = freshness.derive_freshness(
        bag.roast_date, bag.rest_days, coffee.default_rest_days, clock.local_today()
    )
    return BagRead(
        id=bag.id,
        coffee=CoffeeSummary(
            id=coffee.id, name=coffee.name, roaster_id=coffee.roaster_id,
            is_archived=coffee.archived_at is not None,
            roaster_name=coffee.roaster.name if coffee.roaster is not None else None,
            primary_photo_id=photo,
            country=coffee.country,
        ),
        purchased_weight_mg=bag.purchased_weight_mg,
        remaining_weight_mg=int(remaining),
        status=freshness.bag_status(bag.finished_at, bag.cancelled_at),
        opening_state=freshness.opening_state(bag.opened_on, others > 0),
        purchased_on=bag.purchased_on,
        roast_date=bag.roast_date,
        opened_on=bag.opened_on,
        rest_days=bag.rest_days,
        price=None if bag.price_minor is None else format_price(bag.price_minor, bag.currency),
        price_minor=bag.price_minor,
        currency=bag.currency,
        notes=bag.notes,
        finished_at=bag.finished_at,
        cancelled_at=bag.cancelled_at,
        freshness=FreshnessRead(**fresh.__dict__),
        created_at=bag.created_at,
        updated_at=bag.updated_at,
    )  # fmt: skip


def read_bag(db: Session, bag_id: int) -> BagRead:
    row = db.execute(_bag_select().where(CoffeeBag.id == bag_id)).first()
    if row is None:
        raise NotFoundError("Bag")
    return _to_read(row)


def read_bags(db: Session, bag_ids: list[int]) -> dict[int, BagRead]:
    """``read_bag`` for many bags in one query."""
    if not bag_ids:
        return {}
    rows = db.execute(_bag_select().where(CoffeeBag.id.in_(bag_ids))).all()
    found = {r.id: r for r in map(_to_read, rows)}
    if len(found) < len(set(bag_ids)):
        raise NotFoundError("Bag")
    return found


def _event_select() -> Select[Any]:
    corr = aliased(InventoryEvent)
    corrections = (
        select(func.coalesce(func.sum(corr.delta_mg), 0))
        .where(corr.corrects_event_id == InventoryEvent.id)
        .correlate(InventoryEvent)
        .scalar_subquery()
    )
    effective = case(
        (InventoryEvent.event_type.in_(_CORRECTABLE), InventoryEvent.delta_mg + corrections),
        else_=None,
    )
    brew = (
        select(BrewSession.id)
        .where(
            BrewSession.consumption_event_id
            == func.coalesce(InventoryEvent.corrects_event_id, InventoryEvent.id)
        )
        .correlate(InventoryEvent)
        .scalar_subquery()
    )
    return select(InventoryEvent, effective.label("effective"), brew.label("brew"))


def _to_event(row: Any) -> EventRead:
    event, effective, brew = row
    return EventRead.model_validate(event).model_copy(
        update={"effective_delta_mg": effective, "brew_session_id": brew}
    )


def _read_events(db: Session, events: list[InventoryEvent]) -> list[EventRead]:
    if not events:
        return []
    rows = db.execute(
        _event_select().where(InventoryEvent.id.in_([e.id for e in events])).order_by(InventoryEvent.id)
    ).all()
    return [_to_event(r) for r in rows]


# --- validation helpers -----------------------------------------------------


def _error(field: str, code: str, message: str) -> dict[str, str]:
    return ledger.field_error(field, code, message)


def _price_fields(price: Optional[str], currency: Optional[str]) -> tuple[Optional[int], Optional[str]]:
    if price is None and currency is None:
        return None, None
    if price is None or currency is None:
        raise DomainValidationError(
            [_error("price", "price_currency_pair", "Price and currency must be given together.")]
        )
    if currency not in CURRENCIES:
        raise DomainValidationError(
            [_error("currency", "unsupported_currency", "Unsupported currency.")]
        )
    try:
        return parse_price(price, currency), currency
    except MoneyError as exc:
        raise DomainValidationError([_error("price", "invalid_price", str(exc))]) from None


def _date_checks(
    purchased_on: Optional[date],
    roast_date: Optional[date],
    opened_on: Optional[date],
    touched: Optional[set[str]] = None,
) -> list[ResponseWarning]:
    errors, warnings = freshness.date_problems(
        purchased_on, roast_date, opened_on, clock.local_today()
    )
    if errors:
        raise DomainValidationError([_error(f, c, _DATE_MESSAGES[c]) for f, c in errors])
    return [
        ResponseWarning(code=c, detail=_DATE_MESSAGES[c])
        for f, c in warnings
        if touched is None or f in touched
    ]


def _keyed(
    db: Session,
    key: str,
    operation: str,
    path: dict[str, int],
    body: Any,
    status_code: int,
    handler: Callable[[], Any],
) -> Response:
    return run_idempotent(
        db, key=key, operation=operation, path=path, body=body,
        status_code=status_code, handler=handler,
    )  # fmt: skip


def _operation_result(
    db: Session, bag_id: int, events: list[InventoryEvent]
) -> BagOperationResult:
    return BagOperationResult(bag=read_bag(db, bag_id), events=_read_events(db, events))


# --- bags -------------------------------------------------------------------


def create_bag_in_transaction(
    db: Session, coffee_id: int, data: BagCreate, *, public_id: Optional[str] = None
) -> BagCreateResult:
    """Register a bag and its purchase event inside the caller's ``write_transaction``
    (the HTTP route wraps it in ``run_idempotent``; sync operations in their own log)."""
    coffee = db.get(Coffee, coffee_id)
    if coffee is None:
        raise NotFoundError("Coffee")
    if coffee.archived_at is not None:
        raise ConflictError("coffee_archived", "The coffee is archived; restore it first.")
    price_minor, currency = _price_fields(data.price, data.currency)
    warnings = _date_checks(data.purchased_on, data.roast_date, data.opened_on)
    now = clock.utcnow()
    bag = CoffeeBag(
        coffee_id=coffee_id,
        purchased_weight_mg=data.purchased_weight_mg,
        purchased_on=data.purchased_on,
        roast_date=data.roast_date,
        opened_on=data.opened_on,
        rest_days=data.rest_days,
        price_minor=price_minor,
        currency=currency,
        notes=data.notes,
        created_at=now,
        updated_at=now,
    )
    if public_id is not None:
        bag.public_id = public_id
    db.add(bag)
    db.flush()
    purchase = ledger.add_purchase(db, bag)
    cleared = data.clear_wishlist and coffee.wishlisted_at is not None
    if cleared:
        coffee.wishlisted_at = None
        coffee.wishlist_note = None
        coffee.updated_at = now
        db.flush()
    result = _operation_result(db, bag.id, [purchase])
    return BagCreateResult(
        bag=result.bag, events=result.events, warnings=warnings, wishlist_cleared=bool(cleared)
    )


def create_bag(db: Session, key: str, coffee_id: int, data: BagCreate) -> Response:
    return _keyed(
        db, key, "bag.create", {"coffee_id": coffee_id}, data, 201,
        lambda: create_bag_in_transaction(db, coffee_id, data),
    )  # fmt: skip


def get_bag(db: Session, bag_id: int) -> BagRead:
    return read_bag(db, bag_id)


def update_bag(db: Session, bag_id: int, data: BagUpdate) -> BagWriteResult:
    with write_transaction(db), guarded(db):
        return update_bag_in_transaction(db, bag_id, data)


def update_bag_in_transaction(db: Session, bag_id: int, data: BagUpdate) -> BagWriteResult:
    fields = data.model_fields_set
    bag = ledger.get_bag(db, bag_id)
    ledger.assert_not_cancelled(bag)
    changes: dict[str, Any] = {
        k: getattr(data, k) for k in fields if k not in ("price", "currency")
    }
    if fields & {"price", "currency"}:
        if not {"price", "currency"} <= fields:
            raise DomainValidationError(
                [_error("price", "price_currency_pair", "Send price and currency together.")]
            )
        changes["price_minor"], changes["currency"] = _price_fields(data.price, data.currency)
    if "opened_on" in fields and data.opened_on is None and bag.opened_on is not None:
        raise DomainValidationError(
            [
                _error(
                    "opened_on",
                    "opened_on_cannot_be_cleared",
                    "An opening date cannot be removed once recorded; correct it to another date.",
                )
            ]
        )
    merged = {
        k: changes.get(k, getattr(bag, k)) for k in ("purchased_on", "roast_date", "opened_on")
    }
    warnings = _date_checks(**merged, touched=set(fields))
    changed = False
    for name, value in changes.items():
        if getattr(bag, name) != value:
            setattr(bag, name, value)
            changed = True
    if changed:
        bag.updated_at = clock.utcnow()
        db.flush()
    return BagWriteResult(bag=read_bag(db, bag_id), warnings=warnings)


def open_bag(db: Session, bag_id: int, data: BagOpen) -> BagWriteResult:
    """Idempotent: an already opened bag keeps its original opened_on."""
    with write_transaction(db), guarded(db):
        bag = ledger.get_bag(db, bag_id)
        ledger.assert_not_cancelled(bag)
        warnings: list[ResponseWarning] = []
        if bag.opened_on is not None:
            if data.opened_on is not None and data.opened_on != bag.opened_on:
                raise ConflictError("already_opened", "The bag was already opened on another date.")
        else:
            target = data.opened_on or clock.local_today()
            warnings = _date_checks(bag.purchased_on, bag.roast_date, target, {"opened_on"})
            bag.opened_on = target
            ledger.open_bag(db, bag)
        return BagWriteResult(bag=read_bag(db, bag_id), warnings=warnings)


# --- events and lifecycle (idempotent) ----------------------------------------


def consume(db: Session, key: str, bag_id: int, data: ConsumptionCreate) -> Response:
    def handler() -> BagOperationResult:
        event = ledger.record_consumption(db, bag_id, data.weight_mg, data.reason, data.occurred_at)
        return _operation_result(db, bag_id, [event])

    return _keyed(db, key, "bag.consumption", {"bag_id": bag_id}, data, 200, handler)


def discard(db: Session, key: str, bag_id: int, data: DiscardCreate) -> Response:
    def handler() -> BagOperationResult:
        event = ledger.record_discard(db, bag_id, data.weight_mg, data.reason, data.occurred_at)
        return _operation_result(db, bag_id, [event])

    return _keyed(db, key, "bag.discard", {"bag_id": bag_id}, data, 200, handler)


def adjust(db: Session, key: str, bag_id: int, data: AdjustmentCreate) -> Response:
    def handler() -> BagOperationResult:
        event = ledger.record_adjustment(db, bag_id, data.delta_mg, data.reason, data.occurred_at)
        return _operation_result(db, bag_id, [event])

    return _keyed(db, key, "bag.adjustment", {"bag_id": bag_id}, data, 200, handler)


def correct(
    db: Session, key: str, bag_id: int, event_id: int, data: CorrectionCreate
) -> Response:
    def handler() -> BagOperationResult:
        if db.scalar(select(exists_in(BrewSession,BrewSession.consumption_event_id == event_id))):
            raise ConflictError(
                "event_owned_by_brew",
                "This use was recorded by a brew session; correct or void the brew instead.",
            )
        event = ledger.record_correction(
            db, bag_id, event_id, data.delta_mg, data.reason, data.occurred_at
        )
        return _operation_result(db, bag_id, [event])

    return _keyed(
        db, key, "bag.correction", {"bag_id": bag_id, "event_id": event_id}, data, 200, handler
    )


def finish(db: Session, key: str, bag_id: int, data: BagFinish) -> Response:
    def handler() -> BagOperationResult:
        events = ledger.finish_bag(db, bag_id, data.disposition, data.reason)
        return _operation_result(db, bag_id, events)

    return _keyed(db, key, "bag.finish", {"bag_id": bag_id}, data, 200, handler)


def reopen(db: Session, key: str, bag_id: int, data: BagReopen) -> Response:
    def handler() -> BagOperationResult:
        events = ledger.reopen_bag(db, bag_id, data.restore_weight_mg, data.reason)
        return _operation_result(db, bag_id, events)

    return _keyed(db, key, "bag.reopen", {"bag_id": bag_id}, data, 200, handler)


def cancel(db: Session, key: str, bag_id: int, data: BagCancel) -> Response:
    def handler() -> BagOperationResult:
        event = ledger.cancel_bag(db, bag_id, data.reason)
        return _operation_result(db, bag_id, [event])

    return _keyed(db, key, "bag.cancel", {"bag_id": bag_id}, data, 200, handler)


# --- listings ---------------------------------------------------------------


@dataclass
class BagQuery:
    status: str = "active"
    coffee_id: Optional[int] = None
    roaster_id: Optional[int] = None
    opened: Optional[bool] = None
    sort: str = "-created_at"
    limit: int = 50
    offset: int = 0


def list_bags(db: Session, query: BagQuery) -> tuple[list[BagRead], int]:
    conditions: list[Any] = []
    if query.status == "active":
        conditions += [CoffeeBag.finished_at.is_(None), CoffeeBag.cancelled_at.is_(None)]
    elif query.status == "finished":
        conditions.append(CoffeeBag.finished_at.is_not(None))
    elif query.status == "cancelled":
        conditions.append(CoffeeBag.cancelled_at.is_not(None))
    if query.coffee_id is not None:
        conditions.append(CoffeeBag.coffee_id == query.coffee_id)
    if query.roaster_id is not None:
        conditions.append(Coffee.roaster_id == query.roaster_id)
    if query.opened is not None:
        conditions.append(
            CoffeeBag.opened_on.is_not(None) if query.opened else CoffeeBag.opened_on.is_(None)
        )

    total = (
        db.scalar(
            select(func.count())
            .select_from(CoffeeBag)
            .join(Coffee, Coffee.id == CoffeeBag.coffee_id)
            .where(*conditions)
        )
        or 0
    )
    stmt = _bag_select()
    key = query.sort.lstrip("-")
    columns = {
        "purchased_on": CoffeeBag.purchased_on,
        "roast_date": CoffeeBag.roast_date,
        "remaining_weight_mg": stmt.selected_columns["remaining"],
        "created_at": CoffeeBag.created_at,
    }
    column = columns[key]
    ordered = column.desc() if query.sort.startswith("-") else column.asc()
    order = [ordered, CoffeeBag.id.asc()]
    if key in ("purchased_on", "roast_date"):
        order.insert(0, column.is_(None))  # NULLs always last
    rows = db.execute(
        stmt.where(*conditions).order_by(*order).limit(query.limit).offset(query.offset)
    ).all()
    return [_to_read(r) for r in rows], total


LOW_STOCK_FRACTION = 0.25  # Proposed: "low" = at most a quarter of the purchased weight left
SUMMARY_LIST = 6


def inventory_summary(db: Session) -> InventorySummary:
    """Aggregates over lifecycle-active bags for the overview.

    Freshness is derived in Python (it depends on the configured local date),
    so this reads every active bag once; a personal collection keeps that small.
    """
    rows = db.execute(
        _bag_select()
        .where(CoffeeBag.finished_at.is_(None), CoffeeBag.cancelled_at.is_(None))
        .order_by(CoffeeBag.id)
    ).all()
    bags = [_to_read(r) for r in rows]
    low = sorted(
        (b for b in bags
         if 0 < b.remaining_weight_mg <= b.purchased_weight_mg * LOW_STOCK_FRACTION),
        key=lambda b: (b.remaining_weight_mg / b.purchased_weight_mg, b.id),
    )  # fmt: skip
    stocked = [b for b in bags if b.remaining_weight_mg > 0]  # an empty bag is not "resting"
    resting = sorted(
        (b for b in stocked if b.freshness.rest_period_reached is False),
        key=lambda b: (b.freshness.ready_from, b.id),
    )
    return InventorySummary(
        active_bag_count=len(bags),
        coffees_in_stock=len({b.coffee.id for b in bags if b.remaining_weight_mg > 0}),
        remaining_weight_mg=sum(b.remaining_weight_mg for b in bags),
        resting_bag_count=len(resting),
        ready_bag_count=sum(1 for b in stocked if b.freshness.rest_period_reached is True),
        unknown_freshness_count=sum(1 for b in stocked if b.freshness.rest_period_reached is None),
        low_stock_bag_count=len(low),
        low_stock_fraction=LOW_STOCK_FRACTION,
        low_stock=low[:SUMMARY_LIST],
        resting=resting[:SUMMARY_LIST],
    )


def ensure_coffee_exists(db: Session, coffee_id: int) -> None:
    if db.get(Coffee, coffee_id) is None:
        raise NotFoundError("Coffee")


def list_events(
    db: Session,
    bag_id: int,
    event_type: Optional[str],
    sort: str,
    limit: int,
    offset: int,
) -> tuple[list[EventRead], int]:
    ledger.get_bag(db, bag_id)
    conditions: list[Any] = [InventoryEvent.bag_id == bag_id]
    if event_type is not None:
        conditions.append(InventoryEvent.event_type == event_type)
    total = db.scalar(select(func.count()).select_from(InventoryEvent).where(*conditions)) or 0
    column = InventoryEvent.id if sort.lstrip("-") == "id" else InventoryEvent.occurred_at
    descending = sort.startswith("-")
    order = [column.desc() if descending else column.asc()]
    if column is not InventoryEvent.id:
        order.append(InventoryEvent.id.desc() if descending else InventoryEvent.id.asc())
    rows = db.execute(
        _event_select().where(*conditions).order_by(*order).limit(limit).offset(offset)
    ).all()
    return [_to_event(r) for r in rows], total
