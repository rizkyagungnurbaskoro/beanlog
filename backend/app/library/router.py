"""Thin HTTP layer for roasters and coffees; rules live in service.py."""

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Path, Query, Response
from sqlalchemy.orm import Session

from app.identity.deps import WorkspaceDB
from app.library import service
from app.library.schemas import (
    MAX_ID,
    CoffeeCreate,
    CoffeeFacets,
    CoffeeRead,
    CoffeeSort,
    CoffeeUpdate,
    CoffeeWriteResult,
    Page,
    Repurchase,
    RoasterCreate,
    RoasterRead,
    RoasterSort,
    RoasterUpdate,
    RoasterWriteResult,
    StatusFilter,
)

router = APIRouter(prefix="/api/v1")

DB = WorkspaceDB  # bound to the verified caller's workspace (ADR-10)
EntityId = Annotated[int, Path(ge=1, le=MAX_ID)]
Q = Annotated[Optional[str], Query(max_length=service.MAX_Q_LENGTH)]
Text = Annotated[Optional[str], Query(max_length=200)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=MAX_ID)]  # SQLite integers are 64-bit


# --- roasters ---------------------------------------------------------------


@router.get("/roasters", response_model=Page[RoasterRead])
def list_roasters(
    db: DB,
    q: Q = None,
    country: Text = None,
    is_favorite: Optional[bool] = None,
    status: StatusFilter = "active",
    sort: RoasterSort = "name",
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[RoasterRead]:
    items, total = service.list_roasters(
        db, service.RoasterQuery(q, country, is_favorite, status, sort, limit, offset)
    )
    return Page[RoasterRead](
        items=[RoasterRead.model_validate(i) for i in items],
        total=total, limit=limit, offset=offset,
    )  # fmt: skip


@router.post("/roasters", response_model=RoasterWriteResult, status_code=201)
def create_roaster(data: RoasterCreate, db: DB) -> RoasterWriteResult:
    roaster, warnings = service.create_roaster(db, data)
    return RoasterWriteResult.model_validate(roaster).model_copy(update={"warnings": warnings})


@router.get("/roasters/{roaster_id}", response_model=RoasterRead)
def get_roaster(roaster_id: EntityId, db: DB):
    return service.get_roaster(db, roaster_id)


@router.patch("/roasters/{roaster_id}", response_model=RoasterWriteResult)
def update_roaster(roaster_id: EntityId, data: RoasterUpdate, db: DB) -> RoasterWriteResult:
    roaster, warnings = service.update_roaster(db, roaster_id, data)
    return RoasterWriteResult.model_validate(roaster).model_copy(update={"warnings": warnings})


@router.delete("/roasters/{roaster_id}", status_code=204)
def delete_roaster(roaster_id: EntityId, db: DB) -> Response:
    service.delete_roaster(db, roaster_id)
    return Response(status_code=204)


@router.post("/roasters/{roaster_id}/archive", response_model=RoasterRead)
def archive_roaster(roaster_id: EntityId, db: DB):
    return service.archive_roaster(db, roaster_id)


@router.post("/roasters/{roaster_id}/restore", response_model=RoasterRead)
def restore_roaster(roaster_id: EntityId, db: DB):
    return service.restore_roaster(db, roaster_id)


# --- coffees ----------------------------------------------------------------


@router.get("/coffees", response_model=Page[CoffeeRead])
def list_coffees(
    db: DB,
    q: Q = None,
    roaster_id: Annotated[Optional[int], Query(ge=1, le=MAX_ID)] = None,
    country: Text = None,
    process: Text = None,
    variety: Text = None,
    roast_level: Text = None,
    is_favorite: Optional[bool] = None,
    wishlisted: Optional[bool] = None,
    repurchase: Optional[Repurchase] = None,
    min_rating: Annotated[Optional[int], Query(ge=1, le=10)] = None,
    in_stock: Optional[bool] = None,
    status: StatusFilter = "active",
    sort: CoffeeSort = "name",
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[CoffeeRead]:
    query = service.CoffeeQuery(
        q=q, roaster_id=roaster_id, country=country, process=process, variety=variety,
        roast_level=roast_level, is_favorite=is_favorite, wishlisted=wishlisted,
        repurchase=repurchase, min_rating=min_rating, in_stock=in_stock, status=status, sort=sort,
        limit=limit, offset=offset,
    )  # fmt: skip
    items, total = service.list_coffees(db, query)
    return Page[CoffeeRead](
        items=[CoffeeRead.model_validate(i) for i in items],
        total=total, limit=limit, offset=offset,
    )  # fmt: skip


@router.get("/coffees/facets", response_model=CoffeeFacets)
def coffee_facets(db: DB) -> CoffeeFacets:
    """Registered before /coffees/{coffee_id} so "facets" is not parsed as an id."""
    return CoffeeFacets(**service.coffee_facets(db))


@router.post("/coffees", response_model=CoffeeWriteResult, status_code=201)
def create_coffee(data: CoffeeCreate, db: DB) -> CoffeeWriteResult:
    coffee, warnings = service.create_coffee(db, data)
    return CoffeeWriteResult.model_validate(coffee).model_copy(update={"warnings": warnings})


@router.get("/coffees/{coffee_id}", response_model=CoffeeRead)
def get_coffee(coffee_id: EntityId, db: DB):
    return service.get_coffee(db, coffee_id)


@router.patch("/coffees/{coffee_id}", response_model=CoffeeWriteResult)
def update_coffee(coffee_id: EntityId, data: CoffeeUpdate, db: DB) -> CoffeeWriteResult:
    coffee, warnings = service.update_coffee(db, coffee_id, data)
    return CoffeeWriteResult.model_validate(coffee).model_copy(update={"warnings": warnings})


@router.delete("/coffees/{coffee_id}", status_code=204)
def delete_coffee(coffee_id: EntityId, db: DB) -> Response:
    service.delete_coffee(db, coffee_id)
    return Response(status_code=204)


@router.post("/coffees/{coffee_id}/archive", response_model=CoffeeRead)
def archive_coffee(coffee_id: EntityId, db: DB):
    return service.archive_coffee(db, coffee_id)


@router.post("/coffees/{coffee_id}/restore", response_model=CoffeeRead)
def restore_coffee(coffee_id: EntityId, db: DB):
    return service.restore_coffee(db, coffee_id)
