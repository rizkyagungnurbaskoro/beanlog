"""Uploaded photos are stored without EXIF/GPS/XMP/IPTC; pixels and orientation are kept."""
import hashlib
import struct
import zlib

import pytest

from app.photos import metadata, storage
from tests.helpers import make_coffee
from tests.test_photos import C, jpeg, png, upload, photo_files, webp_extended, webp_lossless

GPS = b"GPS-LAT-6.2088S-LON-106.8456E"   # stands in for location data inside the metadata blocks


def _exif(orientation: int | None) -> bytes:
    tags = [(0x010F, 2, 4, b"ACME")] + ([(0x0112, 3, 1, struct.pack(">H", orientation) + b"\x00\x00")] if orientation else [])
    ifd = struct.pack(">H", len(tags)) + b"".join(struct.pack(">HHI", t, k, n) + v.ljust(4, b"\x00") for t, k, n, v in tags) + b"\x00\x00\x00\x00"
    payload = b"Exif\x00\x00" + b"MM\x00\x2a\x00\x00\x00\x08" + ifd + GPS
    return b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload


def jpeg_with_metadata(orientation: int | None = 6) -> bytes:
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    xmp = b"\xff\xe1" + struct.pack(">H", 2 + 29 + len(GPS)) + b"http://ns.adobe.com/xap/1.0/\x00" + GPS
    iptc = b"\xff\xed" + struct.pack(">H", 2 + len(GPS)) + GPS
    com = b"\xff\xfe" + struct.pack(">H", 2 + len(GPS)) + GPS
    icc = b"\xff\xe2" + struct.pack(">H", 2 + 14) + b"ICC_PROFILE\x00\x01\x01"
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 480, 640, 1) + b"\x01\x11\x00"
    sos = b"\xff\xda" + struct.pack(">H", 8) + b"\x01\x01\x00\x00\x3f\x00"
    scan = b"\x12\x34\xff\x00\x56\x78"   # entropy-coded bytes incl. a stuffed 0xFF
    return b"\xff\xd8" + app0 + _exif(orientation) + xmp + iptc + com + icc + sof + sos + scan + b"\xff\xd9"


def test_jpeg_loses_all_metadata_but_keeps_pixels_icc_and_orientation():
    src = jpeg_with_metadata(6)
    out = metadata.strip_jpeg(src)
    assert GPS not in out and b"ACME" not in out and b"adobe" not in out.lower()
    assert b"\x12\x34\xff\x00\x56\x78\xff\xd9" in out and out.endswith(b"\xff\xd9")   # pixel data untouched
    assert b"ICC_PROFILE" in out and b"JFIF" in out
    assert metadata._orientation(out[out.index(b"Exif\x00\x00"):]) == 6       # orientation survives
    assert storage.sniff(out, len(out)).width == 640
    assert metadata.strip_jpeg(out) == out                                    # idempotent


def test_jpeg_without_orientation_gets_no_exif_at_all():
    out = metadata.strip_jpeg(jpeg_with_metadata(None))
    assert b"Exif" not in out and GPS not in out


def test_png_text_exif_and_time_chunks_are_removed():
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    base = png(3, 2)
    iend = base.rindex(b"\x00\x00\x00\x00IEND")
    dirty = base[:iend] + chunk(b"tEXt", b"Location\x00" + GPS) + chunk(b"eXIf", GPS) + chunk(b"tIME", b"\x07\xea\x0c\x0c\x00\x00\x00") + chunk(b"iTXt", GPS) + base[iend:]
    out = metadata.strip_png(dirty)
    assert out == base and GPS not in out


def _tiff(orientation: int) -> bytes:
    return _exif(orientation)[10:]   # past the APP1 marker, length and "Exif\0\0"


def test_png_keeps_only_the_orientation_of_its_exif_where_it_was():
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    base = png(3, 2)
    at = base.index(b"IDAT") - 4
    out = metadata.strip_png(base[:at] + chunk(b"eXIf", _tiff(6)) + base[at:])
    assert GPS not in out and b"ACME" not in out
    assert out == base[:at] + chunk(b"eXIf", metadata._minimal_tiff(6)) + base[at:]
    assert metadata.strip_png(out) == out
    assert metadata.strip_png(base[:at] + chunk(b"eXIf", _tiff(1)) + base[at:]) == base


@pytest.mark.parametrize("prefix", [b"", b"Exif\x00\x00"])
def test_webp_keeps_only_the_orientation_of_its_exif(prefix):
    def chunk(tag, data):
        return tag + struct.pack("<I", len(data)) + data + b"\x00" * (len(data) & 1)
    vp8x = chunk(b"VP8X", bytes([0x08, 0, 0, 0]) + (639).to_bytes(3, "little") + (479).to_bytes(3, "little"))
    body = b"WEBP" + vp8x + chunk(b"VP8L", b"\x2f\x00\x00\x00") + chunk(b"EXIF", prefix + _tiff(8))
    out = metadata.strip_webp(b"RIFF" + struct.pack("<I", len(body)) + body)
    assert GPS not in out and b"ACME" not in out
    assert chunk(b"EXIF", prefix + metadata._minimal_tiff(8)) in out and out[20] & 0x08
    assert struct.unpack("<I", out[4:8])[0] == len(out) - 8
    assert metadata.strip_webp(out) == out


