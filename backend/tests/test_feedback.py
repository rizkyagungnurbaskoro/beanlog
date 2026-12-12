"""Beta feedback: authenticated, small, no secrets, optional metadata-free screenshot."""
import json

from app.core.config import get_settings
from app.feedback import router as fb
from tests.test_photos import png, jpeg
from tests.test_photo_metadata import jpeg_with_metadata, GPS

F = "/api/v1/feedback"


def _body(**over):
    return {"kind": "bug", "message": "The save button did nothing", "app": "ios", "app_version": "1.0.0 (7)".split()[0],
            "platform": "iOS 18.3", **over}


def test_requires_sign_in(client):
    assert client.post(F, json=_body()).status_code == 401


def test_submit_stores_one_line_without_secrets_or_records(api):
    r = api.post(F, json=_body())
    assert r.status_code == 201, r.text
    entries = fb.read_entries()
    assert len(entries) == 1 and entries[0]["id"] == r.json()["id"]
    assert set(entries[0]) == {"id", "at", "user", "kind", "message", "app", "app_version", "platform"}
    raw = (get_settings().resolved_data_dir / "feedback" / "feedback.jsonl").read_text()
    assert "password" not in raw and "token" not in raw
    mode = (get_settings().resolved_data_dir / "feedback" / "feedback.jsonl").stat().st_mode & 0o777
    assert mode == 0o600


def test_rejects_unknown_fields_bad_versions_and_empty_messages(api):
    assert api.post(F, json=_body(extra="x")).status_code == 422
    assert api.post(F, json=_body(app_version="<script>")).status_code == 422
    assert api.post(F, json=_body(message="   ")).status_code == 422
    assert api.post(F, json=_body(kind="spam")).status_code == 422
    assert api.post(F, json=_body(message="x" * 4001)).status_code == 422


def test_daily_limit(api):
    for _ in range(fb.MAX_PER_DAY):
        assert api.post(F, json=_body()).status_code == 201
    assert api.post(F, json=_body()).status_code == 429


def test_screenshot_is_stripped_single_and_only_for_the_author(api):
    fid = api.post(F, json=_body()).json()["id"]
    r = api.post(f"{F}/{fid}/screenshot", content=jpeg_with_metadata(6), headers={"Content-Type": "image/jpeg"})
    assert r.status_code == 204, r.text
    files = list((get_settings().resolved_data_dir / "feedback").glob(f"{fid}.*"))
    assert len(files) == 1 and GPS not in files[0].read_bytes()
    assert api.post(f"{F}/{fid}/screenshot", content=png(), headers={"Content-Type": "image/png"}).status_code == 409
    assert api.post(f"{F}/{'0' * 16}/screenshot", content=png(), headers={"Content-Type": "image/png"}).status_code == 404
