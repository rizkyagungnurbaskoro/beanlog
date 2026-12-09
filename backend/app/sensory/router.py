"""Thin HTTP layer for the Sensory Journal, cupping and exploration (ADR-8)."""

from datetime import date
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import Field
from sqlalchemy.orm import Session
from starlette.requests import ClientDisconnect

from app.identity.deps import WorkspaceDB
from app.core.http import private_file
from app.library.schemas import MAX_ID, Page, _single_line
from app.photos import storage
from app.photos.upload import receive_image
from app.sensory import journal, service
from app.sensory.schemas import (
    CoffeeSensory,
    Comparison,
    CuppingComplete,
    CuppingCreate,
    CuppingRead,
    CuppingStatus,
    CuppingSummaryRead,
    CuppingUpdate,
    Descriptor,
    JournalEntry,
    Origin,
    SampleCreate,
    Summary,
    TastingCreate,
    TastingRead,
    TastingUpdate,
    VisitCreate,
    VisitDetail,
    VisitKind,
    VisitPhotoRead,
    VisitPhotoUpdate,
    VisitRead,
    VisitUpdate,
)

router = APIRouter(prefix="/api/v1")

DB = WorkspaceDB  # bound to the verified caller's workspace (ADR-10)
EntityId = Annotated[int, Path(ge=1, le=MAX_ID)]
OptId = Annotated[Optional[int], Query(ge=1, le=MAX_ID)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=MAX_ID)]
Q = Annotated[Optional[str], Query(max_length=200)]
Archive = Literal["active", "archived", "all"]
_FILE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; sandbox",
    "Content-Disposition": "inline",
}


# --- journal -------------------------------------------------------------------


@router.get("/journal", response_model=Page[JournalEntry])
def list_journal(
    db: DB, q: Q = None, coffee_id: OptId = None, roaster_id: OptId = None,
    context: Optional[Literal["brew", "home", "cafe", "roastery", "cupping", "event", "other"]] = None,
    origin: Optional[Origin] = None, date_from: Optional[date] = None, date_to: Optional[date] = None,
    min_enjoyment: Annotated[Optional[int], Query(ge=1, le=10)] = None,
    note: Annotated[Optional[str], Query(max_length=60)] = None,
    include_archived: bool = False, limit: Limit = 25, offset: Offset = 0,
) -> Page[JournalEntry]:  # fmt: skip
    journal.require_dates(date_from, date_to)
    query = journal.JournalQuery(
        q=q, coffee_id=coffee_id, roaster_id=roaster_id, context=context, origin=origin, date_from=date_from,
        date_to=date_to, min_enjoyment=min_enjoyment, note=note, include_archived=include_archived,
        limit=limit, offset=offset,
    )  # fmt: skip
    items, total = journal.list_journal(db, query)
    return Page[JournalEntry](items=items, total=total, limit=limit, offset=offset)


@router.get("/journal/summary", response_model=Summary)
def journal_summary(db: DB) -> Summary:
    return journal.summary(db)


@router.get("/journal/descriptors", response_model=list[Descriptor])
def descriptors(db: DB, q: Annotated[Optional[str], Query(max_length=60)] = None, coffee_id: OptId = None,
                limit: Annotated[int, Query(ge=1, le=50)] = 20) -> list[Descriptor]:  # fmt: skip
    return journal.descriptors(db, q, coffee_id, limit)


@router.get("/journal/compare", response_model=Comparison)
def compare(
    db: DB,
    coffee: Annotated[list[Annotated[int, Field(ge=1, le=MAX_ID)]], Query(max_length=4)] = [],  # noqa: B006
    tasting: Annotated[list[Annotated[int, Field(ge=1, le=MAX_ID)]], Query(max_length=4)] = [],  # noqa: B006
) -> Comparison:
    return journal.compare(db, coffee, tasting)


