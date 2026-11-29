"""Sweep: failure bodies of inventory endpoints leak no SQL, tokens, paths or submitted values."""

import pytest

from tests.helpers import SENTINEL, make_coffee
from tests.inv_helpers import B, C, G250, assert_clean, cancel, consume, events, finish, mk_bag, post

KEY = "sweep-key-0001"
HDR = {"Idempotency-Key": KEY}


@pytest.fixture
def ctx(api, clock):
    cid = make_coffee(api)["id"]
    bag = mk_bag(api, cid)["bag"]["id"]
    ev = consume(api, bag, 100).json()["events"][0]["id"]
    finished = mk_bag(api, cid)["bag"]["id"]
    finish(api, finished, disposition="consumed")
    cancelled = mk_bag(api, cid)["bag"]["id"]
    cancel(api, cancelled)
    return {"cid": cid, "bag": bag, "ev": ev, "fin": finished, "can": cancelled, "api": api}


def failures(c):
    b, cid, ev = c["bag"], c["cid"], c["ev"]
    S = SENTINEL
    return [
        ("404 bag", "get", f"{B}/999", None, None, 404),
        ("404 coffee", "post", f"{C}/999/bags", {"purchased_weight_mg": 5}, HDR, 404),
        ("insufficient + reason", "post", f"{B}/{b}/consumption", {"weight_mg": G250, "reason": S}, HDR, 409),
        ("bad weight string", "post", f"{B}/{b}/consumption", {"weight_mg": S}, HDR, 422),
        ("bad weight float", "post", f"{B}/{b}/discard", {"weight_mg": 1.5, "reason": S}, HDR, 422),
        ("bad price", "post", f"{C}/{cid}/bags", {"purchased_weight_mg": 5, "price": S, "currency": "USD"}, HDR, 422),
        ("bad currency", "post", f"{C}/{cid}/bags", {"purchased_weight_mg": 5, "price": "5", "currency": S}, HDR, 422),
        ("bad date", "post", f"{C}/{cid}/bags", {"purchased_weight_mg": 5, "roast_date": S}, HDR, 422),
        ("bad timestamp", "post", f"{B}/{b}/adjustment", {"delta_mg": 5, "reason": "r", "occurred_at": S}, HDR, 422),
        ("adjustment no reason", "post", f"{B}/{b}/adjustment", {"delta_mg": 5, "reason": " "}, HDR, 422),
        ("unsafe unknown field", "post", f"{B}/{b}/consumption", {"weight_mg": 5, "../../etc/passwd": S}, HDR, 422),
        ("bad key", "post", f"{B}/{b}/consumption", {"weight_mg": 5}, {"Idempotency-Key": f"{S} bad"}, 422),
        ("missing key", "post", f"{B}/{b}/consumption", {"weight_mg": 5}, None, 422),
        ("correction invalid target", "post", f"{B}/{b}/events/{events_first(c)}/correction",
         {"delta_mg": 5, "reason": S}, HDR, 409),
        ("correction flip", "post", f"{B}/{b}/events/{ev}/correction", {"delta_mg": 999999, "reason": S}, HDR, 409),
        ("correction 404", "post", f"{B}/{b}/events/9999/correction", {"delta_mg": 5, "reason": S}, HDR, 404),
        ("finish no disposition", "post", f"{B}/{b}/finish", {}, HDR, 409),
        ("finish finished", "post", f"{B}/{c['fin']}/finish", {}, HDR, 409),
        ("reopen active", "post", f"{B}/{b}/reopen", {"reason": S}, HDR, 409),
        ("reopen cancelled", "post", f"{B}/{c['can']}/reopen", {}, HDR, 409),
        ("cancel opened/used", "post", f"{B}/{b}/cancel", {"reason": S}, HDR, 409),
        ("cancelled patch", "patch", f"{B}/{c['can']}", {"notes": S}, None, 409),
        ("patch immutable", "patch", f"{B}/{b}", {"purchased_weight_mg": 5, "notes": S}, None, 422),
        ("open cancelled", "post", f"{B}/{c['can']}/open", None, None, 409),
        ("bad sort", "get", f"{B}?sort={S}", None, None, 422),
        ("bad status", "get", f"{B}?status={S}", None, None, 422),
        ("bad event sort", "get", f"{B}/{b}/events?sort={S}", None, None, 422),
        ("bad id", "get", f"{B}/{S}", None, None, 422),
        ("coffee delete", "delete", f"{C}/{cid}", None, None, 409),
    ]


def events_first(c):
    return events(c["api"], c["bag"])[0]["id"]  # the purchase event


def test_sweep_no_leaks(ctx, api):
    # use up the key once so mismatch cases are covered too
    for name, method, path, body, headers, status in failures(ctx):
        kwargs = {}
        if body is not None:
            kwargs["json"] = body
        if headers:
            kwargs["headers"] = headers
        r = getattr(api, method)(path, **kwargs)
        assert r.status_code == status, (name, r.status_code, r.text)
        assert_clean(r, SENTINEL, "passwd")
        assert set(r.json()) <= {"detail", "code", "errors"}, name


def test_idempotency_mismatch_does_not_leak_key_or_payload(api, ctx):
    key = "SENTINEL-SECRET-123"
    assert post(api, f"{B}/{ctx['bag']}/consumption", {"weight_mg": 1}, key=key).status_code == 200
    r = post(api, f"{B}/{ctx['bag']}/consumption", {"weight_mg": 2, "reason": "hidden-payload"}, key=key)
    assert r.status_code == 422 and r.json()["code"] == "idempotency_key_mismatch"
    assert_clean(r, key, "hidden-payload")


def test_malformed_json_body_is_sanitized(api, ctx):
    r = api.post(f"{B}/{ctx['bag']}/consumption", content='{"weight_mg": SENTINEL-SECRET-123',
                 headers={**HDR, "Content-Type": "application/json"})
    assert r.status_code == 422
    assert_clean(r, SENTINEL)
