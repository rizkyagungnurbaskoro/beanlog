"""Photo endpoints.

Uploads use a raw request body (``Content-Type: image/jpeg|png|webp``) with
metadata in query parameters. This streams straight to a bounded temp file:
no multipart spooling, no parser, and the 10 MB limit is enforced while
reading, before the whole body is accepted.
"""

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from starlette.requests import ClientDisconnect

from app.db.session import get_db
from app.library.schemas import MAX_ID, _single_line
from app.photos import service, storage
from app.photos.models import MAX_PHOTOS_PER_COFFEE
from app.photos.schemas import PhotoKind, PhotoList, PhotoRead, PhotoUpdate
from app.photos.upload import receive_image

router = APIRouter(prefix="/api/v1")

DB = Annotated[Session, Depends(get_db)]
EntityId = Annotated[int, Path(ge=1, le=MAX_ID)]

@router.post("/coffees/{coffee_id}/photos", response_model=PhotoRead, status_code=201)
async def upload_photo(
    coffee_id: EntityId,
    request: Request,
    db: DB,
    kind: PhotoKind = "package",
    bag_id: Annotated[Optional[int], Query(ge=1, le=MAX_ID)] = None,
    caption: Annotated[Optional[str], Query(max_length=200)] = None,
    filename: Annotated[Optional[str], Query(max_length=storage.MAX_FILENAME)] = None,
    primary: bool = False,
) -> PhotoRead:
    try:
        async with receive_image(request, filename) as upload:
            meta = service.UploadMeta(
                kind=kind,
                bag_id=bag_id,
                caption=_single_line(caption),  # invisible-only text becomes None, as in PATCH
                original_filename=upload.original_filename,
                make_primary=primary,
                info=upload.info,
                byte_size=upload.byte_size,
                sha256=upload.sha256,
            )
            photo = await run_in_threadpool(service.create_photo, db, coffee_id, meta, upload.path)
            return PhotoRead.model_validate(photo)
    except ClientDisconnect:
        return Response(status_code=400)  # type: ignore[return-value]


@router.get("/coffees/{coffee_id}/photos", response_model=PhotoList)
def list_photos(coffee_id: EntityId, db: DB) -> PhotoList:
    items = [PhotoRead.model_validate(p) for p in service.list_photos(db, coffee_id)]
    return PhotoList(items=items, total=len(items), limit=MAX_PHOTOS_PER_COFFEE)


@router.get("/photos/{photo_id}", response_model=PhotoRead)
def get_photo(photo_id: EntityId, db: DB) -> PhotoRead:
    return PhotoRead.model_validate(service.get_photo(db, photo_id))


@router.patch("/photos/{photo_id}", response_model=PhotoRead)
def update_photo(photo_id: EntityId, data: PhotoUpdate, db: DB) -> PhotoRead:
    return PhotoRead.model_validate(service.update_photo(db, photo_id, data))


@router.delete("/photos/{photo_id}", status_code=204)
def delete_photo(photo_id: EntityId, db: DB) -> Response:
    service.delete_photo(db, photo_id)
    return Response(status_code=204)


@router.get("/photos/{photo_id}/file", response_class=FileResponse)
def photo_file(photo_id: EntityId, db: DB) -> FileResponse:
    path, content_type = service.file_path(db, photo_id)
    return FileResponse(
        path,
        media_type=content_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Content-Disposition": "inline",
            # Ids are never reused and files never change, so the URL is immutable.
            "Cache-Control": "private, max-age=31536000, immutable",
        },
    )
