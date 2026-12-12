"""Photo files on disk: generated keys, safe paths, format sniffing.

Only header checks are performed: the leading signature and the declared pixel
dimensions. That does NOT prove a file is a fully valid, decodable image. Nothing is
re-encoded, but every upload is rewritten without EXIF/GPS/XMP/IPTC metadata before it is
stored (``app.photos.metadata``). No image-processing dependency is used.
"""

import logging
import re
import secrets
import struct
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.core.config import get_settings
from app.photos.models import MAX_DIMENSION

logger = logging.getLogger(__name__)

PHOTO_DIRNAME = "photos"
INCOMING_DIRNAME = ".incoming"
HEADER_BYTES = 512 * 1024  # enough to find a JPEG frame header after large APP segments
_KEY = re.compile(r"[0-9a-f]{32}\.(jpg|png|webp)")
EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
_FILENAME_EXT = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
MAX_FILENAME = 255


class InvalidImage(ValueError):
    """The bytes are not a supported image (message is a constant)."""


@dataclass(frozen=True)
class ImageInfo:
    content_type: str
    width: int
    height: int


def photo_root() -> Path:
    root = get_settings().resolved_data_dir / PHOTO_DIRNAME
    root.mkdir(exist_ok=True)
    return root


def incoming_dir() -> Path:
    path = photo_root() / INCOMING_DIRNAME
    path.mkdir(exist_ok=True)
    return path


def new_storage_key(content_type: str) -> str:
    return f"{secrets.token_hex(16)}.{EXTENSIONS[content_type]}"


def path_for_key(key: str) -> Path:
    """Resolve a generated key to its file. Anything else is refused, so no
    user-controlled or database-tampered value can escape the photo root."""
    if _KEY.fullmatch(key) is None:
        raise ValueError("invalid storage key")
    root = photo_root().resolve()
    path = (root / key[:2] / key).resolve()
    if path.parent.parent != root:
        raise ValueError("invalid storage key")
    return path


def remove_quietly(keys: list[str]) -> None:
    """Best-effort unlink after a committed delete. Failures leave orphans that
    ``python -m app.photos.maintenance`` reports and can remove."""
    for key in keys:
        try:
            path_for_key(key).unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not remove photo file %s; left as an orphan", key)


# --- filename -----------------------------------------------------------------


def check_filename(name: Optional[str]) -> Optional[str]:
    """Return a display-only filename, or raise ValueError if it looks unsafe.

    The name is never used to build a path. Rejected: path separators, traversal,
    hidden names, control/format characters, over-long names, unsupported extensions.
    """
    if name is None:
        return None
    name = name.strip()
    if not name:
        return None
    if (
        len(name) > MAX_FILENAME
        or "/" in name
        or "\\" in name
        or name.startswith(".")
        or ".." in name
        or any(unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp") for ch in name)
    ):
        raise ValueError("suspicious_filename")
    if "." in name and filename_type(name) is None:
        raise ValueError("unsupported_extension")
    return name


def filename_type(name: str) -> Optional[str]:
    return _FILENAME_EXT.get(name.rsplit(".", 1)[-1].lower()) if "." in name else None


# --- sniffing -----------------------------------------------------------------


def sniff(header: bytes, total_size: int) -> ImageInfo:
    """Detect JPEG/PNG/WebP from the leading bytes and read pixel dimensions."""
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        info = _png(header)
    elif header.startswith(b"\xff\xd8\xff"):
        info = _jpeg(header)
    elif header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        info = _webp(header, total_size)
    else:
        raise InvalidImage("unsupported_format")
    if not (1 <= info.width <= MAX_DIMENSION and 1 <= info.height <= MAX_DIMENSION):
        raise InvalidImage("dimensions_out_of_range")
    return info


def _png(b: bytes) -> ImageInfo:
    if len(b) < 24 or b[12:16] != b"IHDR":
        raise InvalidImage("invalid_image")
    width, height = struct.unpack(">II", b[16:24])
    return ImageInfo("image/png", width, height)


_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def _jpeg(b: bytes) -> ImageInfo:
    i = 2
    while i + 4 <= len(b):
        if b[i] != 0xFF:
            raise InvalidImage("invalid_image")
        marker = b[i + 1]
        if marker == 0xFF:  # fill byte
            i += 1
            continue
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:  # standalone markers
            i += 2
            continue
        if marker in (0xD9, 0xDA):  # end of image / start of scan before a frame header
            break
        (length,) = struct.unpack(">H", b[i + 2 : i + 4])
        if length < 2:
            raise InvalidImage("invalid_image")
        if marker in _SOF:
            if i + 9 > len(b):
                break
            height, width = struct.unpack(">HH", b[i + 5 : i + 9])
            return ImageInfo("image/jpeg", width, height)
        i += 2 + length
    raise InvalidImage("invalid_image")


def _webp(b: bytes, total_size: int) -> ImageInfo:
    (riff_size,) = struct.unpack("<I", b[4:8])
    if riff_size + 8 > total_size or len(b) < 30:
        raise InvalidImage("invalid_image")  # truncated
    chunk, data = b[12:16], b[20:]
    if chunk == b"VP8 " and data[3:6] == b"\x9d\x01\x2a":
        width, height = struct.unpack("<HH", data[6:10])
        return ImageInfo("image/webp", width & 0x3FFF, height & 0x3FFF)
    if chunk == b"VP8L" and data[0] == 0x2F:
        (bits,) = struct.unpack("<I", data[1:5])
        return ImageInfo("image/webp", (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
    if chunk == b"VP8X":
        width = int.from_bytes(data[4:7], "little") + 1
        height = int.from_bytes(data[7:10], "little") + 1
        return ImageInfo("image/webp", width, height)
    raise InvalidImage("invalid_image")


# --- maintenance --------------------------------------------------------------


def _older_than(path: Path, cutoff: float) -> bool:
    try:
        return path.stat().st_mtime < cutoff
    except FileNotFoundError:  # removed concurrently (e.g. an upload finished)
        return False


def stale_incoming(min_age_s: float = 3600) -> list[Path]:
    """Partial uploads left by a crash or killed process."""
    cutoff = time.time() - min_age_s
    return [p for p in incoming_dir().glob("*.part") if _older_than(p, cutoff)]


def stored_keys(min_age_s: float = 0) -> set[str]:
    """Keys of stored files older than ``min_age_s`` (a renamed upload keeps the
    temp file's recent mtime, so a grace period skips uploads still committing)."""
    cutoff = time.time() - min_age_s
    return {
        p.name
        for p in photo_root().glob("??/*")
        if _KEY.fullmatch(p.name) and p.parent.name == p.name[:2] and _older_than(p, cutoff)
    }
