"""Phase 3D: coffee photographs (upload, validation, storage, serving, integrity)."""

import sqlite3
import struct
import zlib
from pathlib import Path

import pytest

from tests import dbraw
from alembic import command
from alembic.config import Config

from app.core.config import get_settings
from app.photos import maintenance, storage
from app.photos.models import MAX_PHOTO_BYTES
from app.photos.schema_checks import REQUIRED_INDEXES, REQUIRED_TRIGGERS
from tests.helpers import codes, make_coffee
from tests.inv_helpers import mk_bag

C = "/api/v1/coffees"
P = "/api/v1/photos"


def png(width: int = 3, height: int = 2, seed: int = 0) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    rows = (b"\x00" + bytes([seed % 256, 0, 0]) * width) * height
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def jpeg(width: int = 640, height: int = 480) -> bytes:
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


def webp_lossless(width: int = 5, height: int = 7) -> bytes:
    bits = (width - 1) | ((height - 1) << 14)
    data = b"\x2f" + struct.pack("<I", bits) + b"\x00" * 8
    chunk = b"VP8L" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", 4 + len(chunk)) + b"WEBP" + chunk


def webp_extended(width: int = 1200, height: int = 900) -> bytes:
    data = b"\x00\x00\x00\x00" + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    chunk = b"VP8X" + struct.pack("<I", len(data)) + data + b"\x00" * 8
    return b"RIFF" + struct.pack("<I", 4 + len(chunk)) + b"WEBP" + chunk


def upload(api, coffee_id: int, body: bytes, ctype: str = "image/png", **params):
    return api.post(f"{C}/{coffee_id}/photos", content=body, headers={"Content-Type": ctype}, params=params)


def photo_files() -> list[Path]:
    root = get_settings().resolved_data_dir / "photos"
    return [p for p in root.rglob("*") if p.is_file()] if root.exists() else []


# --- upload and retrieval -------------------------------------------------------


def test_upload_retrieve_and_primary(api):
    coffee = make_coffee(api)
    body = png(3, 2)
    r = upload(api, coffee["id"], body, kind="label", filename="Label Front.PNG", caption="  back  label ")
    assert r.status_code == 201, r.text
    photo = r.json()
    assert (photo["width"], photo["height"], photo["byte_size"]) == (3, 2, len(body))
    assert photo["kind"] == "label" and photo["is_primary"] is True and photo["position"] == 0
    assert photo["caption"] == "back label" and photo["original_filename"] == "Label Front.PNG"
    assert photo["file_url"] == f"{P}/{photo['id']}/file"

    f = api.get(photo["file_url"])
    assert f.status_code == 200 and f.content == body
    assert f.headers["content-type"] == "image/png"
    assert f.headers["x-content-type-options"] == "nosniff"
    # ADR-10: never immutable or shared-cacheable; the browser revalidates with the
    # session, and an unchanged file costs a 304.
    assert f.headers["cache-control"] == "private, no-cache"
    etag = f.headers["etag"]
    again = api.get(photo["file_url"], headers={"If-None-Match": etag})
    assert again.status_code == 304 and again.content == b""

    got = api.get(f"{C}/{coffee['id']}").json()
    assert got["primary_photo_id"] == photo["id"] and got["photo_count"] == 1
    listed = api.get(C).json()["items"][0]
    assert listed["primary_photo_id"] == photo["id"]

    # storage key is generated, never derived from the filename
    [stored] = photo_files()
    assert "Label" not in stored.name and stored.suffix == ".png"


@pytest.mark.parametrize(
    "body,ctype,dims",
    [(jpeg(640, 480), "image/jpeg", (640, 480)),
     (webp_lossless(5, 7), "image/webp", (5, 7)),
     (webp_extended(1200, 900), "image/webp", (1200, 900))],
)  # fmt: skip
def test_formats_and_dimensions(api, body, ctype, dims):
    r = upload(api, make_coffee(api)["id"], body, ctype)
    assert r.status_code == 201, r.text
    assert (r.json()["width"], r.json()["height"]) == dims


