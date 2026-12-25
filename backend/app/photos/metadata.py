"""Remove location and device metadata from uploaded photos (no image library).

A photo taken on a phone carries EXIF (often GPS coordinates, device model, timestamps), XMP and
IPTC text. Every upload is rewritten without them before it is stored, so a friend's home
location never reaches the volume or the backups. Pixel data is copied byte for byte (nothing is
re-encoded). The one EXIF value that affects how the picture looks, orientation, is kept as a
minimal EXIF block that holds only that tag, so a stored photo is turned the same way as the file
that was chosen (its bag outline is fitted on that file). A file that cannot be parsed is refused rather than
stored unchanged.

JPEG: APP1 (EXIF, XMP), APP3-APP13 (IPTC, Photoshop, vendor data), APP15 and COM are dropped;
JFIF, ICC profile (APP2) and Adobe colour (APP14) are kept.
PNG: tEXt, zTXt, iTXt and tIME chunks are dropped; eXIf is dropped or cut down to the orientation.
WebP: XMP is dropped, EXIF is dropped or cut down to the orientation; the VP8X flags follow.
"""

import struct
import zlib

from app.photos.storage import InvalidImage

_STANDALONE = {0x01, *range(0xD0, 0xD8), 0xD8, 0xD9}
_DROP_JPEG = {0xE1, *range(0xE3, 0xEE), 0xEF, 0xFE}   # APP1, APP3-APP13, APP15, COM
_DROP_PNG = {b"tEXt", b"zTXt", b"iTXt", b"tIME"}


def _orientation(exif: bytes) -> int:
    """The EXIF orientation (1-8) from an APP1 payload that starts with ``Exif\\0\\0``; 1 if absent."""
    try:
        tiff = exif[6:]
        order = {b"II": "<", b"MM": ">"}[tiff[:2]]
        (ifd,) = struct.unpack(order + "I", tiff[4:8])
        (count,) = struct.unpack(order + "H", tiff[ifd:ifd + 2])
        for i in range(min(count, 64)):
            at = ifd + 2 + 12 * i
            tag, kind, n = struct.unpack(order + "HHI", tiff[at:at + 8])
            if tag == 0x0112 and kind == 3 and n == 1:
                (value,) = struct.unpack(order + "H", tiff[at + 8:at + 10])
                return value if 1 <= value <= 8 else 1
    except (KeyError, struct.error, IndexError):
        pass
    return 1


def _minimal_tiff(orientation: int) -> bytes:
    return b"MM\x00\x2a\x00\x00\x00\x08" + struct.pack(">H", 1) + struct.pack(">HHIHH", 0x0112, 3, 1, orientation, 0) + b"\x00\x00\x00\x00"


def _minimal_exif(orientation: int) -> bytes:
    payload = b"Exif\x00\x00" + _minimal_tiff(orientation)
    return b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload


def strip_jpeg(data: bytes) -> bytes:
    """Rewrite a JPEG without metadata, keeping only the primary image.

    Markers are walked between the scans too (progressive files have several), so APPn/COM segments
    that sit between or after scans are dropped like the ones in the header. Everything after the
    primary image's EOI (a motion photo's video, a second EXIF-bearing thumbnail, an MPF trailer) is
    truncated rather than refused. A file without an EOI, or with a malformed segment, is refused."""
    n = len(data)
    if data[:2] != b"\xff\xd8":
        raise InvalidImage("invalid_image")
    orientation = 1
    seen_exif = False
    kept: list[bytes] = []
    pos = 2
    while True:
        if pos + 2 > n or data[pos] != 0xFF:
            raise InvalidImage("invalid_image")
        while pos < n and data[pos] == 0xFF:   # fill bytes
            pos += 1
        if pos >= n:   # only fill bytes to the end of the file
            raise InvalidImage("invalid_image")
        marker = data[pos]
        pos += 1
        if marker in _STANDALONE:
            kept.append(bytes([0xFF, marker]))
            if marker == 0xD9:   # EOI: the primary image ends here, whatever follows is dropped
                head = b"\xff\xd8" + (_minimal_exif(orientation) if orientation != 1 else b"")
                return head + b"".join(kept[:-1]) + b"\xff\xd9"
            continue
        if pos + 2 > n:
            raise InvalidImage("invalid_image")
        (length,) = struct.unpack(">H", data[pos:pos + 2])
        end = pos + length
        if length < 2 or end > n:
            raise InvalidImage("invalid_image")
        segment = data[pos:end]
        if marker == 0xE1 and segment[2:8] == b"Exif\x00\x00" and not seen_exif:
            seen_exif = True   # the first EXIF block belongs to the primary image
            orientation = _orientation(segment[2:])
        if marker not in _DROP_JPEG:
            kept.append(bytes([0xFF, marker]) + segment)
        pos = end
        if marker == 0xDA:   # entropy-coded data up to the next real marker
            start = pos
            while True:
                i = data.find(b"\xff", pos)
                if i == -1 or i + 1 >= n:
                    raise InvalidImage("invalid_image")
                follower = data[i + 1]
                if follower == 0x00 or 0xD0 <= follower <= 0xD7:   # stuffed byte, restart marker
                    pos = i + 2
                elif follower == 0xFF:   # fill
                    pos = i + 1
                else:
                    break
            kept.append(data[start:i])
            pos = i


