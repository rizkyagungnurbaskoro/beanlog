"""Photo endpoints.

Uploads use a raw request body (``Content-Type: image/jpeg|png|webp``) with
metadata in query parameters. This streams straight to a bounded temp file:
no multipart spooling, no parser, and the 10 MB limit is enforced while
reading, before the whole body is accepted.
"""

import hashlib
import os
import secrets
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from starlette.requests import ClientDisconnect

from app.db.session import get_db
from app.library.schemas import MAX_ID, _single_line
from app.photos import service, storage
from app.photos.models import CONTENT_TYPES, MAX_PHOTO_BYTES, MAX_PHOTOS_PER_COFFEE
from app.photos.schemas import PhotoKind, PhotoList, PhotoRead, PhotoUpdate
from app.photos.service import PayloadTooLargeError, UnsupportedMediaTypeError, field_error

router = APIRouter(prefix="/api/v1")

DB = Annotated[Session, Depends(get_db)]
EntityId = Annotated[int, Path(ge=1, le=MAX_ID)]

_FILENAME_MESSAGES = {
    "suspicious_filename": "The filename contains unsafe characters or path elements.",
    "unsupported_extension": "The filename extension must be .jpg, .jpeg, .png or .webp.",
}
_IMAGE_MESSAGES = {
    "unsupported_format": "The file is not a JPEG, PNG or WebP image.",
    "invalid_image": "The image header is malformed or truncated.",
    "dimensions_out_of_range": "Image dimensions must be between 1 and 20000 pixels.",
}


def _declared_type(request: Request) -> str:
    declared = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if declared not in CONTENT_TYPES:
        raise UnsupportedMediaTypeError()
    return declared


def _content_length(request: Request) -> None:
    raw = request.headers.get("content-length")
    if raw is not None and raw.isdigit() and int(raw) > MAX_PHOTO_BYTES:
        raise PayloadTooLargeError()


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
    declared = _declared_type(request)
    _content_length(request)
    try:
        original_filename = storage.check_filename(filename)
    except ValueError as exc:
        code = str(exc)
        raise field_error("filename", code, _FILENAME_MESSAGES[code]) from None

    temp_path = storage.incoming_dir() / f"{secrets.token_hex(16)}.part"
    digest = hashlib.sha256()
    header = bytearray()
    size = 0
    try:
        with open(temp_path, "xb") as out:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_PHOTO_BYTES:
                    raise PayloadTooLargeError()
                if len(header) < storage.HEADER_BYTES:
                    header += chunk[: storage.HEADER_BYTES - len(header)]
                digest.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())  # durable before the row that points at it commits
        if size == 0:
            raise field_error("body", "empty_upload", "The upload is empty.", "body")
        try:
            info = storage.sniff(bytes(header), size)
        except storage.InvalidImage as exc:
            code = str(exc)
            raise field_error("body", code, _IMAGE_MESSAGES[code], "body") from None
        if info.content_type != declared:
            raise field_error(
                "body", "content_type_mismatch",
                "The file contents do not match the declared Content-Type.", "body",
            )  # fmt: skip
        ext_type = storage.filename_type(original_filename) if original_filename else None
        if ext_type is not None and ext_type != info.content_type:
            raise field_error(
                "filename", "extension_mismatch",
                "The filename extension does not match the image format.",
            )  # fmt: skip
        meta = service.UploadMeta(
            kind=kind,
            bag_id=bag_id,
            caption=_single_line(caption),  # invisible-only text becomes None, as in PATCH
            original_filename=original_filename,
            make_primary=primary,
            info=info,
            byte_size=size,
            sha256=digest.hexdigest(),
        )
        photo = await run_in_threadpool(service.create_photo, db, coffee_id, meta, temp_path)
        return PhotoRead.model_validate(photo)
    except ClientDisconnect:
        return Response(status_code=400)  # type: ignore[return-value]
    finally:
        temp_path.unlink(missing_ok=True)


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