def test_ordering_set_primary_and_delete_promotes(api):
    cid = make_coffee(api)["id"]
    ids = [upload(api, cid, png(seed=i)).json()["id"] for i in range(3)]
    listed = api.get(f"{C}/{cid}/photos").json()
    assert [p["id"] for p in listed["items"]] == ids and listed["total"] == 3
    assert [p["is_primary"] for p in listed["items"]] == [True, False, False]

    r = api.patch(f"{P}/{ids[2]}", json={"is_primary": True})
    assert r.status_code == 200 and r.json()["is_primary"] is True
    assert [p["is_primary"] for p in api.get(f"{C}/{cid}/photos").json()["items"]] == [False, False, True]
    assert api.patch(f"{P}/{ids[0]}", json={"is_primary": False}).status_code == 422

    assert api.delete(f"{P}/{ids[2]}").status_code == 204
    after = api.get(f"{C}/{cid}/photos").json()["items"]
    assert [p["id"] for p in after] == ids[:2] and after[0]["is_primary"] is True
    assert len(photo_files()) == 2
    assert api.get(f"{P}/{ids[2]}/file").status_code == 404

    # upload with primary=true takes over
    new = upload(api, cid, png(seed=9), primary="true").json()
    assert new["is_primary"] and api.get(f"{C}/{cid}").json()["primary_photo_id"] == new["id"]


# --- validation -------------------------------------------------------------------


def test_invisible_caption_is_dropped_not_500(api):
    r = upload(api, make_coffee(api)["id"], png(), caption="\u200b\u2060")
    assert r.status_code == 201 and r.json()["caption"] is None


