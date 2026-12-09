"""Thin HTTP layer for bags and the inventory ledger; rules live in service.py."""

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.identity.deps import WorkspaceDB
from app.inventory import service
from app.inventory.idempotency import idempotency_key
from app.inventory.schemas import (
    AdjustmentCreate,
    BagCancel,
    BagCreate,
    BagCreateResult,
    BagFinish,
    BagOpen,
    BagOperationResult,
    BagRead,
    BagReopen,
    BagSort,
    BagUpdate,
    BagWriteResult,
    ConsumptionCreate,
    CorrectionCreate,
    DiscardCreate,
    EventRead,
    EventSort,
    EventType,
    InventorySummary,
    StatusFilter,
)
from app.library.schemas import MAX_ID, Page

router = APIRouter(prefix="/api/v1")

DB = WorkspaceDB  # bound to the verified caller's workspace (ADR-10)
Key = Annotated[str, Depends(idempotency_key)]
EntityId = Annotated[int, Path(ge=1, le=MAX_ID)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=MAX_ID)]


def _page(items: list, total: int, limit: int, offset: int) -> dict:
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/inventory/summary", response_model=InventorySummary)
def inventory_summary(db: DB) -> InventorySummary:
    return service.inventory_summary(db)


@router.post("/coffees/{coffee_id}/bags", response_model=BagCreateResult, status_code=201)
def create_bag(coffee_id: EntityId, data: BagCreate, db: DB, key: Key) -> Response:
    return service.create_bag(db, key, coffee_id, data)


@router.get("/coffees/{coffee_id}/bags", response_model=Page[BagRead])
def list_coffee_bags(
    coffee_id: EntityId,
    db: DB,
    status: StatusFilter = "active",
    roaster_id: Annotated[Optional[int], Query(ge=1, le=MAX_ID)] = None,
    opened: Optional[bool] = None,
    sort: BagSort = "-created_at",
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict:
    service.ensure_coffee_exists(db, coffee_id)
    query = service.BagQuery(status, coffee_id, roaster_id, opened, sort, limit, offset)
    items, total = service.list_bags(db, query)
    return _page(items, total, limit, offset)


@router.get("/bags", response_model=Page[BagRead])
def list_bags(
    db: DB,
    status: StatusFilter = "active",
    coffee_id: Annotated[Optional[int], Query(ge=1, le=MAX_ID)] = None,
    roaster_id: Annotated[Optional[int], Query(ge=1, le=MAX_ID)] = None,
    opened: Optional[bool] = None,
    sort: BagSort = "-created_at",
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict:
    query = service.BagQuery(status, coffee_id, roaster_id, opened, sort, limit, offset)
    items, total = service.list_bags(db, query)
    return _page(items, total, limit, offset)


@router.get("/bags/{bag_id}", response_model=BagRead)
def get_bag(bag_id: EntityId, db: DB) -> BagRead:
    return service.get_bag(db, bag_id)


@router.patch("/bags/{bag_id}", response_model=BagWriteResult)
def update_bag(bag_id: EntityId, data: BagUpdate, db: DB) -> BagWriteResult:
    return service.update_bag(db, bag_id, data)


@router.post("/bags/{bag_id}/open", response_model=BagWriteResult)
def open_bag(bag_id: EntityId, db: DB, data: Optional[BagOpen] = None) -> BagWriteResult:
    return service.open_bag(db, bag_id, data or BagOpen())


@router.post("/bags/{bag_id}/consumption", response_model=BagOperationResult)
def consume(bag_id: EntityId, data: ConsumptionCreate, db: DB, key: Key) -> Response:
    return service.consume(db, key, bag_id, data)


@router.post("/bags/{bag_id}/discard", response_model=BagOperationResult)
def discard(bag_id: EntityId, data: DiscardCreate, db: DB, key: Key) -> Response:
    return service.discard(db, key, bag_id, data)


@router.post("/bags/{bag_id}/adjustment", response_model=BagOperationResult)
def adjust(bag_id: EntityId, data: AdjustmentCreate, db: DB, key: Key) -> Response:
    return service.adjust(db, key, bag_id, data)


@router.post(
    "/bags/{bag_id}/events/{event_id}/correction", response_model=BagOperationResult
)
def correct(
    bag_id: EntityId, event_id: EntityId, data: CorrectionCreate, db: DB, key: Key
) -> Response:
    return service.correct(db, key, bag_id, event_id, data)


@router.post("/bags/{bag_id}/finish", response_model=BagOperationResult)
def finish(bag_id: EntityId, db: DB, key: Key, data: Optional[BagFinish] = None) -> Response:
    return service.finish(db, key, bag_id, data or BagFinish())


@router.post("/bags/{bag_id}/reopen", response_model=BagOperationResult)
def reopen(bag_id: EntityId, db: DB, key: Key, data: Optional[BagReopen] = None) -> Response:
    return service.reopen(db, key, bag_id, data or BagReopen())


@router.post("/bags/{bag_id}/cancel", response_model=BagOperationResult)
def cancel(bag_id: EntityId, db: DB, key: Key, data: Optional[BagCancel] = None) -> Response:
    return service.cancel(db, key, bag_id, data or BagCancel())


@router.get("/bags/{bag_id}/events", response_model=Page[EventRead])
def list_events(
    bag_id: EntityId,
    db: DB,
    event_type: Optional[EventType] = None,
    sort: EventSort = "-occurred_at",
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict:
    items, total = service.list_events(db, bag_id, event_type, sort, limit, offset)
    return _page(items, total, limit, offset)
