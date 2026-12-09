"""Sync contract v1: feed, operations, idempotency, stock conflicts (Phase 7C).

Acceptance scenarios covered here are named ``test_sNN_...`` after the brief's numbering.
"""

import re

from tests.helpers import make_coffee
from tests.inv_helpers import mk_bag, post, remaining
from tests.sync_helpers import (
    S, ago, brew_payload, drain, find, latest, one, op, register_coffee, submit, uid,
)

INT_ID = re.compile(r'"(?:[a-z_]+_)?id"\s*:\s*\d+')


def test_s01_bootstrap_returns_snapshot_without_tombstones(api):
    make_coffee(api, name="Desk Coffee")
    meta = api.get(f"{S}/meta").json()
    assert meta["contract_version"] == 1 and meta["recipe_engine_version"] == 1
    assert len(meta["templates"]) == 24
    coffee = make_coffee(api, name="Gone Soon")
    assert api.delete(f"/api/v1/coffees/{coffee['id']}").status_code == 204
    changes, cursor, _ = drain(api)
    assert all(not c["deleted"] for c in changes)
    names = {c["data"]["name"] for c in changes if c["type"] == "coffee"}
    assert "Desk Coffee" in names and "Gone Soon" not in names
    again, _, _ = drain(api, cursor)
    assert again == []


def test_s02_multi_page_incremental_sync(api):
    for i in range(7):
        make_coffee(api, name=f"Paged {i}")
    changes, cursor, pages = drain(api, limit=3)
    assert pages >= 3
    revs = [c["rev"] for c in changes]
    assert revs == sorted(revs) and len(set(revs)) == len(revs)
    make_coffee(api, name="After")
    more, _, _ = drain(api, cursor, limit=3)
    assert [c["data"]["name"] for c in more] == ["After"]


def test_s03_desktop_changes_and_deletes_appear(api):
    _, cursor, _ = drain(api)
    coffee = make_coffee(api, name="Desktop")
    bag = mk_bag(api, coffee["id"])["bag"]
    changes, cursor, _ = drain(api, cursor)
    c = find(changes, "coffee", name="Desktop")
    b = find(changes, "bag", coffee_id=c["id"])
    assert b["remaining_mg"] == 250_000 and b["status"] == "active"
    assert api.patch(f"/api/v1/coffees/{coffee['id']}", json={"process": "washed"}).status_code == 200
    changes, cursor, _ = drain(api, cursor)
    assert [x["data"]["process"] for x in changes if x["type"] == "coffee"] == ["washed"]
    post(api, f"/api/v1/bags/{bag['id']}/cancel", {"reason": "spilled"})
    changes, cursor, _ = drain(api, cursor)
    assert find(changes, "bag", id=b["id"])["status"] == "cancelled"
    assert api.delete(f"/api/v1/coffees/{coffee['id']}").status_code in (204, 409)


def test_s04_mobile_changes_reach_desktop(api):
    coffee, bag = register_coffee(api, name="From Phone", tasting_notes=["jasmine"])
    listed = api.get("/api/v1/coffees").json()
    assert any(c["name"] == "From Phone" for c in listed["items"])
    r = one(api, "complete_brew", brew_payload(coffee, bag, review={"enjoyment": 8, "observed_notes": ["peach"]}))
    assert r["outcome"] == "applied" and r["entity"]["type"] == "brew"
    sessions = api.get("/api/v1/brews").json()["items"]
    assert len(sessions) == 1 and sessions[0]["dose_mg"] == 18_000
    bag_row = api.get("/api/v1/bags").json()["items"][0]
    assert remaining(api, bag_row["id"]) == 232_000


def test_s05_duplicate_operations_replay(api):
    coffee, bag = register_coffee(api)
    o = op("complete_brew", brew_payload(coffee, bag))
    first = submit(api, o)["results"][0]
    second = submit(api, o)["results"][0]
    assert second["replayed"] is True
    assert {k: v for k, v in second.items() if k != "replayed"} == {k: v for k, v in first.items() if k != "replayed"}
    changed = dict(o, payload={**o["payload"], "dose_mg": 19_000})
    third = submit(api, changed)["results"][0]
    assert third["outcome"] == "rejected" and third["error"]["code"] == "op_id_reused"
    dup = submit(api, op("register_bag", {"coffee_id": coffee, "bag": {"id": uid(), "purchased_weight_mg": 1}}, o["op_id"]))
    assert dup["results"][0]["error"]["code"] == "op_id_reused"


