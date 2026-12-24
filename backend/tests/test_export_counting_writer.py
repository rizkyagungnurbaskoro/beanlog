"""Account export: capped on the bytes actually written, streamed, and read from one snapshot."""

import asyncio
import io
import json
import sqlite3
import tempfile
import zipfile
from types import SimpleNamespace

import pytest
from sqlalchemy import event

from app.account import export as export_module
from app.account import router as account_router
from app.db.session import get_engine
from app.feedback import service as feedback_service
from app.ops import account_portability as portability
from app.photos import storage
from tests import dbraw
from tests.account_helpers import populate
from tests.auth_helpers import authed_client

URL = "/api/v1/account/export"


def _workspace_of(email: str) -> int:
    return dbraw.read(
        "SELECT m.workspace_id FROM workspace_membership m JOIN user_account u ON u.id = m.user_id"
        " WHERE u.email_normalized = ?", (email.lower(),))[0][0]


def _send_feedback(api, message: str) -> None:
    body = {"kind": "bug", "message": message, "app": "web", "app_version": "1.0", "platform": "test"}
    assert api.post("/api/v1/feedback", json=body).status_code == 201


def _refused(response) -> None:
    assert response.status_code == 413, response.status_code
    assert set(response.json()) == {"detail", "code"} and response.json()["code"] == "export_too_large"
    assert "content-disposition" not in response.headers
    assert account_router._slots._value == account_router.MAX_CONCURRENT_EXPORTS


def _json_of(response, fmt: str) -> bytes:
    assert response.status_code == 200, response.text
    if fmt == "json":
        return response.content
    return zipfile.ZipFile(io.BytesIO(response.content)).read("export.json")


@pytest.mark.parametrize("fmt", ["json", "zip"])
def test_the_streamed_document_is_byte_for_byte_what_json_dumps_writes(api, fmt):
    populate(api, "same")
    _send_feedback(api, 'quotes " newline\n separator \u2028 caf\u00e9')
    response = api.get(URL, params={"format": fmt})
    raw = _json_of(response, fmt)
    document = json.loads(raw)
    assert raw == json.dumps(document, indent=1, ensure_ascii=False, sort_keys=True).encode()
    assert list(document["tables"]) == sorted(document["tables"]) and document["photos"] and document["feedback"]
    if fmt == "json":
        assert response.headers["content-length"] == str(len(raw))
        assert response.headers["content-type"] == "application/json"


def test_an_account_without_data_exports_empty_containers(api):
    raw = api.get(URL).content
    assert b'"tables": {}' in raw and b'"photos": []' in raw and b'"feedback": []' in raw
    assert raw == json.dumps(json.loads(raw), indent=1, ensure_ascii=False, sort_keys=True).encode()


@pytest.mark.parametrize("fmt", ["json", "zip"])
def test_the_json_cap_is_exact_on_written_bytes(api, monkeypatch, fmt):
    populate(api, "cap")
    size = len(_json_of(api.get(URL, params={"format": fmt}), fmt))
    monkeypatch.setattr(account_router, "MAX_EXPORT_JSON_BYTES", size)
    assert len(_json_of(api.get(URL, params={"format": fmt}), fmt)) == size
    monkeypatch.setattr(account_router, "MAX_EXPORT_JSON_BYTES", size - 1)
    _refused(api.get(URL, params={"format": fmt}))


@pytest.mark.parametrize("fmt", ["json", "zip"])
def test_the_export_stops_at_the_cap_without_reading_the_rest(api, monkeypatch, fmt):
    populate(api, "early")
    read: list[str] = []
    iter_rows = portability.iter_rows

    def counted(db, table, workspace_id):
        for row in iter_rows(db, table, workspace_id):
            read.append(table.name)
            yield row

    monkeypatch.setattr(portability, "iter_rows", counted)
    monkeypatch.setattr(portability, "collect_export", lambda *a: pytest.fail("the whole document was built"))
    monkeypatch.setattr(account_router, "MAX_EXPORT_JSON_BYTES", 2000)   # passed within the first rows
    _refused(api.get(URL, params={"format": fmt}))
    assert len(set(read)) <= 2 and "tasting" not in read


@pytest.mark.parametrize("fmt", ["json", "zip"])
def test_escaping_counts_as_the_bytes_it_becomes(api, monkeypatch, fmt):
    populate(api, "escape")
    ws = _workspace_of(api.account_email)
    size = len(_json_of(api.get(URL, params={"format": fmt}), fmt))
    # 3000 control characters are 3000 bytes in the database and 18000 in JSON
    dbraw.write("UPDATE tasting SET notes = ? WHERE workspace_id = ?", ("\x01" * 3000, ws), workspace_id=ws)
    monkeypatch.setattr(account_router, "MAX_EXPORT_JSON_BYTES", size + 9000)
    _refused(api.get(URL, params={"format": fmt}))