@router.get("/coffees/{coffee_id}/sensory", response_model=CoffeeSensory)
def coffee_sensory(coffee_id: EntityId, db: DB) -> CoffeeSensory:
    return journal.coffee_sensory(db, coffee_id)


# --- tastings ------------------------------------------------------------------


@router.post("/tastings", response_model=TastingRead, status_code=201)
def create_tasting(data: TastingCreate, db: DB) -> TastingRead:
    return service.create_tasting(db, data)


@router.get("/tastings/{tasting_id}", response_model=TastingRead)
def get_tasting(tasting_id: EntityId, db: DB) -> TastingRead:
    return service.tasting_read(db, service.get_tasting(db, tasting_id))


@router.patch("/tastings/{tasting_id}", response_model=TastingRead)
def update_tasting(tasting_id: EntityId, data: TastingUpdate, db: DB) -> TastingRead:
    return service.update_tasting(db, tasting_id, data)


@router.post("/tastings/{tasting_id}/archive", response_model=TastingRead)
def archive_tasting(tasting_id: EntityId, db: DB) -> TastingRead:
    return service.set_tasting_archived(db, tasting_id, True)


@router.post("/tastings/{tasting_id}/restore", response_model=TastingRead)
def restore_tasting(tasting_id: EntityId, db: DB) -> TastingRead:
    return service.set_tasting_archived(db, tasting_id, False)


@router.delete("/tastings/{tasting_id}", status_code=204)
def delete_tasting(tasting_id: EntityId, db: DB) -> Response:
    service.delete_tasting(db, tasting_id)
    return Response(status_code=204)


# --- cupping -------------------------------------------------------------------


@router.get("/cupping", response_model=Page[CuppingSummaryRead])
def list_cupping(db: DB, status: Optional[CuppingStatus] = None, include_archived: bool = False,
                 limit: Limit = 25, offset: Offset = 0) -> Page[CuppingSummaryRead]:  # fmt: skip
    items, total = service.list_cupping(db, status, include_archived, limit, offset)
    return Page[CuppingSummaryRead](items=items, total=total, limit=limit, offset=offset)


@router.post("/cupping", response_model=CuppingRead, status_code=201)
def create_cupping(data: CuppingCreate, db: DB) -> CuppingRead:
    return service.create_cupping(db, data)


@router.get("/cupping/{session_id}", response_model=CuppingRead)
def get_cupping(session_id: EntityId, db: DB) -> CuppingRead:
    return service.cupping_read(db, service.get_cupping(db, session_id))


@router.patch("/cupping/{session_id}", response_model=CuppingRead)
def update_cupping(session_id: EntityId, data: CuppingUpdate, db: DB) -> CuppingRead:
    return service.update_cupping(db, session_id, data)


@router.post("/cupping/{session_id}/samples", response_model=CuppingRead, status_code=201)
def add_sample(session_id: EntityId, data: SampleCreate, db: DB) -> CuppingRead:
    return service.add_sample(db, session_id, data)


@router.post("/cupping/{session_id}/reveal", response_model=CuppingRead)
def reveal_cupping(session_id: EntityId, db: DB) -> CuppingRead:
    return service.reveal_cupping(db, session_id)


@router.post("/cupping/{session_id}/complete", response_model=CuppingRead)
def complete_cupping(session_id: EntityId, data: CuppingComplete, db: DB) -> CuppingRead:
    return service.complete_cupping(db, session_id, data)


@router.post("/cupping/{session_id}/archive", response_model=CuppingRead)
def archive_cupping(session_id: EntityId, db: DB) -> CuppingRead:
    return service.set_cupping_archived(db, session_id, True)


@router.post("/cupping/{session_id}/restore", response_model=CuppingRead)
def restore_cupping(session_id: EntityId, db: DB) -> CuppingRead:
    return service.set_cupping_archived(db, session_id, False)


@router.delete("/cupping/{session_id}", status_code=204)
def delete_cupping(session_id: EntityId, db: DB) -> Response:
    service.delete_cupping(db, session_id)
    return Response(status_code=204)