def test_s06_lost_response_does_not_duplicate_brew(api):
    coffee, bag = register_coffee(api)
    payload = brew_payload(coffee, bag)
    submit(api, op("complete_brew", payload))
    retry = one(api, "complete_brew", payload)  # new op id, same brew id (client lost its outbox)
    assert retry["outcome"] == "conflict" and retry["error"]["code"] == "already_exists"
    assert len(api.get("/api/v1/brews").json()["items"]) == 1
    assert remaining(api, api.get("/api/v1/bags").json()["items"][0]["id"]) == 232_000


def test_s08_s09_insufficient_stock_keeps_observation_and_resolves(api):
    coffee, bag = register_coffee(api, weight=20_000)
    r = one(api, "complete_brew", brew_payload(coffee, bag, dose=30_000, review={"enjoyment": 6}))
    assert r["outcome"] == "recorded_with_conflict"
    assert r["conflict"]["code"] == "insufficient_stock" and r["conflict"]["available_mg"] == 20_000
    obs_id = r["entity"]["id"]
    bag_int = api.get("/api/v1/bags").json()["items"][0]["id"]
    assert remaining(api, bag_int) == 20_000  # nothing deducted
    pending = api.get("/api/v1/brew-observations", params={"status": "pending"}).json()
    assert pending["total"] == 1 and pending["items"][0]["dose_mg"] == 30_000
    # Resolving against the same bag still fails explicitly and changes nothing.
    again = post(api, f"/api/v1/brew-observations/{obs_id}/resolve", {"action": "deduct", "bag_id": bag})
    assert again.status_code == 409 and again.json()["code"] == "insufficient_stock"
    opts = api.get(f"/api/v1/brew-observations/{obs_id}/bag-options").json()
    assert [(o["id"], o["can_cover"]) for o in opts] == [(bag, False)]
    # The user chooses a fresh bag of the same coffee.
    new_bag = uid()
    assert one(api, "register_bag", {"coffee_id": coffee, "bag": {"id": new_bag, "purchased_weight_mg": 250_000}})["outcome"] == "applied"
    done = post(api, f"/api/v1/brew-observations/{obs_id}/resolve", {"action": "deduct", "bag_id": new_bag})
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["observation"]["stock_status"] == "resolved_deducted" and body["brew_id"]
    brews = api.get("/api/v1/brews").json()["items"]
    assert len(brews) == 1 and brews[0]["dose_mg"] == 30_000
    gone = post(api, f"/api/v1/brew-observations/{obs_id}/resolve", {"action": "record_without_deduction", "reason": "x"})
    assert gone.status_code == 409


def test_record_without_deduction_requires_reason(api):
    coffee, bag = register_coffee(api, weight=1_000)
    obs = one(api, "complete_brew", brew_payload(coffee, bag))["entity"]["id"]
    r = post(api, f"/api/v1/brew-observations/{obs}/resolve", {"action": "record_without_deduction"})
    assert r.status_code == 422
    r = post(api, f"/api/v1/brew-observations/{obs}/resolve",
             {"action": "record_without_deduction", "reason": "bag was never logged"})
    assert r.status_code == 200 and r.json()["observation"]["stock_status"] == "resolved_no_deduction"


def test_finished_bag_and_untracked_brews(api):
    coffee, bag = register_coffee(api)
    bag_int = api.get("/api/v1/bags").json()["items"][0]["id"]
    assert post(api, f"/api/v1/bags/{bag_int}/finish", {"disposition": "discarded"}).status_code == 200
    r = one(api, "complete_brew", brew_payload(coffee, bag))
    assert r["outcome"] == "recorded_with_conflict" and r["conflict"]["code"] == "bag_finished"
    r = one(api, "complete_brew", brew_payload(coffee, None))
    assert r["outcome"] == "applied" and r["entity"]["type"] == "brew_observation"
    obs = api.get(f"/api/v1/brew-observations/{r['entity']['id']}").json()
    assert obs["stock_status"] == "not_tracked"


