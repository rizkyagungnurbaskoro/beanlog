"""Brew Bench 1-5 stars for mobile brews (Phase 7E). Synthetic data only.

``rating_5`` is Brew Bench's own scale: stored apart from BeanLog's 1-10 ``enjoyment`` and
never converted in either direction. Mobile brews carry it in ``complete_brew.review`` and
``review_brew``; the desktop sees it read-only and cannot write or drop it.
"""

import copy

from app.sync import cursor as cursors
from tests import dbraw
from tests.inv_helpers import post, remaining
from tests.sync_helpers import S, brew_payload, drain, latest, one, register_coffee, uid
from tests.test_sync_import import EXPORT, I, body


def _brew(api, brew_id):
    data = latest(drain(api)[0])[("brew", brew_id)]["data"]
    return data["review"]


def _obs(api, brew_id):
    return latest(drain(api)[0])[("brew_observation", brew_id)]["data"]


def _only_session(api) -> dict:
    items = api.get("/api/v1/brews").json()["items"]
    assert len(items) == 1
    return api.get(f"/api/v1/brews/{items[0]['id']}").json()


def test_meta_lists_the_feature(api):
    assert "review_rating_5" in api.get(f"{S}/meta").json()["features"]


def test_deducted_brew_keeps_stars_apart_from_enjoyment(api):
    coffee, bag = register_coffee(api)
    brew = brew_payload(coffee, bag, review={"rating_5": 4, "notes": "jammy"})
    r = one(api, "complete_brew", brew)
    assert r["outcome"] == "applied" and r["entity"]["type"] == "brew"
    review = _brew(api, brew["brew_id"])
    assert review["rating_5"] == 4 and review["enjoyment"] is None  # never converted
    session = _only_session(api)
    assert session["review"]["rating_5"] == 4 and session["review"]["enjoyment"] is None
    assert session["review"]["notes"] == "jammy"


def test_observations_carry_stars_without_and_with_stock_conflict(api):
    coffee, bag = register_coffee(api, weight=10_000)
    free = brew_payload(coffee, None, review={"rating_5": 2})
    assert one(api, "complete_brew", free)["outcome"] == "applied"
    short = brew_payload(coffee, bag, dose=18_000, review={"rating_5": 5, "enjoyment": 7})
    assert one(api, "complete_brew", short)["outcome"] == "recorded_with_conflict"
    assert _obs(api, free["brew_id"])["rating_5"] == 2
    o = _obs(api, short["brew_id"])
    assert (o["rating_5"], o["enjoyment"]) == (5, 7)


def test_review_brew_sets_changes_and_clears_with_compare_and_set(api):
    coffee, bag = register_coffee(api)
    brew = brew_payload(coffee, bag, review={"notes": "a"})
    one(api, "complete_brew", brew)
    bid = brew["brew_id"]
    assert one(api, "review_brew", {"brew_id": bid, "review": {"rating_5": 3}, "base": {"rating_5": None}})["outcome"] == "applied"
    assert _brew(api, bid)["rating_5"] == 3
    # Another device changed the stars meanwhile: the phone's edit conflicts, nothing applied.
    assert one(api, "review_brew", {"brew_id": bid, "review": {"rating_5": 5}, "base": {"rating_5": 3}})["outcome"] == "applied"
    r = one(api, "review_brew", {"brew_id": bid, "review": {"rating_5": 1}, "base": {"rating_5": 3}})
    assert r["outcome"] == "conflict" and r["conflict"]["fields"] == ["rating_5"]
    assert r["conflict"]["current"] == {"rating_5": 5}
    assert _brew(api, bid)["rating_5"] == 5
    # A note edit with a matching note base does not conflict on the stars it did not send.
    assert one(api, "review_brew", {"brew_id": bid, "review": {"notes": "b"}, "base": {"notes": "a"}})["outcome"] == "applied"
    # Clearing (unrated).
    assert one(api, "review_brew", {"brew_id": bid, "review": {"rating_5": None}, "base": {"rating_5": 5}})["outcome"] == "applied"
    review = _brew(api, bid)
    assert review["rating_5"] is None and review["notes"] == "b"