# --- visits --------------------------------------------------------------------


@router.get("/visits", response_model=Page[VisitRead])
def list_visits(
    db: DB, q: Q = None, kind: Optional[VisitKind] = None,
    city: Annotated[Optional[str], Query(max_length=120)] = None,
    country: Annotated[Optional[str], Query(max_length=120)] = None,
    date_from: Optional[date] = None, date_to: Optional[date] = None, favorite: Optional[bool] = None,
    status: Archive = "active", limit: Limit = 25, offset: Offset = 0,
) -> Page[VisitRead]:  # fmt: skip
    journal.require_dates(date_from, date_to)
    items, total = service.list_visits(db, service.VisitQuery(
        q=q, kind=kind, city=city, country=country, date_from=date_from, date_to=date_to,
        favorite=favorite, status=status, limit=limit, offset=offset,
    ))  # fmt: skip
    return Page[VisitRead](items=items, total=total, limit=limit, offset=offset)


@router.post("/visits", response_model=VisitDetail, status_code=201)
def create_visit(data: VisitCreate, db: DB) -> VisitDetail:
    return service.create_visit(db, data)


@router.get("/visits/{visit_id}", response_model=VisitDetail)
def get_visit(visit_id: EntityId, db: DB) -> VisitDetail:
    return service.visit_detail(db, service.get_visit(db, visit_id))


@router.patch("/visits/{visit_id}", response_model=VisitDetail)
def update_visit(visit_id: EntityId, data: VisitUpdate, db: DB) -> VisitDetail:
    return service.update_visit(db, visit_id, data)


@router.post("/visits/{visit_id}/archive", response_model=VisitDetail)
def archive_visit(visit_id: EntityId, db: DB) -> VisitDetail:
    return service.set_visit_archived(db, visit_id, True)


@router.post("/visits/{visit_id}/restore", response_model=VisitDetail)
def restore_visit(visit_id: EntityId, db: DB) -> VisitDetail:
    return service.set_visit_archived(db, visit_id, False)


@router.delete("/visits/{visit_id}", status_code=204)
def delete_visit(visit_id: EntityId, db: DB) -> Response:
    service.delete_visit(db, visit_id)
    return Response(status_code=204)


@router.post("/visits/{visit_id}/photos", response_model=VisitPhotoRead, status_code=201)
async def upload_visit_photo(
    visit_id: EntityId, request: Request, db: DB,
    caption: Annotated[Optional[str], Query(max_length=200)] = None,
    filename: Annotated[Optional[str], Query(max_length=storage.MAX_FILENAME)] = None,
) -> VisitPhotoRead:  # fmt: skip
    try:
        async with receive_image(request, filename) as upload:
            photo = await run_in_threadpool(service.create_visit_photo, db, visit_id, upload, _single_line(caption))
            return VisitPhotoRead.model_validate(photo)
    except ClientDisconnect:
        return Response(status_code=400)  # type: ignore[return-value]


@router.patch("/visit-photos/{photo_id}", response_model=VisitPhotoRead)
def update_visit_photo(photo_id: EntityId, data: VisitPhotoUpdate, db: DB) -> VisitPhotoRead:
    return VisitPhotoRead.model_validate(service.update_visit_photo(db, photo_id, data.caption))


@router.delete("/visit-photos/{photo_id}", status_code=204)
def delete_visit_photo(photo_id: EntityId, db: DB) -> Response:
    service.delete_visit_photo(db, photo_id)
    return Response(status_code=204)


@router.get("/visit-photos/{photo_id}/file", response_class=FileResponse)
def visit_photo_file(photo_id: EntityId, db: DB, request: Request) -> Response:
    path, content_type = service.visit_photo_file(db, photo_id)  # 404 unless in this workspace
    return private_file(request, path, content_type, _FILE_HEADERS)