def test_long_strings_are_encoded_in_slices_to_the_same_json():
    text = ('a"\\\n\x00\u00e9\u2028\U0001f600' * export_module.CHUNK)[: 3 * export_module.CHUNK + 7]
    value = {text: [text, "", None, 1.5]}
    pieces = list(export_module._encode(value))
    assert "".join(pieces) == json.dumps(value, indent=1, ensure_ascii=False, sort_keys=True)
    assert max(map(len, pieces)) <= 6 * export_module.CHUNK


@pytest.mark.parametrize("fmt", ["json", "zip"])
def test_a_huge_value_is_never_encoded_whole(api, monkeypatch, fmt):
    populate(api, "huge")
    ws = _workspace_of(api.account_email)
    dbraw.write("UPDATE tasting SET notes = ? WHERE workspace_id = ?", ("n" * 4_000_000, ws), workspace_id=ws)
    encoded: list[int] = []

    def dumps(value, **kwargs):
        if isinstance(value, str):
            encoded.append(len(value))
        return json.dumps(value, **kwargs)

    monkeypatch.setattr(export_module, "json", SimpleNamespace(dumps=dumps))
    monkeypatch.setattr(account_router, "MAX_EXPORT_JSON_BYTES", 300_000)
    _refused(api.get(URL, params={"format": fmt}))
    assert max(encoded) == export_module.CHUNK
    assert sum(n for n in encoded if n == export_module.CHUNK) < 500_000   # stopped at the cap, not at the end


@pytest.mark.sqlite_only("PostgreSQL cannot store NUL in text")
def test_text_behind_a_nul_counts(api, monkeypatch):
    populate(api, "nul")
    ws = _workspace_of(api.account_email)
    size = len(api.get(URL).content)
    dbraw.write("UPDATE tasting SET notes = ? WHERE workspace_id = ?", ("a\x00" + "y" * 5000, ws), workspace_id=ws)
    monkeypatch.setattr(account_router, "MAX_EXPORT_JSON_BYTES", size + 1000)
    _refused(api.get(URL))


def test_a_file_larger_than_recorded_is_stopped_at_the_zip_cap(api, monkeypatch):
    populate(api, "grown")
    key = json.loads(api.get(URL).content)["photos"][0]["storage_key"]
    with storage.path_for_key(key).open("ab") as photo:
        photo.write(b"\0" * 500_000)   # the recorded byte_size stays small
    cap = 100_000
    monkeypatch.setattr(account_router, "MAX_ZIP_BYTES", cap)
    written: list[int] = []
    capped = export_module._CappedFile

    class Watched(capped):
        def write(self, data):
            out = super().write(data)
            written.append(self.file.tell())
            return out

    monkeypatch.setattr(export_module, "_CappedFile", Watched)
    _refused(api.get(URL, params={"format": "zip"}))
    assert max(written) <= cap


def test_the_zip_cap_is_exact_on_the_file_size(api, monkeypatch):
    populate(api, "exact")
    size = len(api.get(URL, params={"format": "zip"}).content)
    # the compressed timestamp can move the size by a few bytes between two exports
    monkeypatch.setattr(account_router, "MAX_ZIP_BYTES", size + 64)
    assert len(api.get(URL, params={"format": "zip"}).content) <= size + 64
    monkeypatch.setattr(account_router, "MAX_ZIP_BYTES", size - 64)
    _refused(api.get(URL, params={"format": "zip"}))