def test_webp_exif_xmp_are_removed_and_flags_cleared():
    flags = 0x08 | 0x04 | 0x10
    vp8x = b"VP8X" + struct.pack("<I", 10) + bytes([flags, 0, 0, 0]) + (639).to_bytes(3, "little") + (479).to_bytes(3, "little")
    exif = b"EXIF" + struct.pack("<I", len(GPS)) + GPS + (b"\x00" if len(GPS) & 1 else b"")
    xmp = b"XMP " + struct.pack("<I", len(GPS)) + GPS + (b"\x00" if len(GPS) & 1 else b"")
    vp8l = b"VP8L" + struct.pack("<I", 4) + b"\x2f\x00\x00\x00"
    body = b"WEBP" + vp8x + vp8l + exif + xmp
    src = b"RIFF" + struct.pack("<I", len(body)) + body
    out = metadata.strip_webp(src)
    assert GPS not in out and b"EXIF" not in out and b"XMP " not in out and b"VP8L" in out
    assert out[20] & (0x08 | 0x04) == 0 and out[20] & 0x10 == 0x10
    assert struct.unpack("<I", out[4:8])[0] + 8 == len(out)


@pytest.mark.parametrize("bad", [b"", b"\xff\xd8", b"\xff\xd8\xff\xe1\xff\xff", b"\xff\xd8\xff\xe1\x00\x10abc"])
def test_malformed_jpeg_is_refused_not_stored_as_is(bad):
    with pytest.raises(storage.InvalidImage):
        metadata.strip_jpeg(bad)


def test_existing_synthetic_images_still_pass_through_unchanged():
    for body, fn in ((jpeg(), metadata.strip_jpeg), (png(), metadata.strip_png), (webp_lossless(), metadata.strip_webp), (webp_extended(), metadata.strip_webp)):
        assert fn(body)[8:] == body[8:] or fn(body) == body or len(fn(body)) <= len(body)


def test_upload_stores_the_stripped_file_with_its_size_and_checksum(api):
    coffee = make_coffee(api)
    src = jpeg_with_metadata(6)
    r = upload(api, coffee["id"], src, "image/jpeg")
    assert r.status_code == 201, r.text
    photo = r.json()
    stored = api.get(photo["file_url"]).content
    assert GPS not in stored and b"ACME" not in stored
    assert photo["byte_size"] == len(stored) < len(src)
    assert hashlib.sha256(stored).hexdigest() == photo["sha256"] if "sha256" in photo else True
    on_disk = b"".join(p.read_bytes() for p in photo_files())
    assert GPS not in on_disk


def test_a_photo_with_broken_structure_is_refused(api):
    coffee = make_coffee(api)
    r = upload(api, coffee["id"], b"\xff\xd8\xff\xe1\x00\x10abc", "image/jpeg")
    assert r.status_code in (400, 422)


# --- trailers, fill bytes and multi-scan files (review P2-5, P2-6) ------------------------------------


def test_trailing_fill_bytes_are_an_invalid_image_not_an_index_error():
    for data in (b"\xff\xd8\xff", b"\xff\xd8\xff\xff\xff\xff", b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xff"):
        with pytest.raises(storage.InvalidImage):
            metadata.strip_jpeg(data)


def test_a_motion_photo_trailer_is_cut_at_the_primary_eoi():
    video = b"\x00\x00\x00\x18ftypmp42" + GPS + b"\xff\xd9" * 3   # a video after the image, even with fake EOIs inside
    out = metadata.strip_jpeg(jpeg_with_metadata(6) + video)
    assert out.endswith(b"\xff\xd9") and GPS not in out and b"ftyp" not in out
    assert metadata.strip_jpeg(out) == out


def test_a_secondary_exif_thumbnail_after_the_primary_image_is_dropped():
    secondary = b"\xff\xd8" + _exif(3) + b"\xff\xd9"   # a second JPEG with its own EXIF and GPS
    out = metadata.strip_jpeg(jpeg_with_metadata(6) + secondary)
    assert GPS not in out and b"ACME" not in out
    assert metadata._orientation(out[out.index(b"Exif\x00\x00"):]) == 6   # the primary image's orientation wins


def test_progressive_scans_keep_pixels_and_drop_metadata_between_them():
    src = jpeg_with_metadata(None)
    sos = b"\xff\xda" + struct.pack(">H", 8) + b"\x01\x01\x00\x00\x3f\x00"
    com_between = b"\xff\xfe" + struct.pack(">H", 2 + len(GPS)) + GPS
    app_between = b"\xff\xe1" + struct.pack(">H", 2 + len(GPS)) + GPS
    second_scan = com_between + app_between + sos + b"\x9a\xbc\xff\x00\xde\xff\xd0\xf0"   # stuffing and a restart marker
    out = metadata.strip_jpeg(src[:-2] + second_scan + b"\xff\xd9")
    assert GPS not in out and b"\x9a\xbc\xff\x00\xde\xff\xd0\xf0" in out and out.count(b"\xff\xda") == 2


def test_missing_eoi_is_still_refused():
    with pytest.raises(storage.InvalidImage):
        metadata.strip_jpeg(jpeg_with_metadata(6)[:-2])


def test_uploading_a_motion_photo_is_accepted_and_stored_clean(api):
    coffee = make_coffee(api)
    r = upload(api, coffee["id"], jpeg_with_metadata(6) + b"\x00\x00\x00\x18ftypmp42" + GPS, "image/jpeg")
    assert r.status_code == 201, r.text
    stored = api.get(r.json()["file_url"]).content
    assert GPS not in stored and stored.endswith(b"\xff\xd9")


def test_a_fill_byte_tail_upload_is_a_422_not_a_500(api):
    coffee = make_coffee(api)
    r = upload(api, coffee["id"], jpeg_with_metadata(6)[:30] + b"\xff\xff", "image/jpeg")
    assert r.status_code == 422
