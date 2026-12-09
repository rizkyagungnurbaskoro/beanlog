"""Sync, conflict and import endpoints (thin: logic lives in feed/operations/observations/importer).

Every route authenticates (access cookie or bearer token) and uses the session bound
to the caller's workspace, so every public id is resolved inside that workspace only.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select

from app.core.errors import ConflictError, DomainValidationError, NotFoundError
from app.core.http import private_file
from app.identity.deps import CurrentPrincipal, WorkspaceDB
from app.inventory.idempotency import idempotency_key, run_idempotent
from app.inventory.models import CoffeeBag
from app.photos import service as photos
from app.photos.models import CoffeePhoto
from app.sync import feed, importer, observations, operations, serialize
from app.sync.models import BrewObservation, ImportBatch
from app.sync.schemas import (
    UUID_PATTERN, AckIn, AckOut, BrewObservationData, ChangePage, OperationBatch, OperationBatchResult, SyncMeta,
)

router = APIRouter(prefix="/api/v1")
PublicId = Annotated[str, Path(pattern=UUID_PATTERN, min_length=36, max_length=36)]
Key = Annotated[str, Depends(idempotency_key)]


@router.get("/sync/meta", response_model=SyncMeta, tags=["sync"])
def sync_meta(db: WorkspaceDB, principal: CurrentPrincipal) -> Any:
    return feed.meta(db, principal)


@router.get("/sync/changes", response_model=ChangePage, tags=["sync"])
def sync_changes(
    db: WorkspaceDB, principal: CurrentPrincipal,
    cursor: Annotated[Optional[str], Query(min_length=1, max_length=512)] = None,
    limit: Annotated[int, Query(ge=1, le=feed.MAX_PAGE)] = feed.DEFAULT_PAGE,
) -> Any:
    """Omit ``cursor`` to bootstrap. 410 ``cursor_expired``: discard local state and bootstrap again."""
    return feed.changes(db, principal, cursor, limit)


@router.post("/sync/operations", response_model=OperationBatchResult, tags=["sync"])
def sync_operations(batch: OperationBatch, db: WorkspaceDB) -> Any:
    return operations.process(db, batch.device_id, batch.device_label, batch.operations)


@router.post("/sync/ack", response_model=AckOut, tags=["sync"])
def sync_ack(body: AckIn, db: WorkspaceDB, principal: CurrentPrincipal) -> Any:
    return feed.acknowledge(db, principal, body.device_id, body.cursor)


@router.get("/sync/photos/{photo_id}/file", tags=["sync"])
def sync_photo_file(photo_id: PublicId, db: WorkspaceDB, request: Request) -> Response:
    internal = db.scalar(select(CoffeePhoto.id).where(CoffeePhoto.public_id == photo_id))
    if internal is None:
        raise NotFoundError("Photo")
    path, content_type = photos.file_path(db, internal)
    return private_file(request, path, content_type, {
        "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox",
        "Content-Disposition": "inline"})


# --- desktop: brew observations and stock conflicts ---------------------------------------


class ObservationList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[BrewObservationData]
    total: int


@router.get("/brew-observations", response_model=ObservationList, tags=["sync"])
def list_observations(
    db: WorkspaceDB,
    status: Annotated[Optional[Literal["historical", "not_tracked", "pending", "resolved_deducted",
                                       "resolved_no_deduction"]], Query()] = None,
    origin: Annotated[Optional[Literal["import", "mobile"]], Query()] = None,
    batch_id: Annotated[Optional[str], Query(pattern=UUID_PATTERN)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> Any:
    return observations_page(db, status, origin, batch_id, limit, offset)


def observations_page(db, status, origin, batch_id, limit, offset) -> dict:
    q = select(BrewObservation)
    if status is not None:
        q = q.where(BrewObservation.stock_status == status)
    if origin is not None:
        q = q.where(BrewObservation.origin == origin)
    if batch_id is not None:
        q = q.join(ImportBatch, ImportBatch.id == BrewObservation.import_batch_id).where(ImportBatch.public_id == batch_id)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = list(db.scalars(q.order_by(BrewObservation.brewed_at.desc(), BrewObservation.id.desc())
                           .limit(limit).offset(offset)))
    data = serialize.render(db, "brew_observation", rows, serialize.revs(db, "brew_observation",
                                                                         [r.public_id for r in rows]))
    return {"items": [data[r.public_id] for r in rows], "total": total}


@router.get("/brew-observations/{observation_id}", response_model=BrewObservationData, tags=["sync"])
def get_observation(observation_id: PublicId, db: WorkspaceDB) -> Any:
    data = serialize.load(db, "brew_observation", [observation_id]).get(observation_id)
    if data is None:
        raise NotFoundError("Brew observation")
    return data


class BagOption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    status: str
    remaining_mg: int
    purchased_weight_mg: int
    roast_date: Optional[str]
    purchased_on: Optional[str]
    can_cover: bool


@router.get("/brew-observations/{observation_id}/bag-options", response_model=list[BagOption], tags=["sync"])
def observation_bag_options(observation_id: PublicId, db: WorkspaceDB) -> Any:
    """Bags of the observation's coffee the user may choose to deduct from (never chosen for them)."""
    obs = db.scalar(select(BrewObservation).where(BrewObservation.public_id == observation_id))
    if obs is None:
        raise NotFoundError("Brew observation")
    if obs.coffee_id is None:
        return []
    bags = list(db.scalars(select(CoffeeBag).where(CoffeeBag.coffee_id == obs.coffee_id).order_by(CoffeeBag.id.desc())))
    data = serialize.render(db, "bag", bags, {})
    out = []
    for b in bags:
        d = data[b.public_id]
        out.append(BagOption(
            id=d["id"], status=d["status"], remaining_mg=d["remaining_mg"], purchased_weight_mg=d["purchased_weight_mg"],
            roast_date=d["roast_date"].isoformat() if d["roast_date"] else None,
            purchased_on=d["purchased_on"].isoformat() if d["purchased_on"] else None,
            can_cover=d["status"] == "active" and d["remaining_mg"] >= (obs.dose_mg or 0)))
    return out