def strip_png(data: bytes) -> bytes:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise InvalidImage("invalid_image")
    out = bytearray(data[:8])
    pos = 8
    seen_end = False
    seen_exif = False
    while pos < len(data):
        if pos + 12 > len(data):
            raise InvalidImage("invalid_image")
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        kind = data[pos + 4:pos + 8]
        end = pos + 12 + length
        if end > len(data):
            raise InvalidImage("invalid_image")
        if kind == b"eXIf":
            # The payload is bare TIFF. It stays where it was, so viewers treat it as before.
            orientation = 1 if seen_exif else _orientation(b"Exif\x00\x00" + data[pos + 8:end - 4])
            seen_exif = True
            if orientation != 1:
                tiff = _minimal_tiff(orientation)
                out += struct.pack(">I", len(tiff)) + kind + tiff + struct.pack(">I", zlib.crc32(kind + tiff))
        elif kind not in _DROP_PNG:
            out += data[pos:end]
        seen_end = kind == b"IEND"
        pos = end
        if seen_end:
            break
    if not seen_end:   # anything after IEND carries no pixels and is dropped
        raise InvalidImage("invalid_image")
    return bytes(out)


def strip_webp(data: bytes) -> bytes:
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise InvalidImage("invalid_image")
    (declared,) = struct.unpack("<I", data[4:8])
    if declared + 8 > len(data) or declared < 4:
        raise InvalidImage("invalid_image")
    data = data[:declared + 8]   # bytes after the RIFF container are dropped
    body = bytearray()
    flags_at = None
    oriented = False
    pos = 12
    while pos < len(data):
        if pos + 8 > len(data):
            raise InvalidImage("invalid_image")
        kind = data[pos:pos + 4]
        (size,) = struct.unpack("<I", data[pos + 4:pos + 8])
        end = pos + 8 + size + (size & 1)
        if end == len(data) + 1 and size & 1:   # a last chunk without its pad byte
            end = len(data)
        if end > len(data):
            raise InvalidImage("invalid_image")
        chunk = bytearray(data[pos:end])
        if kind == b"EXIF" and not oriented:
            payload = bytes(data[pos + 8:pos + 8 + size])
            prefix = b"Exif\x00\x00" if payload.startswith(b"Exif\x00\x00") else b""
            orientation = _orientation(b"Exif\x00\x00" + payload[len(prefix):])
            if orientation != 1:
                oriented = True
                kept = prefix + _minimal_tiff(orientation)
                body += kind + struct.pack("<I", len(kept)) + kept + b"\x00" * (len(kept) & 1)
        elif kind not in (b"EXIF", b"XMP "):
            if kind == b"VP8X" and size >= 10:
                chunk[8] &= ~(0x08 | 0x04) & 0xFF   # no EXIF, no XMP
                flags_at = len(body) + 8
            body += chunk
        pos = end
    if oriented and flags_at is not None:
        body[flags_at] |= 0x08
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WEBP" + bytes(body)


def strip_metadata(data: bytes, content_type: str) -> bytes:
    if content_type == "image/jpeg":
        return strip_jpeg(data)
    if content_type == "image/png":
        return strip_png(data)
    if content_type == "image/webp":
        return strip_webp(data)
    raise InvalidImage("unsupported_format")