def test_observation_review_edits_and_resolution_copies_stars(api):
    coffee, bag = register_coffee(api, weight=10_000)
    brew = brew_payload(coffee, bag, dose=18_000, review={"rating_5": 2})
    r = one(api, "complete_brew", brew)
    assert r["outcome"] == "recorded_with_conflict"
    bid = brew["brew_id"]
    assert one(api, "review_brew", {"brew_id": bid, "review": {"rating_5": 4}, "base": {"rating_5": 2}})["outcome"] == "applied"
    stale = one(api, "review_brew", {"brew_id": bid, "review": {"rating_5": 1}, "base": {"rating_5": 2}})
    assert stale["outcome"] == "conflict" and stale["conflict"]["current"] == {"rating_5": 4}
    new_bag = uid()
    assert one(api, "register_bag", {"coffee_id": coffee, "bag": {"id": new_bag, "purchased_weight_mg": 250_000}})["outcome"] == "applied"
    done = post(api, f"/api/v1/brew-observations/{bid}/resolve", {"action": "deduct", "bag_id": new_bag})
    assert done.status_code == 200, done.text
    session = _only_session(api)
    assert session["review"]["rating_5"] == 4 and session["review"]["enjoyment"] is None


def test_desktop_review_edit_preserves_stars_and_cannot_write_them(api):
    coffee, bag = register_coffee(api)
    one(api, "complete_brew", brew_payload(coffee, bag, review={"rating_5": 4}))
    sid = _only_session(api)["id"]
    refused = api.put(f"/api/v1/brews/{sid}/review", json={"enjoyment": 8, "rating_5": 1})
    assert refused.status_code == 422
    r = api.put(f"/api/v1/brews/{sid}/review", json={"enjoyment": 8, "notes": "desk"})
    assert r.status_code == 200, r.text
    assert r.json()["rating_5"] == 4 and r.json()["enjoyment"] == 8
    review = _only_session(api)["review"]
    assert (review["rating_5"], review["enjoyment"], review["notes"]) == (4, 8, "desk")


def test_out_of_range_stars_are_refused(api):
    coffee, bag = register_coffee(api)
    for stars in (0, 6, "4"):
        r = one(api, "complete_brew", brew_payload(coffee, bag, review={"rating_5": stars}))
        assert r["outcome"] == "rejected", (stars, r)
    assert remaining(api, api.get("/api/v1/bags").json()["items"][0]["id"]) == 250_000


def test_older_payloads_without_stars_still_work(api):
    coffee, bag = register_coffee(api)
    brew = brew_payload(coffee, bag, review={"enjoyment": 6, "observed_notes": ["plum"]})
    assert one(api, "complete_brew", brew)["outcome"] == "applied"
    review = _brew(api, brew["brew_id"])
    assert review["rating_5"] is None and review["enjoyment"] == 6


def test_imported_history_stays_immutable(api):
    r = api.post(I, json=body(copy.deepcopy(EXPORT)))
    assert r.status_code == 200, r.text
    obs = api.get("/api/v1/brew-observations", params={"origin": "import"}).json()["items"]
    rated = next(o for o in obs if o["rating_5"] == 5)
    res = one(api, "review_brew", {"brew_id": rated["id"], "review": {"rating_5": 1}})
    assert res["outcome"] in ("conflict", "rejected")
    after = api.get("/api/v1/brew-observations", params={"origin": "import"}).json()["items"]
    assert next(o for o in after if o["id"] == rated["id"])["rating_5"] == 5


def test_cursor_expired_reasons():
    for reason in cursors.CursorExpired.REASONS:
        e = cursors.CursorExpired(reason)
        assert e.status_code == 410 and e.code == "cursor_expired" and e.extra == {"reason": reason}


def test_epoch_change_answers_410_with_reason(api):
    register_coffee(api)
    _, cursor, _ = drain(api)
    # A restore rotates the epoch through the operator tools; the runtime role cannot.
    con = dbraw.raw(role="owner")
    con.execute("UPDATE sync_workspace_state SET epoch = 'restored-epoch'")
    con.commit()
    con.close()
    r = api.get(f"{S}/changes", params={"cursor": cursor})
    assert r.status_code == 410
    assert r.json()["code"] == "cursor_expired" and r.json()["reason"] == "epoch_changed"