class ResolveOut(BaseModel):
    observation: BrewObservationData
    brew_id: Optional[str]


@router.post("/brew-observations/{observation_id}/resolve", response_model=ResolveOut, tags=["sync"])
def resolve_observation(observation_id: PublicId, body: observations.ResolveIn, db: WorkspaceDB, key: Key) -> Response:
    """Resolve a pending stock conflict (explicit user decision). Requires ``Idempotency-Key``."""
    request = operations.ResolveStock(observation_id=observation_id, **body.model_dump())

    def handler() -> ResolveOut:
        obs = db.scalar(select(BrewObservation).where(BrewObservation.public_id == observation_id))
        if obs is None:
            raise NotFoundError("Brew observation")
        try:
            result = observations.resolve(db, obs, body)
        except observations.Missing as exc:  # a bag id that is not (or no longer) in this workspace
            raise DomainValidationError([{"in": "body", "field": "bag_id", "code": "bag_not_found",
                                          "message": "Choose a bag from this coffee."}]) from exc
        if result["outcome"] == "conflict":
            c = result["conflict"]
            raise ConflictError(c["code"], f"The bag cannot give {c['requested_mg']} mg "
                                           f"({c['available_mg']} mg available).")
        brew = next((pid for t, pid in result["related"] if t == "brew"), None)
        data = serialize.load(db, "brew_observation", [observation_id])[observation_id]
        return ResolveOut(observation=data, brew_id=brew)

    return run_idempotent(db, key=key, operation="observation.resolve", path={}, body=request, status_code=200,
                          handler=handler)


# --- historical import ------------------------------------------------------------------


@router.post("/imports/brewbench/validate", tags=["imports"])
def import_validate(body: importer.ImportRequest, db: WorkspaceDB) -> Any:
    """Dry run: the full report, nothing written."""
    return importer.dry_run(db, body)


@router.post("/imports/brewbench", tags=["imports"])
def import_commit(body: importer.ImportRequest, db: WorkspaceDB) -> Any:
    """Atomic import; idempotent per source record (re-importing creates nothing new)."""
    return importer.commit(db, body)


@router.get("/imports", tags=["imports"])
def import_batches(db: WorkspaceDB) -> Any:
    return {"items": importer.batches(db)}