def test_stale_field_is_explicit_conflict(api):
    """Per-field compare-and-set: a field changed on the server meanwhile is a conflict with
    the current value; nothing is applied (no automatic destructive merge)."""
    coffee, _ = register_coffee(api, name="Phone Coffee")
    ok = one(api, "update_coffee", {"coffee_id": coffee, "base": {"process": None}, "changes": {"process": "natural"}})
    assert ok["outcome"] == "applied"
    stale = one(api, "update_coffee", {"coffee_id": coffee, "base": {"process": None, "name": "Phone Coffee"},
                                       "changes": {"process": "washed", "name": "Renamed"}})
    assert stale["outcome"] == "conflict" and stale["conflict"]["type"] == "stale_revision"
    assert stale["conflict"]["fields"] == ["process"] and stale["conflict"]["current"] == {"process": "natural"}
    changes, _, _ = drain(api)
    assert find(changes, "coffee", id=coffee)["name"] == "Phone Coffee"  # nothing applied
    # Same value already on the server: idempotent, not a conflict.
    assert one(api, "update_coffee", {"coffee_id": coffee, "base": {"process": None},
                                      "changes": {"process": "natural"}})["outcome"] == "applied"


def test_own_queued_edits_and_stock_changes_never_conflict(api):
    """A device's queued edits chain through their base values, and stock or other-field
    changes (ledger events, desktop edits of other fields) merge without a conflict."""
    coffee, bag = register_coffee(api, name="Phone Coffee", weight=250_000)
    res = submit(api, op("complete_brew", brew_payload(coffee, bag)),
                 op("update_bag", {"bag_id": bag, "base": {"notes": None}, "changes": {"notes": "first"}}),
                 op("update_bag", {"bag_id": bag, "base": {"notes": "first"}, "changes": {"notes": "second"}}),
                 op("update_coffee", {"coffee_id": coffee, "base": {"personal_notes": None},
                                      "changes": {"personal_notes": "a"}}),
                 op("update_coffee", {"coffee_id": coffee, "base": {"personal_notes": "a"},
                                      "changes": {"personal_notes": "b"}}))["results"]
    assert [r["outcome"] for r in res] == ["applied"] * 5
    assert one(api, "update_coffee", {"coffee_id": coffee, "base": {"name": "Phone Coffee"},
                                      "changes": {"name": "Desk"}})["outcome"] == "applied"
    assert one(api, "update_coffee", {"coffee_id": coffee, "base": {"personal_notes": "b"},
                                      "changes": {"personal_notes": "c"}})["outcome"] == "applied"


def test_update_requires_base_for_each_changed_field(api):
    coffee, _ = register_coffee(api)
    r = one(api, "update_coffee", {"coffee_id": coffee, "base": {}, "changes": {"name": "x"}})
    assert r["outcome"] == "rejected" and r["error"]["code"] == "validation_failed"


def test_huge_conflict_is_stored_and_replayable(api):
    """A conflict carrying large current values must still be stored (replay) without a 500."""
    coffee, _ = register_coffee(api)
    big = "\U0001F600" * 3000
    assert one(api, "update_coffee", {"coffee_id": coffee, "base": {"personal_notes": None},
                                      "changes": {"personal_notes": big}})["outcome"] == "applied"
    o = op("update_coffee", {"coffee_id": coffee, "base": {"personal_notes": None}, "changes": {"personal_notes": "x"}})
    first = submit(api, o)["results"][0]
    assert first["outcome"] == "conflict" and first["conflict"]["current"]["personal_notes"] == big
    again = submit(api, o)["results"][0]
    assert again["replayed"] is True and again["outcome"] == "conflict"