def test_rejects_unsupported_and_mismatched_content(api):
    cid = make_coffee(api)["id"]
    assert upload(api, cid, b"GIF89a....", "image/gif").status_code == 415
    assert upload(api, cid, png(), "application/octet-stream").status_code == 415
    r = upload(api, cid, b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image/png")
    assert r.status_code == 422 and codes(r) == ["unsupported_format"]
    r = upload(api, cid, png(), "image/jpeg")
    assert r.status_code == 422 and codes(r) == ["content_type_mismatch"]
    assert codes(upload(api, cid, b"", "image/png")) == ["empty_upload"]
    assert codes(upload(api, cid, b"\xff\xd8\xff\xe0\x00", "image/jpeg")) == ["invalid_image"]
    assert codes(upload(api, cid, webp_lossless()[:20], "image/webp")) == ["invalid_image"]
    assert codes(upload(api, cid, png(0, 5))) == ["dimensions_out_of_range"]
    assert photo_files() == []


@pytest.mark.parametrize(
    "name,code",
    [("../../etc/passwd.png", "suspicious_filename"),
     ("dir/photo.png", "suspicious_filename"),
     ("C:\\photo.png", "suspicious_filename"),
     (".hidden.png", "suspicious_filename"),
     ("bad\u202ename.png", "suspicious_filename"),
     ("shell.php", "unsupported_extension"),
     ("photo.jpg", "extension_mismatch")],
)  # fmt: skip
def test_rejects_suspicious_filenames(api, name, code):
    r = upload(api, make_coffee(api)["id"], png(), filename=name)
    assert r.status_code == 422 and codes(r) == [code]
    assert photo_files() == []


def test_size_limit_streaming_and_content_length(api):
    cid = make_coffee(api)["id"]
    too_big = png() + b"\x00" * (MAX_PHOTO_BYTES - len(png()) + 1)
    r = upload(api, cid, too_big)
    assert r.status_code == 413 and r.json()["code"] == "photo_too_large"

    def chunks():  # no Content-Length: the limit is enforced while streaming
        yield png()
        for _ in range(11):
            yield b"\x00" * (1024 * 1024)

    r = api.post(f"{C}/{cid}/photos", content=chunks(), headers={"Content-Type": "image/png"})
    assert r.status_code == 413
    exact = png() + b"\x00" * (MAX_PHOTO_BYTES - len(png()))
    assert upload(api, cid, exact).status_code == 201
    assert len(photo_files()) == 1  # no partial uploads left behind


def test_limit_duplicates_and_missing_coffee(api):
    cid = make_coffee(api)["id"]
    for i in range(10):
        assert upload(api, cid, png(seed=i)).status_code == 201
    r = upload(api, cid, png(seed=99))
    assert r.status_code == 409 and r.json()["code"] == "photo_limit_reached"
    other = make_coffee(api)["id"]
    assert upload(api, other, png(seed=1)).status_code == 201  # same bytes, other coffee
    r = upload(api, other, png(seed=1))
    assert r.status_code == 409 and r.json()["code"] == "photo_duplicate"
    assert upload(api, 999_999, png()).status_code == 404
    assert len(photo_files()) == 11


def test_bag_ownership(api):
    cid = make_coffee(api)["id"]
    own = mk_bag(api, cid)["bag"]["id"]
    foreign = mk_bag(api)["bag"]["id"]
    r = upload(api, cid, png(), bag_id=foreign)
    assert r.status_code == 422 and codes(r) == ["bag_not_for_coffee"]
    photo = upload(api, cid, png(), bag_id=own).json()
    assert photo["bag_id"] == own
    assert codes(api.patch(f"{P}/{photo['id']}", json={"bag_id": foreign})) == ["bag_not_for_coffee"]
    r = api.patch(f"{P}/{photo['id']}", json={"bag_id": None, "kind": "other"})
    assert r.status_code == 200 and r.json()["bag_id"] is None and r.json()["kind"] == "other"
    assert api.patch(f"{P}/{photo['id']}", json={"storage_key": "x"}).status_code == 422


# --- failure handling and cleanup -------------------------------------------------


def test_failed_commit_leaves_no_row_and_no_file(api, monkeypatch):
    from sqlalchemy.orm import Session

    cid = make_coffee(api)["id"]
    real_commit = Session.commit

    def boom(self):
        if any(type(o).__name__ == "CoffeePhoto" for o in self.new) or self.info.get("write_tx"):
            raise RuntimeError("disk full")
        return real_commit(self)

    monkeypatch.setattr(Session, "commit", boom)
    with pytest.raises(RuntimeError):
        upload(api, cid, png())
    monkeypatch.setattr(Session, "commit", real_commit)
    assert api.get(f"{C}/{cid}/photos").json()["total"] == 0
    assert photo_files() == []


def test_deleting_coffee_removes_photo_rows_and_files(api):
    cid = make_coffee(api)["id"]
    upload(api, cid, png(seed=1))
    upload(api, cid, png(seed=2))
    assert len(photo_files()) == 2
    assert api.delete(f"{C}/{cid}").status_code == 204
    assert photo_files() == []


def test_missing_file_is_404_and_maintenance_reports(api, capsys):
    cid = make_coffee(api)["id"]
    a = upload(api, cid, png(seed=1)).json()
    upload(api, cid, png(seed=2))
    files = sorted(photo_files())
    key_a = next(f for f in files if api.get(a["file_url"]).content == f.read_bytes())
    key_a.unlink()
    assert api.get(a["file_url"]).status_code == 404

    orphan = storage.photo_root() / "ab" / ("ab" + "0" * 30 + ".png")
    orphan.parent.mkdir(exist_ok=True)
    orphan.write_bytes(png())
    assert maintenance.check()[0] == set()  # young files are inside the grace period
    orphans, missing, _ = maintenance.check(min_age_s=0)
    assert orphans == {orphan.name} and missing == {key_a.name}
    assert maintenance.main(["--delete", "--min-age", "0"]) == 1  # missing files keep a non-zero status
    assert not orphan.exists() and len(photo_files()) == 1
    assert "missing" in capsys.readouterr().out


def test_storage_key_resolution_refuses_traversal(isolated_db):
    good = "0123456789abcdef0123456789abcdef.jpg"
    assert storage.path_for_key(good).parent.name == "01"
    for bad in ("../x.jpg", "0123456789abcdef0123456789abcdef.exe",
                "/etc/passwd", "0123456789ABCDEF0123456789ABCDEF.jpg", good + "/.."):  # fmt: skip
        with pytest.raises(ValueError):
            storage.path_for_key(bad)


# --- database backstops and migration ---------------------------------------------


def _raw(engine):
    return dbraw.raw()


def _row(coffee_id: int, n: int, bag_id=None) -> tuple:
    return (coffee_id, bag_id, "package", f"{n:032x}.png", "image/png", 10, 1, 1, f"{n:064x}", False, n, "2025-01-01 00:00:00")


INSERT = ("INSERT INTO coffee_photo (workspace_id, public_id, coffee_id, bag_id, kind, storage_key, content_type, byte_size, "
          "width, height, sha256, is_primary, position, created_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), ?,?,?,?,?,?,?,?,?,?,?,?)")  # fmt: skip


def test_triggers_enforce_limit_ownership_and_immutability(api, migrated_db):
    cid = make_coffee(api)["id"]
    foreign_bag = mk_bag(api)["bag"]["id"]
    other = make_coffee(api)["id"]
    con = _raw(migrated_db)
    try:
        for n in range(10):
            con.execute(INSERT, _row(cid, n + 1))
        with pytest.raises(dbraw.IntegrityError, match="coffee_photo_limit"):
            con.execute(INSERT, _row(cid, 50))
        with pytest.raises(dbraw.IntegrityError, match="coffee_photo_bag_mismatch"):
            con.execute(INSERT, _row(other, 60, foreign_bag))
        con.execute(INSERT, _row(other, 61))
        with pytest.raises(dbraw.IntegrityError, match="coffee_photo_bag_mismatch"):
            con.execute("UPDATE coffee_photo SET bag_id=? WHERE sha256=?", (foreign_bag, f"{61:064x}"))
        with pytest.raises(dbraw.IntegrityError, match="coffee_photo_immutable"):
            con.execute("UPDATE coffee_photo SET storage_key=? WHERE sha256=?", (f"{99:032x}.png", f"{61:064x}"))
        with pytest.raises(dbraw.IntegrityError, match=dbraw.UNIQUE):
            con.execute("UPDATE coffee_photo SET is_primary=TRUE WHERE coffee_id=?", (cid,))
        with pytest.raises(dbraw.IntegrityError, match=dbraw.CHECK):
            con.execute(INSERT, (other, None, "package", "../../evil.png", "image/png", 10, 1, 1, "f" * 64, False, 0, "2025-01-01"))
    finally:
        con.close()


@pytest.mark.sqlite_only("SQLite Alembic history (photo revision up/down); PostgreSQL has one baseline: tests/test_pg_migrations.py")
def test_photo_migration_lifecycle(isolated_db):
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    db = Path(get_settings().resolved_database_url.removeprefix("sqlite:///"))

    def schema(kind):
        con = sqlite3.connect(db)
        try:
            return {n for (n,) in con.execute("SELECT name FROM sqlite_master WHERE type=?", (kind,))}
        finally:
            con.close()

    command.upgrade(cfg, "e3a9d7c41f58")  # the photos revision (later revisions add their own triggers)
    assert set(REQUIRED_TRIGGERS) <= schema("trigger") and set(REQUIRED_INDEXES) <= schema("index")
    inventory_triggers = schema("trigger") - set(REQUIRED_TRIGGERS)
    command.downgrade(cfg, "c7e25b94d1a3")
    assert "coffee_photo" not in schema("table")
    assert schema("trigger") == inventory_triggers  # ledger triggers untouched
    command.upgrade(cfg, "head")
    assert "coffee_photo" in schema("table")
