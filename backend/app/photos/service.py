"""Photo use cases.

Upload ordering (never a committed row without its file):
1. the router streams the body into ``photos/.incoming/<random>.part`` (bounded);
2. inside ``write_transaction`` the row is inserted and flushed, then the temp
   file is atomically renamed to its final key path, then the transaction commits;
3. if anything fails after the rename, the final file is unlinked; the temp file
   is always removed.
A crash between rename and commit leaves an orphan *file* (no row), which the
maintenance command reports and removes. Deletion commits first and unlinks
afterwards for the same reason.
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.errors import (
    AppError, ConflictError, DomainValidationError, NotFoundError, commit, guarded,
)  # fmt: skip
from app.db.session import write_transaction
from app.inventory.models import CoffeeBag
from app.library.models import Coffee
from app.photos import storage
from app.photos.models import MAX_PHOTO_BYTES, MAX_PHOTOS_PER_COFFEE, CoffeePhoto
from app.photos.schemas import PhotoRead, PhotoUpdate


class PayloadTooLargeError(AppError):
    status_code = 413
    code = "photo_too_large"

    def __init__(self) -> None:
        super().__init__(f"Photos must be at most {MAX_PHOTO_BYTES // (1024 * 1024)} MB.")


class UnsupportedMediaTypeError(AppError):
    status_code = 415
    code = "unsupported_media_type"

    def __init__(self) -> None:
        super().__init__("Only JPEG, PNG and WebP photos are supported.")


def field_error(field: str, code: str, message: str, source: str = "query") -> DomainValidationError:
    return DomainValidationError([{"in": source, "field": field, "code": code, "message": message}])


@dataclass(frozen=True)
class UploadMeta:
    kind: str
    bag_id: Optional[int]
    caption: Optional[str]
    original_filename: Optional[str]
    make_primary: bool
    info: storage.ImageInfo
    byte_size: int
    sha256: str


def _ordered(coffee_id: int) -> Any:
    return (
        select(CoffeePhoto)
        .where(CoffeePhoto.coffee_id == coffee_id)
        .order_by(CoffeePhoto.position, CoffeePhoto.id)
    )


def _require_coffee(db: Session, coffee_id: int) -> Coffee:
    coffee = db.get(Coffee, coffee_id)
    if coffee is None:
        raise NotFoundError("Coffee")
    return coffee


def _check_bag(db: Session, coffee_id: int, bag_id: Optional[int], source: str) -> None:
    if bag_id is None:
        return
    bag = db.get(CoffeeBag, bag_id)
    if bag is None or bag.coffee_id != coffee_id:
        raise field_error(
            "bag_id", "bag_not_for_coffee", "The bag must belong to this coffee.", source
        )


def _set_primary(db: Session, photo: CoffeePhoto) -> None:
    """Move the primary flag in two flushed steps so the partial UNIQUE index holds."""
    for other in db.scalars(
        select(CoffeePhoto).where(
            CoffeePhoto.coffee_id == photo.coffee_id,
            CoffeePhoto.is_primary.is_(True),
            CoffeePhoto.id != photo.id,
        )
    ):
        other.is_primary = False
    db.flush()
    photo.is_primary = True
    db.flush()


def create_photo(db: Session, coffee_id: int, meta: UploadMeta, temp_path: Path) -> CoffeePhoto:
    final_path: Optional[Path] = None
    try:
        with write_transaction(db), guarded(db):
            _require_coffee(db, coffee_id)
            _check_bag(db, coffee_id, meta.bag_id, "query")
            count = db.scalar(
                select(func.count()).select_from(CoffeePhoto).where(CoffeePhoto.coffee_id == coffee_id)
            ) or 0
            if count >= MAX_PHOTOS_PER_COFFEE:
                raise ConflictError(
                    "photo_limit_reached",
                    f"A coffee can have at most {MAX_PHOTOS_PER_COFFEE} photos.",
                )
            duplicate = db.scalar(
                select(CoffeePhoto.id).where(
                    CoffeePhoto.coffee_id == coffee_id, CoffeePhoto.sha256 == meta.sha256
                )
            )
            if duplicate is not None:
                raise ConflictError(
                    "photo_duplicate", "This photo is already attached to the coffee."
                )
            position = db.scalar(
                select(func.coalesce(func.max(CoffeePhoto.position) + 1, 0)).where(
                    CoffeePhoto.coffee_id == coffee_id
                )
            )
            photo = CoffeePhoto(
                coffee_id=coffee_id,
                bag_id=meta.bag_id,
                kind=meta.kind,
                caption=meta.caption,
                storage_key=storage.new_storage_key(meta.info.content_type),
                content_type=meta.info.content_type,
                byte_size=meta.byte_size,
                width=meta.info.width,
                height=meta.info.height,
                sha256=meta.sha256,
                original_filename=meta.original_filename,
                is_primary=False,
                position=int(position or 0),
            )
            db.add(photo)
            db.flush()
            if count == 0 or meta.make_primary:
                _set_primary(db, photo)
            final_path = storage.path_for_key(photo.storage_key)
            final_path.parent.mkdir(exist_ok=True)
            os.replace(temp_path, final_path)
    except BaseException:
        if final_path is not None:
            final_path.unlink(missing_ok=True)
        raise
    finally:
        temp_path.unlink(missing_ok=True)
    db.refresh(photo)
    return photo


def list_photos(db: Session, coffee_id: int) -> list[CoffeePhoto]:
    _require_coffee(db, coffee_id)
    return list(db.scalars(_ordered(coffee_id)))


def get_photo(db: Session, photo_id: int) -> CoffeePhoto:
    photo = db.get(CoffeePhoto, photo_id)
    if photo is None:
        raise NotFoundError("Photo")
    return photo


def update_photo(db: Session, photo_id: int, data: PhotoUpdate) -> PhotoRead:
    photo = get_photo(db, photo_id)
    fields = data.model_dump(exclude_unset=True)
    if "bag_id" in fields:
        _check_bag(db, photo.coffee_id, fields["bag_id"], "body")
    with guarded(db):  # flushes map FK/UNIQUE to 409 and lock timeouts to 503
        if "bag_id" in fields:
            photo.bag_id = fields["bag_id"]
        if "kind" in fields:
            photo.kind = fields["kind"]
        if "caption" in fields:
            photo.caption = fields["caption"]
        if "outline" in fields:
            points = fields["outline"]
            photo.outline = None if points is None else json.dumps([[p["x"], p["y"]] for p in points])
            # Written even when unchanged here: another request may have changed the row since.
            flag_modified(photo, "outline")
        if fields.get("is_primary"):
            _set_primary(db, photo)
        db.flush()
        # Read before the commit: afterwards another request may already have replaced the row.
        saved = PhotoRead.model_validate(photo)
    commit(db)
    return saved


def delete_photo(db: Session, photo_id: int) -> None:
    photo = get_photo(db, photo_id)
    key, coffee_id, was_primary = photo.storage_key, photo.coffee_id, photo.is_primary
    with guarded(db):
        db.delete(photo)
        db.flush()
        if was_primary:
            successor = db.scalars(_ordered(coffee_id).limit(1)).first()
            if successor is not None:
                successor.is_primary = True
    commit(db)
    storage.remove_quietly([key])


def file_path(db: Session, photo_id: int) -> tuple[Path, str]:
    photo = get_photo(db, photo_id)
    try:
        path = storage.path_for_key(photo.storage_key)
    except ValueError:  # only reachable if the database was edited by hand
        raise NotFoundError("Photo file") from None
    if not path.is_file():
        raise NotFoundError("Photo file")
    return path, photo.content_type


def storage_keys_for_coffee(db: Session, coffee_id: int) -> list[str]:
    return list(db.scalars(select(CoffeePhoto.storage_key).where(CoffeePhoto.coffee_id == coffee_id)))


def primary_photos(db: Session, coffee_ids: list[int]) -> dict[int, tuple[Optional[int], int]]:
    """coffee_id -> (primary photo id, photo count) in ONE grouped query."""
    if not coffee_ids:
        return {}
    rows = db.execute(
        select(
            CoffeePhoto.coffee_id,
            func.max(case((CoffeePhoto.is_primary.is_(True), CoffeePhoto.id))),
            func.count(),
        )
        .where(CoffeePhoto.coffee_id.in_(coffee_ids))
        .group_by(CoffeePhoto.coffee_id)
    ).all()
    return {cid: (primary, int(n)) for cid, primary, n in rows}
