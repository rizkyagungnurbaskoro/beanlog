"""Shared streaming image upload (coffee photos and visit photos).

The raw request body (``Content-Type: image/jpeg|png|webp``) streams to a bounded
temp file: the 10 MB limit is enforced while reading, the header is sniffed, the
declared type and filename extension must agree with the bytes. The temp file is
always removed on exit; a service moves it into place inside its transaction.
"""

import hashlib
import os
import secrets
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import AsyncIterator, Optional

from fastapi import Request

from app.photos import metadata, storage
from app.photos.models import CONTENT_TYPES, MAX_PHOTO_BYTES
from app.photos.service import PayloadTooLargeError, UnsupportedMediaTypeError, field_error

_FILENAME_MESSAGES = {
    "suspicious_filename": "The filename contains unsafe characters or path elements.",
    "unsupported_extension": "The filename extension must be .jpg, .jpeg, .png or .webp.",
}
_IMAGE_MESSAGES = {
    "unsupported_format": "The file is not a JPEG, PNG or WebP image.",
    "invalid_image": "The image header is malformed or truncated.",
    "dimensions_out_of_range": "Image dimensions must be between 1 and 20000 pixels.",
}


@dataclass(frozen=True)
class Received:
    path: Path
    info: storage.ImageInfo
    byte_size: int
    sha256: str
    original_filename: Optional[str]


def _declared_type(request: Request) -> str:
    declared = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if declared not in CONTENT_TYPES:
        raise UnsupportedMediaTypeError()
    return declared


def _content_length(request: Request) -> None:
    raw = request.headers.get("content-length")
    if raw is not None and raw.isdigit() and int(raw) > MAX_PHOTO_BYTES:
        raise PayloadTooLargeError()


@asynccontextmanager
async def receive_image(request: Request, filename: Optional[str]) -> AsyncIterator[Received]:
    """Validate and stream the body; may raise ``starlette.requests.ClientDisconnect``."""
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
        # Privacy: store the picture without EXIF/GPS/XMP/IPTC (pixels untouched). The stored size and
        # checksum are those of the stripped file.
        try:
            clean = metadata.strip_metadata(temp_path.read_bytes(), info.content_type)
        except storage.InvalidImage as exc:
            code = str(exc)
            raise field_error("body", code, _IMAGE_MESSAGES[code], "body") from None
        rewritten = temp_path.with_suffix(".clean")
        try:
            with open(rewritten, "xb") as out:
                out.write(clean)
                out.flush()
                os.fsync(out.fileno())
            os.replace(rewritten, temp_path)
        finally:
            rewritten.unlink(missing_ok=True)
        yield Received(temp_path, info, len(clean), hashlib.sha256(clean).hexdigest(), original_filename)
    finally:
        temp_path.unlink(missing_ok=True)