@pytest.mark.parametrize("fmt", ["json", "zip"])
def test_a_huge_shared_log_refuses_nobody_else(api, monkeypatch, fmt):
    _send_feedback(api, "mine")
    log = feedback_service.feedback_dir() / "feedback.jsonl"
    other = json.dumps({"id": "0" * 16, "user": "someone-else", "message": "x" * 4000}).encode() + b"\n"
    with log.open("ab") as out:
        out.write(other * (account_router.MAX_EXPORT_JSON_BYTES // len(other) + 1))
        out.write(b"y" * (feedback_service.MAX_LINE_BYTES * 2) + b"\n")   # not an entry, and overlong
    _send_feedback(api, "mine, after all that")
    assert log.stat().st_size > account_router.MAX_EXPORT_JSON_BYTES   # larger than a whole export may be
    document = json.loads(_json_of(api.get(URL, params={"format": fmt}), fmt))
    assert [e["message"] for e in document["feedback"]] == ["mine", "mine, after all that"]


@pytest.mark.parametrize("fmt", ["json", "zip"])
def test_own_feedback_counts_toward_the_cap(api, monkeypatch, fmt):
    for _ in range(5):
        _send_feedback(api, "z" * 2000)
    monkeypatch.setattr(account_router, "MAX_EXPORT_JSON_BYTES", 5000)
    _refused(api.get(URL, params={"format": fmt}))


def test_entries_appended_while_the_log_is_read_are_capped(api, monkeypatch):
    _send_feedback(api, "first")
    log = feedback_service.feedback_dir() / "feedback.jsonl"
    line = log.read_bytes()
    entries = feedback_service.iter_entries
    seen: list[int] = []

    def growing():
        for entry in entries():
            seen.append(1)
            if len(seen) < 1000:   # the log stays one line ahead of the reader
                with log.open("ab") as out:
                    out.write(line)
            yield entry

    monkeypatch.setattr(feedback_service, "iter_entries", growing)
    monkeypatch.setattr(account_router, "MAX_EXPORT_JSON_BYTES", 3000)
    _refused(api.get(URL))
    assert len(seen) < 50


@pytest.mark.parametrize("fmt", ["json", "zip"])
def test_the_log_is_opened_once_and_read_before_the_snapshot(api, monkeypatch, fmt):
    _send_feedback(api, "read me first")
    events: list[str] = []
    entries, snapshot = feedback_service.iter_entries, export_module.read_snapshot

    def read_log():
        events.append("log opened")
        yield from entries()
        events.append("log read")

    def open_snapshot(db):
        events.append("snapshot")
        snapshot(db)

    monkeypatch.setattr(feedback_service, "iter_entries", read_log)
    monkeypatch.setattr(export_module, "read_snapshot", open_snapshot)
    assert api.get(URL, params={"format": fmt}).status_code == 200
    assert events == ["log opened", "log read", "snapshot"]


def test_another_account_is_unaffected_by_one_over_the_cap(migrated_db, monkeypatch):
    with authed_client() as a, authed_client() as b:
        for _ in range(5):
            _send_feedback(a, "z" * 2000)
        monkeypatch.setattr(account_router, "MAX_EXPORT_JSON_BYTES", 5000)
        _refused(a.get(URL))
        assert b.get(URL).status_code == 200


def test_export_is_one_snapshot_while_another_connection_writes(api):
    populate(api, "snap")
    ws = _workspace_of(api.account_email)
    outcome: list[str] = []
    rename = "UPDATE coffee SET name = 'Renamed during export' WHERE workspace_id = ?"

    def write_between_reads(_conn, _cursor, statement, *_):
        # just before the coffee rows are read: earlier tables are read and written out
        if outcome or "coffee.name" not in statement or "FROM coffee \n" not in statement:
            return
        outcome.append("started")
        if dbraw.is_pg():
            dbraw.write(rename, (ws,), workspace_id=ws)
            outcome.append("committed")
            return
        writer = sqlite3.connect(dbraw._sqlite_path(), timeout=0)
        try:
            writer.execute(rename, (ws,))
            writer.commit()
            outcome.append("committed")
        except sqlite3.OperationalError as exc:
            outcome.append(str(exc))
        finally:
            writer.close()

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", write_between_reads)
    try:
        response = api.get(URL)
    finally:
        event.remove(engine, "before_cursor_execute", write_between_reads)
    assert response.status_code == 200
    # PostgreSQL lets the writer commit; SQLite holds it off until the snapshot ends.
    assert outcome == ["started", "committed" if dbraw.is_pg() else "database is locked"]
    assert "Renamed during export" not in response.text
    dbraw.write(rename, (ws,), workspace_id=ws)   # the snapshot was released
    assert "Renamed during export" in api.get(URL).text


@pytest.mark.parametrize("fmt", ["json", "zip"])
def test_the_slot_is_held_until_the_file_is_delivered(api, monkeypatch, fmt):
    free: list[int] = []
    chunks = account_router._chunks

    def watched(handle, release):
        for block in chunks(handle, release):
            free.append(account_router._slots._value)
            yield block

    monkeypatch.setattr(account_router, "_chunks", watched)
    assert api.get(URL, params={"format": fmt}).status_code == 200
    assert free and set(free) == {account_router.MAX_CONCURRENT_EXPORTS - 1}
    assert account_router._slots._value == account_router.MAX_CONCURRENT_EXPORTS


def test_a_client_gone_before_the_first_block_still_frees_the_slot_and_the_file():
    spool = tempfile.TemporaryFile()
    assert account_router._slots.acquire(blocking=False)
    response = account_router._ExportResponse(spool, media_type="application/json")

    async def receive():
        return {"type": "http.disconnect"}

    async def send(message):
        raise OSError("client gone")

    with pytest.raises(Exception):
        asyncio.run(response({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send))
    assert spool.closed and account_router._slots._value == account_router.MAX_CONCURRENT_EXPORTS


def test_a_photo_that_fails_half_way_fails_the_export(api_no_raise, monkeypatch):
    populate(api_no_raise, "torn")

    def torn(source, target, length):
        target.write(source.read(10))
        raise OSError("read failed")

    monkeypatch.setattr(export_module, "shutil", SimpleNamespace(copyfileobj=torn))
    response = api_no_raise.get(URL, params={"format": "zip"})
    assert response.status_code == 500 and "content-disposition" not in response.headers
    assert account_router._slots._value == account_router.MAX_CONCURRENT_EXPORTS


def test_a_missing_photo_stays_listed_and_is_left_out(api):
    populate(api, "lost")
    key = json.loads(api.get(URL).content)["photos"][0]["storage_key"]
    storage.path_for_key(key).unlink()
    response = api.get(URL, params={"format": "zip"})
    assert response.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert archive.namelist() == ["export.json"]
    assert json.loads(archive.read("export.json"))["photos"][0]["storage_key"] == key