def test_oversized_conflict_drops_its_copy_of_current_values():
    from app.sync.operations import MAX_RESULT_JSON, _result_json

    result = {"outcome": "conflict", "conflict": {"type": "stale_revision", "current": {"x": "y" * MAX_RESULT_JSON}}}
    text = _result_json(result)
    assert len(text) < MAX_RESULT_JSON and result["conflict"]["current_omitted"] is True


def test_missing_dependency_is_retry_and_not_stored(api):
    coffee = uid()
    o = op("register_bag", {"coffee_id": coffee, "bag": {"id": uid(), "purchased_weight_mg": 250_000}})
    r = submit(api, o)["results"][0]
    assert r["outcome"] == "retry" and r["error"]["code"] == "missing_dependency"
    # Out of order: the coffee arrives later in the same batch's successor; the retry then applies.
    one(api, "register_coffee", {"coffee_id": coffee, "name": "Late"})
    assert submit(api, o)["results"][0]["outcome"] == "applied"


def test_batch_partial_failure_is_independent(api):
    coffee, bag = register_coffee(api)
    res = submit(api,
                 op("complete_brew", brew_payload(coffee, bag)),
                 op("complete_brew", {"brew_id": "nope"}),
                 op("no_such_op", {}),
                 op("set_recipe_favorite", {"template_id": "hoffmann", "favorite": True}))["results"]
    assert [r["outcome"] for r in res][:3] == ["applied", "rejected", "rejected"]
    assert res[3]["outcome"] in ("applied", "rejected")


def test_favorites_and_tombstones(api):
    tid = api.get(f"{S}/meta").json()["templates"][0]["template_id"]
    r = one(api, "set_recipe_favorite", {"template_id": tid, "favorite": True})
    fav = r["entity"]["id"]
    _, cursor, _ = drain(api)
    one(api, "set_recipe_favorite", {"template_id": tid, "favorite": False})
    changes, _, _ = drain(api, cursor)
    assert latest(changes)[("recipe_favorite", fav)]["deleted"] is True


def test_s17_archived_and_deleted_sync(api):
    coffee = make_coffee(api, name="Archive Me")
    _, cursor, _ = drain(api)
    assert api.post(f"/api/v1/coffees/{coffee['id']}/archive").status_code == 200
    changes, cursor, _ = drain(api, cursor)
    pid = find(changes, "coffee", name="Archive Me")["id"]
    assert latest(changes)[("coffee", pid)]["data"]["archived_at"] is not None
    assert api.delete(f"/api/v1/coffees/{coffee['id']}").status_code == 204
    changes, _, _ = drain(api, cursor)
    assert latest(changes)[("coffee", pid)]["deleted"] is True
    r = one(api, "update_coffee", {"coffee_id": pid, "base": {"name": "Archive Me"}, "changes": {"name": "x"}})
    assert r["outcome"] == "conflict" and r["error"]["code"] == "entity_deleted"


def test_feed_exposes_no_internal_ids(api):
    coffee, bag = register_coffee(api)
    one(api, "complete_brew", brew_payload(coffee, bag))
    make_coffee(api)
    r = api.get(f"{S}/changes")
    assert INT_ID.search(r.text) is None, INT_ID.search(r.text)


def test_cursor_tampering_and_limits(api):
    _, cursor, _ = drain(api)
    bad = cursor[:-2] + ("AA" if not cursor.endswith("AA") else "BB")
    assert api.get(f"{S}/changes", params={"cursor": bad}).json()["code"] == "cursor_invalid"
    assert api.get(f"{S}/changes", params={"limit": 501}).status_code == 422
    too_many = [op("set_recipe_favorite", {"template_id": "x", "favorite": True}) for _ in range(51)]
    assert submit(api, *too_many, expect=422)


def test_uppercase_uuid_accepted(api):
    coffee = uid().upper()
    r = one(api, "register_coffee", {"coffee_id": coffee, "name": "Swift Style"})
    assert r["outcome"] == "applied" and r["entity"]["id"] == coffee.lower()


def test_future_clock_skew_brew_refused(api):
    coffee, bag = register_coffee(api)
    p = brew_payload(coffee, bag)
    p["brewed_at"] = "2999-01-01T00:00:00+00:00"
    r = one(api, "complete_brew", p)
    assert r["outcome"] == "rejected"


def test_ack_records_device_progress(api):
    _, cursor, _ = drain(api)
    r = api.post(f"{S}/ack", json={"device_id": uid(), "cursor": cursor})
    assert r.status_code == 200 and r.json()["acknowledged_rev"] >= 0
    _ = ago


# --- independent review regressions (Phase 7C) ------------------------------------------


def test_bootstrap_continuation_delivers_deletions(api):
    """An entity delivered on one bootstrap page and deleted before the next page must
    arrive as a tombstone; only the first page omits tombstones."""
    ids = [make_coffee(api, name=f"Paged {i}")["id"] for i in range(3)]
    first = api.get(f"{S}/changes", params={"limit": 1}).json()
    assert first["bootstrap"] is True and first["has_more"] is True
    assert first["changes"][0]["type"] == "coffee"
    delivered = first["changes"][0]["id"]
    for c in ids:  # the delivered one among them
        assert api.delete(f"/api/v1/coffees/{c}").status_code == 204
    changes, _, _ = drain(api, first["next_cursor"])
    state = latest(first["changes"] + changes)
    assert state[("coffee", delivered)]["deleted"] is True


def test_archived_equipment_does_not_lose_the_brew(api):
    from tests.test_brewing import mk_equipment

    coffee, bag = register_coffee(api)
    grinder = mk_equipment(api, category="grinder", name="Old Grinder")
    gpid = find(drain(api)[0], "equipment", name="Old Grinder")["id"]
    assert api.post(f"/api/v1/equipment/{grinder['id']}/archive").status_code == 200
    r = one(api, "complete_brew", brew_payload(coffee, bag, grinder_id=gpid))
    assert r["outcome"] == "applied" and r["entity"]["type"] == "brew"
    wrong = one(api, "complete_brew", brew_payload(coffee, bag, brewer_id=gpid))
    assert wrong["outcome"] == "rejected" and wrong["error"]["fields"][0]["code"] == "equipment_category"


def test_refused_brews_write_nothing(api):
    """Anything the brew service would refuse is refused before a write: stock untouched,
    no brew, no observation (explicit ``rejected``; the client keeps it and tells the user)."""
    coffee, bag = register_coffee(api, weight=100_000)
    before = drain(api)[1]
    bad_review = one(api, "complete_brew", brew_payload(coffee, bag, review={"observed_notes": ["x" * 500]}))
    future = one(api, "complete_brew", brew_payload(coffee, bag, brewed_at="2099-01-01T00:00:00Z"))
    assert [bad_review["outcome"], future["outcome"]] == ["rejected", "rejected"]
    assert future["error"]["fields"][0]["code"] == "date_in_future"
    changes, _, _ = drain(api, before)
    assert changes == []


def test_review_brew_changes_only_the_fields_sent(api):
    coffee, bag = register_coffee(api)
    brew = one(api, "complete_brew", brew_payload(coffee, bag, review={"enjoyment": 7, "notes": "kept"}))["entity"]["id"]
    assert one(api, "review_brew", {"brew_id": brew, "review": {"observed_notes": ["plum"]}})["outcome"] == "applied"
    review = find(drain(api)[0], "brew", id=brew)["review"]
    assert review["enjoyment"] == 7 and review["notes"] == "kept" and review["observed_notes"] == ["plum"]
    obs = one(api, "complete_brew", brew_payload(coffee, None, review={"enjoyment": 5, "notes": "obs"}))["entity"]["id"]
    one(api, "review_brew", {"brew_id": obs, "review": {"enjoyment": 6}})
    o = api.get(f"/api/v1/brew-observations/{obs}").json()
    assert o["enjoyment"] == 6 and o["note"] == "obs"


def test_resolve_with_unknown_bag_is_a_clean_422(api):
    coffee, bag = register_coffee(api, weight=1_000)
    obs = one(api, "complete_brew", brew_payload(coffee, bag))["entity"]["id"]
    r = post(api, f"/api/v1/brew-observations/{obs}/resolve", {"action": "deduct", "bag_id": uid()})
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "bag_not_found"
