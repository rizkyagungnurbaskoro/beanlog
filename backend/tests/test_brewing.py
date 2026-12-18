"""Brewing Lab (Phase 4): equipment, versioned recipes, sessions, inventory integration,
reviews, experiments, recommendations and comparisons."""

import sqlite3
import threading

from tests.auth_helpers import bind_authenticated

import pytest

from tests import dbraw

from app.core.config import get_settings
from tests.helpers import codes, make_coffee
from tests.inv_helpers import consume, correct, finish, get_bag, mk_bag, new_key, post

E = "/api/v1/equipment"
R = "/api/v1/recipes"
S = "/api/v1/brews"
X = "/api/v1/experiments"


# --- helpers -----------------------------------------------------------------


def raw():
    return dbraw.raw()


def mk_equipment(api, category="brewer", name=None, **fields):
    r = api.post(E, json={"category": category, "name": name or f"{category} item", **fields})
    assert r.status_code == 201, r.text
    return r.json()


def mk_recipe(api, coffee_id=None, **fields):
    body = {"name": "House V60", "dose_mg": 15_000, "water_mg": 250_000, "water_temp_c": 93,
            "grind_setting": "24 clicks", "target_time_s": 180,
            "steps": [{"kind": "bloom", "start_s": 0, "water_target_mg": 30_000},
                      {"kind": "pour", "start_s": 45, "water_target_mg": 250_000}]}  # fmt: skip
    if coffee_id is not None:
        body["coffee_id"] = coffee_id
    body.update(fields)
    r = api.post(R, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def setup_bag(api, weight=250_000, bag_fields=None, **coffee_fields):
    coffee = make_coffee(api, **coffee_fields)
    bag = mk_bag(api, coffee["id"], weight, **(bag_fields or {}))["bag"]
    return coffee, bag


def mk_draft(api, bag_id, key=None, **fields):
    r = post(api, S, {"bag_id": bag_id, **fields}, key=key)
    assert r.status_code == 201, r.text
    return r.json()


def complete(api, session_id, dose=15_000, key=None, **fields):
    return post(api, f"{S}/{session_id}/complete", {"dose_mg": dose, **fields}, key=key)


def events(api, bag_id):
    return api.get(f"/api/v1/bags/{bag_id}/events?sort=id").json()["items"]


# --- equipment ---------------------------------------------------------------


def test_equipment_crud_archive_and_grinder_fields(api):
    g = mk_equipment(api, "grinder", "Comandante C40", setting_convention="clicks from closed",
                     calibration_notes="zeroed 2026-01")  # fmt: skip
    assert g["setting_convention"] == "clicks from closed"
    r = api.post(E, json={"category": "kettle", "name": "Fellow", "setting_convention": "x"})
    assert r.status_code == 422 and "grinder_only" in codes(r)
    r = api.patch(f"{E}/{g['id']}", json={"name": None})
    assert r.status_code == 422
    assert api.post(f"{E}/{g['id']}/archive").json()["is_archived"] is True
    assert [e["id"] for e in api.get(E).json()] == []
    assert [e["id"] for e in api.get(f"{E}?status=all").json()] == [g["id"]]
    assert api.delete(f"{E}/{g['id']}").status_code == 204


def test_equipment_in_use_cannot_be_deleted_and_archived_cannot_be_newly_chosen(api):
    brewer = mk_equipment(api, "brewer", "V60 02")
    recipe = mk_recipe(api, brewer_id=brewer["id"])
    r = api.delete(f"{E}/{brewer['id']}")
    assert r.status_code == 409 and r.json()["code"] == "equipment_in_use"
    api.post(f"{E}/{brewer['id']}/archive")
    # Inherited unchanged into a new version: allowed (reproduces history).
    v = api.post(f"{R}/{recipe['id']}/versions", json={"dose_mg": 16_000, "water_mg": 250_000, "brewer_id": brewer["id"]})
    assert v.status_code == 201, v.text
    # Newly chosen archived equipment is refused.
    other = mk_recipe(api)
    r = api.post(f"{R}/{other['id']}/versions", json={"dose_mg": 16_000, "water_mg": 250_000, "brewer_id": brewer["id"]})
    assert r.status_code == 409 and r.json()["code"] == "equipment_archived"


def test_equipment_category_is_enforced_per_slot(api):
    kettle = mk_equipment(api, "kettle")
    r = api.post(R, json={"name": "x", "dose_mg": 1, "water_mg": 1, "grinder_id": kettle["id"]})
    assert r.status_code == 422 and "equipment_category" in codes(r)


# --- recipes and versions ------------------------------------------------------


def test_recipe_versions_are_immutable_and_history_is_kept(api):
    brewer = mk_equipment(api, "brewer", "V60 02")
    recipe = mk_recipe(api, brewer_id=brewer["id"])
    v1 = recipe["current_version"]
    assert v1["version_number"] == 1 and v1["ratio"] == "1:16.7" and v1["brewer_name"] == "V60 02"
    assert [s["position"] for s in v1["steps"]] == [0, 1]
    r = api.post(f"{R}/{recipe['id']}/versions", json={"dose_mg": 16_000, "water_mg": 256_000, "water_temp_c": 94, "change_note": "hotter"})
    assert r.status_code == 201
    assert r.json()["current_version"]["version_number"] == 2 and r.json()["version_count"] == 2
    # Equipment rename does not rewrite the snapshot of v1.
    api.patch(f"{E}/{brewer['id']}", json={"name": "Hario V60 plastic"})
    old = api.get(f"/api/v1/recipe-versions/{v1['id']}").json()
    assert old["dose_mg"] == 15_000 and old["brewer_name"] == "V60 02" and len(old["steps"]) == 2
    versions = api.get(f"{R}/{recipe['id']}/versions").json()
    assert [v["version_number"] for v in versions] == [2, 1]
    con = raw()
    # PostgreSQL: the runtime role has no UPDATE on versions at all (trigger: test_pg_parity)
    imm = "brew_recipe_version_immutable|permission denied"
    with pytest.raises(dbraw.refused(), match=imm):
        con.execute("UPDATE recipe_version SET dose_mg=1 WHERE id=?", (v1["id"],))
    with pytest.raises(dbraw.refused(), match="brew_recipe_step_immutable|permission denied"):
        con.execute("UPDATE recipe_step SET instruction='x' WHERE recipe_version_id=?", (v1["id"],))
    con.close()


def test_recipe_identity_edit_does_not_create_version_and_rejects_parameters(api):
    recipe = mk_recipe(api)
    r = api.patch(f"{R}/{recipe['id']}", json={"name": "Renamed"})
    assert r.json()["name"] == "Renamed" and r.json()["version_count"] == 1
    assert api.patch(f"{R}/{recipe['id']}", json={"dose_mg": 1}).status_code == 422


def test_step_validation(api):
    bad = [{"kind": "pour", "start_s": 60, "water_target_mg": 100_000}, {"kind": "pour", "start_s": 30, "water_target_mg": 50_000}]
    r = api.post(R, json={"name": "x", "dose_mg": 15_000, "water_mg": 250_000, "steps": bad})
    assert r.status_code == 422 and "steps_out_of_order" in codes(r)
    r = api.post(R, json={"name": "x", "dose_mg": 15_000, "water_mg": 250_000, "steps": [{"kind": "pour", "water_target_mg": 300_000}]})
    assert "exceeds_water" in codes(r)
    r = api.post(R, json={"name": "x", "dose_mg": 15.5, "water_mg": 250_000})
    assert r.status_code == 422  # integer milligrams only


def test_duplicate_and_parent_link(api):
    coffee = make_coffee(api)
    recipe = mk_recipe(api)
    api.post(f"{R}/{recipe['id']}/versions", json={"dose_mg": 18_000, "water_mg": 300_000})
    r = api.post(f"{R}/{recipe['id']}/duplicate", json={"name": "Copy", "coffee_id": coffee["id"], "version_id": recipe["current_version"]["id"]})
    assert r.status_code == 201
    dup = r.json()
    assert dup["origin"] == "duplicate" and dup["parent"]["id"] == recipe["id"]
    assert dup["current_version"]["dose_mg"] == 15_000 and dup["coffee_id"] == coffee["id"]
    assert "Duplicated from" in dup["current_version"]["change_note"]


def test_recipe_delete_and_archive_policy(api):
    _, bag = setup_bag(api)
    recipe = mk_recipe(api)
    unused = mk_recipe(api)
    assert api.delete(f"{R}/{unused['id']}").status_code == 204
    mk_draft(api, bag["id"], recipe_version_id=recipe["current_version"]["id"])
    r = api.delete(f"{R}/{recipe['id']}")
    assert r.status_code == 409 and r.json()["code"] == "recipe_in_use"
    api.post(f"{R}/{recipe['id']}/archive")
    r = api.post(f"{R}/{recipe['id']}/versions", json={"dose_mg": 1, "water_mg": 1})
    assert r.json()["code"] == "recipe_archived"
    assert api.get(f"{R}?status=archived").json()["total"] == 1


def test_recipe_list_filters_coffee_and_general(api):
    a, b = make_coffee(api), make_coffee(api)
    general = mk_recipe(api, name="General")
    own = mk_recipe(api, a["id"], name="For A")
    mk_recipe(api, b["id"], name="For B")
    ids = {r["id"] for r in api.get(f"{R}?coffee_id={a['id']}").json()["items"]}
    assert ids == {general["id"], own["id"]}
    ids = {r["id"] for r in api.get(f"{R}?coffee_id={a['id']}&include_general=false").json()["items"]}
    assert ids == {own["id"]}
    assert api.get(f"{R}?q=for").json()["total"] == 2


# --- sessions and inventory ------------------------------------------------------


def test_draft_copies_planned_values_and_completion_deducts_exactly_once(api):
    coffee, bag = setup_bag(api, 250_125)
    grinder = mk_equipment(api, "grinder", "C40")
    recipe = mk_recipe(api, coffee["id"], grinder_id=grinder["id"])
    draft = mk_draft(api, bag["id"], recipe_version_id=recipe["current_version"]["id"])
    assert draft["status"] == "draft" and draft["planned_dose_mg"] == 15_000
    assert draft["planned_grind_setting"] == "24 clicks" and draft["grinder_name"] == "C40"
    assert draft["deducted_mg"] == 0 and len(draft["steps"]) == 2
    assert get_bag(api, bag["id"])["remaining_weight_mg"] == 250_125  # a draft never touches stock
    key = new_key("brew")
    r = complete(api, draft["id"], 15_375, key=key, water_mg=246_000, water_temp_c=92, brew_time_s=195)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["bag_remaining_weight_mg"] == 234_750
    assert body["session"]["status"] == "completed" and body["session"]["deducted_mg"] == 15_375
    assert body["session"]["ratio"] == "1:16.0"
    assert [w["code"] for w in body["warnings"]] == ["dose_differs_from_plan"]
    # Same key: byte-identical replay, no second event.
    again = complete(api, draft["id"], 15_375, key=key, water_mg=246_000, water_temp_c=92, brew_time_s=195)
    assert again.status_code == 200 and again.headers.get("Idempotency-Replayed") == "true"
    assert again.content == r.content
    # A new key (another tab, a lost key): business uniqueness refuses it.
    r = complete(api, draft["id"], 15_375)
    assert r.status_code == 409 and r.json()["code"] == "session_already_completed"
    ev = events(api, bag["id"])
    assert [e["event_type"] for e in ev] == ["purchase", "consumption"]
    assert ev[1]["delta_mg"] == -15_375 and ev[1]["brew_session_id"] == draft["id"]
    assert get_bag(api, bag["id"])["remaining_weight_mg"] == 234_750


def test_concurrent_completion_deducts_once(api):
    from app.brewing import sessions
    from app.brewing.schemas import SessionComplete
    from app.core.errors import AppError
    from app.db.session import get_session_factory

    _, bag = setup_bag(api)
    draft = mk_draft(api, bag["id"], planned_dose_mg=15_000)
    barrier = threading.Barrier(4)
    outcomes: list[str] = []

    def worker(i: int) -> None:
        db = get_session_factory()()
        bind_authenticated(db, 1)
        try:
            barrier.wait()
            sessions.complete_session(db, f"conc-key-{i:04d}", draft["id"], SessionComplete(dose_mg=15_000))
            outcomes.append("ok")
        except AppError as exc:
            outcomes.append(exc.code)
        finally:
            db.close()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert outcomes.count("ok") == 1
    assert set(outcomes) - {"ok"} <= {"session_already_completed", "database_busy"}
    assert [e["event_type"] for e in events(api, bag["id"])] == ["purchase", "consumption"]
    assert get_bag(api, bag["id"])["remaining_weight_mg"] == 235_000


def test_insufficient_stock_leaves_draft_and_ledger_untouched(api):
    _, bag = setup_bag(api, 10_000)
    draft = mk_draft(api, bag["id"])
    r = complete(api, draft["id"], 15_000)
    assert r.status_code == 409 and r.json()["code"] == "insufficient_stock"
    assert api.get(f"{S}/{draft['id']}").json()["status"] == "draft"
    assert len(events(api, bag["id"])) == 1
    assert complete(api, draft["id"], 10_000).status_code == 200  # exactly the remainder works


def test_failure_after_deduction_rolls_back_everything(api_no_raise, monkeypatch):
    from app.brewing import sessions

    _, bag = setup_bag(api_no_raise)
    draft = mk_draft(api_no_raise, bag["id"])

    def boom(*_a, **_k):
        raise RuntimeError("serialization failed")

    monkeypatch.setattr(sessions, "_result", boom)
    key = new_key("boom")
    assert complete(api_no_raise, draft["id"], key=key).status_code == 500
    monkeypatch.undo()
    assert api_no_raise.get(f"{S}/{draft['id']}").json()["status"] == "draft"
    assert len(events(api_no_raise, bag["id"])) == 1
    # No key was stored: the same key can complete it now.
    assert complete(api_no_raise, draft["id"], key=key).status_code == 200


def test_closed_and_cancelled_bags(api):
    coffee, bag = setup_bag(api)
    draft = mk_draft(api, bag["id"])
    finish(api, bag["id"], disposition="consumed")
    r = complete(api, draft["id"])
    assert r.status_code == 409 and r.json()["code"] == "bag_finished"
    r = post(api, S, {"bag_id": bag["id"]})
    assert r.status_code == 409 and r.json()["code"] == "bag_finished"
    other = mk_bag(api, coffee["id"])["bag"]
    post(api, f"/api/v1/bags/{other['id']}/cancel")
    assert post(api, S, {"bag_id": other["id"]}).json()["code"] == "bag_cancelled"


def test_wrong_coffee_bag_and_recipe_are_refused(api):
    a, bag_a = setup_bag(api)
    b, bag_b = setup_bag(api)
    recipe_b = mk_recipe(api, b["id"])
    r = post(api, S, {"bag_id": bag_a["id"], "recipe_version_id": recipe_b["current_version"]["id"]})
    assert r.status_code == 409 and r.json()["code"] == "recipe_other_coffee"
    draft = mk_draft(api, bag_a["id"])
    r = api.patch(f"{S}/{draft['id']}", json={"bag_id": bag_b["id"]})
    assert r.status_code == 409 and r.json()["code"] == "bag_other_coffee"
    second = mk_bag(api, a["id"])["bag"]
    assert api.patch(f"{S}/{draft['id']}", json={"bag_id": second["id"]}).json()["bag"]["id"] == second["id"]


def test_dose_correction_is_absolute_and_never_double_compensates(api):
    _, bag = setup_bag(api)
    draft = mk_draft(api, bag["id"])
    complete(api, draft["id"], 15_000)
    r = post(api, f"{S}/{draft['id']}/correct-dose", {"dose_mg": 14_000, "reason": "misread the scale"})
    assert r.status_code == 200, r.text
    assert r.json()["bag_remaining_weight_mg"] == 236_000 and r.json()["session"]["dose_mg"] == 14_000
    # Same target again with a NEW key: nothing recorded.
    r = post(api, f"{S}/{draft['id']}/correct-dose", {"dose_mg": 14_000, "reason": "again"})
    assert r.json()["inventory_event_ids"] == [] and r.json()["warnings"][0]["code"] == "no_change"
    r = post(api, f"{S}/{draft['id']}/correct-dose", {"dose_mg": 16_500, "reason": "actually more"})
    assert r.json()["bag_remaining_weight_mg"] == 233_500
    ev = events(api, bag["id"])
    assert [e["event_type"] for e in ev] == ["purchase", "consumption", "correction", "correction"]
    assert ev[1]["effective_delta_mg"] == -16_500
    assert all(e["brew_session_id"] == draft["id"] for e in ev[1:])
    r = post(api, f"{S}/{draft['id']}/correct-dose", {"dose_mg": 300_000, "reason": "x"})
    assert r.status_code == 409 and r.json()["code"] == "insufficient_stock"
    r = post(api, f"{S}/{draft['id']}/correct-dose", {"dose_mg": 15_000})
    assert r.status_code == 422  # reason required


def test_void_restores_once_and_is_final(api):
    _, bag = setup_bag(api)
    draft = mk_draft(api, bag["id"])
    complete(api, draft["id"], 15_000)
    api.put(f"{S}/{draft['id']}/review", json={"enjoyment": 6})
    post(api, f"{S}/{draft['id']}/correct-dose", {"dose_mg": 14_000, "reason": "fix"})
    r = post(api, f"{S}/{draft['id']}/void", {"reason": "wrong bag"})
    assert r.status_code == 200
    s = r.json()["session"]
    assert s["status"] == "voided" and s["deducted_mg"] == 0 and s["review"]["enjoyment"] == 6
    assert r.json()["bag_remaining_weight_mg"] == 250_000
    for path, body in (("void", None), ("correct-dose", {"dose_mg": 1_000, "reason": "x"}), ("complete", {"dose_mg": 1_000})):
        r = post(api, f"{S}/{draft['id']}/{path}", body)
        assert r.status_code == 409 and r.json()["code"] == "session_voided", path
    assert get_bag(api, bag["id"])["remaining_weight_mg"] == 250_000
    assert api.get(f"{S}?status=voided").json()["total"] == 1


def test_completed_session_metadata_edits_never_touch_stock(api):
    coffee, bag = setup_bag(api)
    other_bag = mk_bag(api, coffee["id"])["bag"]
    draft = mk_draft(api, bag["id"])
    complete(api, draft["id"], 15_000)
    r = api.patch(f"{S}/{draft['id']}", json={"observations": "stalled drawdown", "water_temp_c": 91})
    assert r.status_code == 200 and r.json()["observations"] == "stalled drawdown"
    for change in ({"dose_mg": 10_000}, {"bag_id": other_bag["id"]}, {"planned_dose_mg": 1}, {"brewed_at": "2026-01-01T00:00:00Z"}):
        r = api.patch(f"{S}/{draft['id']}", json=change)
        assert r.status_code == 409 and r.json()["code"] == "session_locked", change
    assert len(events(api, bag["id"])) == 2


def test_bag_ledger_cannot_correct_a_brew_owned_event(api):
    _, bag = setup_bag(api)
    draft = mk_draft(api, bag["id"])
    event_id = complete(api, draft["id"]).json()["inventory_event_ids"][0]
    r = correct(api, bag["id"], event_id, 1_000)
    assert r.status_code == 409 and r.json()["code"] == "event_owned_by_brew"
    plain = consume(api, bag["id"], 1_000).json()["events"][0]["id"]
    assert correct(api, bag["id"], plain, 500).status_code == 200  # ordinary events still correctable


def test_database_backstops_for_brew_sessions(api):
    _, bag = setup_bag(api)
    first = mk_draft(api, bag["id"])
    second = mk_draft(api, bag["id"])
    event_id = complete(api, first["id"]).json()["inventory_event_ids"][0]
    con = raw()
    with pytest.raises(dbraw.IntegrityError, match="brew_session_ledger_mismatch"):
        con.execute("UPDATE brew_session SET dose_mg=1 WHERE id=?", (first["id"],))
    with pytest.raises(dbraw.IntegrityError, match=dbraw.UNIQUE):
        con.execute(
            "UPDATE brew_session SET status='completed', dose_mg=15000, completed_at=created_at, "
            "consumption_event_id=? WHERE id=?", (event_id, second["id"]),
        )  # fmt: skip
    with pytest.raises(dbraw.IntegrityError, match="brew_session_undeletable"):
        con.execute("DELETE FROM brew_session WHERE id=?", (first["id"],))
    with pytest.raises(dbraw.IntegrityError, match="brew_session_status_transition"):
        con.execute("UPDATE brew_session SET status='draft' WHERE id=?", (first["id"],))
    with pytest.raises(dbraw.IntegrityError, match="brew_session_event_mismatch"):
        con.execute("UPDATE brew_session SET consumption_event_id=NULL WHERE id=?", (first["id"],))
    con.close()
    assert api.delete(f"{S}/{second['id']}").status_code == 204  # drafts can be discarded
    assert api.delete(f"{S}/{first['id']}").json()["code"] == "session_not_draft"


def test_session_history_is_independent_of_later_recipe_edits(api):
    coffee, bag = setup_bag(api)
    recipe = mk_recipe(api, coffee["id"])
    draft = mk_draft(api, bag["id"], recipe_version_id=recipe["current_version"]["id"])
    complete(api, draft["id"], 15_000)
    api.post(f"{R}/{recipe['id']}/versions", json={"dose_mg": 20_000, "water_mg": 300_000, "water_temp_c": 96})
    s = api.get(f"{S}/{draft['id']}").json()
    assert s["recipe_version_number"] == 1 and s["planned_dose_mg"] == 15_000 and s["planned_temp_c"] == 93


def test_manual_brew_without_recipe_and_backdated(api):
    _, bag = setup_bag(api, bag_fields={"roast_date": "2025-06-01", "purchased_on": "2025-06-02"})
    draft = mk_draft(api, bag["id"], planned_dose_mg=12_000, method="immersion", brewed_at="2025-06-10T08:00:00+08:00")
    r = complete(api, draft["id"], 12_000, water_mg=180_000)
    s = r.json()["session"]
    assert s["recipe_id"] is None and s["method"] == "immersion" and s["roast_age_days"] == 9
    ev = events(api, bag["id"])[1]
    assert ev["occurred_at"].startswith("2025-06-10T00:00:00")
    r = post(api, S, {"bag_id": bag["id"], "brewed_at": "2999-01-01T00:00:00Z"})
    assert r.status_code == 422 and "date_in_future" in codes(r)


# --- reviews -------------------------------------------------------------------


def test_review_validation_and_updates(api):
    _, bag = setup_bag(api)
    draft = mk_draft(api, bag["id"])
    r = api.put(f"{S}/{draft['id']}/review", json={"enjoyment": 7})
    assert r.status_code == 409 and r.json()["code"] == "review_requires_completed"
    complete(api, draft["id"])
    assert api.put(f"{S}/{draft['id']}/review", json={"bitterness": 6}).status_code == 422
    assert api.put(f"{S}/{draft['id']}/review", json={"enjoyment": 0}).status_code == 422
    body = {"sweetness": 4, "bitterness": 1, "enjoyment": 8, "observed_notes": [" Peach ", "peach", "jasmine"],
            "objective_met": "partly", "would_repeat": True, "next_time": "one step finer"}  # fmt: skip
    r = api.put(f"{S}/{draft['id']}/review", json=body)
    assert r.status_code == 200 and r.json()["observed_notes"] == ["Peach", "jasmine"]
    r = api.put(f"{S}/{draft['id']}/review", json={"enjoyment": 9})
    assert r.json()["enjoyment"] == 9 and r.json()["sweetness"] is None  # PUT replaces the review
    r = api.put(f"{S}/{draft['id']}/review", json={"compared_to_session_id": draft["id"]})
    assert r.status_code == 422
    assert api.get(f"{S}?reviewed=true").json()["total"] == 1
    assert api.get(f"{S}?q=jasmine").json()["total"] == 0  # replaced review no longer has it


# --- experiments ---------------------------------------------------------------


def _experiment(api, coffee, recipe, **fields):
    body = {"coffee_id": coffee["id"], "title": "Sweeter cup", "objective": "sweetness",
            "baseline_version_id": recipe["current_version"]["id"], "hypothesis": "Finer gives sweetness"}  # fmt: skip
    body.update(fields)
    r = api.post(X, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_experiment_workflow_variants_sessions_and_conclusion(api):
    coffee, bag = setup_bag(api, 500_000)
    recipe = mk_recipe(api, coffee["id"])
    exp = _experiment(api, coffee, recipe)
    assert exp["arms"][0]["role"] == "baseline" and exp["caution"]
    r = api.post(f"{X}/{exp['id']}/variants", json={"label": "Finer", "changes": {"grind_setting": "21 clicks"}})
    assert r.status_code == 201 and r.json()["warnings"] == []
    variant = r.json()["experiment"]["arms"][1]
    assert variant["changed_variables"] == ["grind setting"] and variant["recipe_name"] == "House V60 · Finer"
    var_recipe = api.get(f"{R}/{variant['recipe_id']}").json()
    assert var_recipe["origin"] == "variation" and var_recipe["parent"]["id"] == recipe["id"]
    r = api.post(f"{X}/{exp['id']}/variants", json={"label": "Two", "changes": {"water_temp_c": 96, "dose_mg": 16_000}})
    assert r.json()["warnings"][0]["code"] == "multiple_variables"
    r = api.post(f"{X}/{exp['id']}/variants", json={"label": "Same", "changes": {"water_temp_c": 93}})
    assert r.status_code == 422 and "no_change" in codes(r)
    # Brew both arms; a non-arm version is refused.
    other = mk_recipe(api, coffee["id"], name="Unrelated")
    r = post(api, S, {"bag_id": bag["id"], "experiment_id": exp["id"], "recipe_version_id": other["current_version"]["id"]})
    assert r.status_code == 422 and "not_an_experiment_arm" in codes(r)
    for arm, enjoyment in ((exp["arms"][0], 6), (variant, 8)):
        d = mk_draft(api, bag["id"], experiment_id=exp["id"], recipe_version_id=arm["version"]["id"])
        assert d["objective"] == "sweetness" and d["arm_label"] == arm["label"]
        complete(api, d["id"])
        api.put(f"{S}/{d['id']}/review", json={"enjoyment": enjoyment, "objective_met": "yes"})
    detail = api.get(f"{X}/{exp['id']}").json()
    stats = [a["stats"] for a in detail["arms"]]
    assert [s["brew_count"] for s in stats] == [1, 1, 0] and stats[1]["mean_enjoyment"] == "8.0"
    r = api.post(f"{X}/{exp['id']}/conclude", json={"conclusion": "Finer was sweeter twice", "preferred_version_id": other["current_version"]["id"]})
    assert r.status_code == 422
    r = api.post(f"{X}/{exp['id']}/conclude", json={"conclusion": "Finer was sweeter", "preferred_version_id": variant["version"]["id"]})
    assert r.json()["status"] == "concluded"
    pref = api.get(f"/api/v1/coffees/{coffee['id']}/brewing").json()["preferred"]
    assert pref["recipe_version_id"] == variant["version"]["id"]  # the winning arm, pinned
    assert post(api, S, {"bag_id": bag["id"], "experiment_id": exp["id"], "recipe_version_id": variant["version"]["id"]}).json()["code"] == "experiment_concluded"
    assert api.delete(f"{X}/{exp['id']}").json()["code"] == "experiment_has_brews"
    assert api.post(f"{X}/{exp['id']}/reopen").json()["status"] == "active"


def test_objective_descriptor_is_a_snapshot(api):
    coffee, _ = setup_bag(api, tasting_notes=["peach", "jasmine"])
    recipe = mk_recipe(api, coffee["id"])
    r = api.post(X, json={"coffee_id": coffee["id"], "title": "t", "objective": "tasting_note", "baseline_version_id": recipe["current_version"]["id"]})
    assert r.status_code == 422
    exp = _experiment(api, coffee, recipe, objective="tasting_note", objective_text="jasmine")
    api.patch(f"/api/v1/coffees/{coffee['id']}", json={"tasting_notes": ["stone fruit"]})
    assert api.get(f"{X}/{exp['id']}").json()["objective_text"] == "jasmine"


# --- preferred, recommendations, comparisons -------------------------------------


def test_preferred_recipe(api):
    a, b = make_coffee(api), make_coffee(api)
    general = mk_recipe(api)
    own_b = mk_recipe(api, b["id"])
    r = api.put(f"/api/v1/coffees/{a['id']}/preferred-recipe", json={"recipe_id": own_b["id"]})
    assert r.status_code == 409 and r.json()["code"] == "recipe_other_coffee"
    r = api.put(f"/api/v1/coffees/{a['id']}/preferred-recipe", json={"recipe_id": general["id"], "recipe_version_id": own_b["current_version"]["id"]})
    assert r.status_code == 422
    r = api.put(f"/api/v1/coffees/{a['id']}/preferred-recipe", json={"recipe_id": general["id"]})
    assert r.status_code == 200 and r.json()["version"]["version_number"] == 1
    summary = api.get(f"/api/v1/coffees/{a['id']}/brewing").json()
    assert summary["preferred"]["recipe_id"] == general["id"]
    assert api.get(f"{R}/{general['id']}").json()["is_preferred"] is True
    assert api.delete(f"/api/v1/coffees/{a['id']}/preferred-recipe").status_code == 204
    assert api.get(f"/api/v1/coffees/{a['id']}/brewing").json()["preferred"] is None


def test_recommendation_generic_when_information_missing(api):
    coffee, _ = setup_bag(api)
    r = api.post("/api/v1/brew-recommendations", json={"coffee_id": coffee["id"]})
    assert r.status_code == 200
    rec = r.json()
    assert rec["is_generic"] is True and set(rec["missing"]) == {"roast level", "process"}
    assert rec["water_temp_c"] == 93 and rec["ratio"] == "1:16.7"
    assert {x["basis"] for x in rec["reasons"]} == {"general_guidance"}
    assert rec["steps"][-1]["kind"] == "drawdown" and rec["suggestions"] == []


def test_recommendation_uses_coffee_information_conservatively(api):
    coffee, _ = setup_bag(api, roast_level="Light filter roast", process="Anaerobic natural")
    rec = api.post("/api/v1/brew-recommendations", json={"coffee_id": coffee["id"], "objective": "floral"}).json()
    assert rec["water_temp_c"] == 94  # +2 light, -1 fruit-forward
    bases = {x["basis"] for x in rec["reasons"]}
    assert {"coffee_information", "general_guidance", "hypothesis"} <= bases
    assert rec["suggestions"] and all(s["basis"] == "hypothesis" for s in rec["suggestions"])
    assert rec["suggestions"][0]["change"] == {"water_temp_c": 92}
    text = " ".join(x["text"] for x in rec["reasons"]) + " ".join(s["rationale"] for s in rec["suggestions"])
    assert "guaranteed to" not in text.lower() and "will taste" not in text.lower()
    assert "does not determine" in text and "can't be guaranteed" in text


def test_recommendation_prefers_personal_history_and_respects_stock(api):
    coffee, bag = setup_bag(api, 20_000)
    d = mk_draft(api, bag["id"])
    complete(api, d["id"], 12_000, water_mg=200_000, water_temp_c=90, grind_setting="18")
    api.put(f"{S}/{d['id']}/review", json={"enjoyment": 9})
    rec = api.post("/api/v1/brew-recommendations", json={"coffee_id": coffee["id"]}).json()
    assert rec["is_generic"] is False and rec["grind_setting"] == "18"
    assert any(x["basis"] == "personal_history" for x in rec["reasons"])
    assert rec["dose_mg"] == 8_000 and rec["water_mg"] == 133_333  # scaled to the 8 g left
    assert any("scaled" in c for c in rec["cautions"])
    recipe = mk_recipe(api, coffee["id"], name="Chosen", dose_mg=7_000, water_mg=110_000, steps=[])
    api.put(f"/api/v1/coffees/{coffee['id']}/preferred-recipe", json={"recipe_id": recipe["id"]})
    rec = api.post("/api/v1/brew-recommendations", json={"coffee_id": coffee["id"]}).json()
    assert rec["dose_mg"] == 7_000 and rec["reasons"][0]["basis"] == "your_preference"


def test_recommendation_save_as_recipe(api):
    coffee, _ = setup_bag(api)
    rec = api.post("/api/v1/brew-recommendations", json={"coffee_id": coffee["id"]}).json()
    body = {"name": rec["name"], "coffee_id": coffee["id"], "dose_mg": rec["dose_mg"], "water_mg": rec["water_mg"],
            "water_temp_c": rec["water_temp_c"], "target_time_s": rec["target_time_s"], "steps": rec["steps"],
            "from_recommendation": True}  # fmt: skip
    r = api.post(R, json=body)
    assert r.status_code == 201 and r.json()["origin"] == "recommendation"


def test_compare_sessions_and_versions(api):
    coffee, bag = setup_bag(api, 500_000)
    g1, g2 = mk_equipment(api, "grinder", "A"), mk_equipment(api, "grinder", "B")
    ids = []
    for dose, grinder in ((15_000, g1), (16_000, g2)):
        d = mk_draft(api, bag["id"], grinder_id=grinder["id"])
        complete(api, d["id"], dose, water_mg=250_000, grind_setting="20")
        api.put(f"{S}/{d['id']}/review", json={"enjoyment": 7})
        ids.append(d["id"])
    draft = mk_draft(api, bag["id"])
    r = api.get(f"{S}/compare?ids={ids[0]}&ids={ids[1]}")
    assert r.status_code == 200
    rows = {row["key"]: row for row in r.json()["rows"]}
    assert rows["dose_mg"]["differs"] and rows["dose_mg"]["values"] == [15_000, 16_000]
    assert not rows["enjoyment"]["differs"] and not rows["grind_setting"]["differs"]
    assert "not comparable" in r.json()["caution"] and "not proof" in r.json()["caution"]
    assert api.get(f"{S}/compare?ids={ids[0]}&ids={draft['id']}").status_code == 422
    assert api.get(f"{S}/compare?ids={ids[0]}").status_code == 422
    recipe = mk_recipe(api)
    v2 = api.post(f"{R}/{recipe['id']}/versions", json={"dose_mg": 15_000, "water_mg": 250_000, "water_temp_c": 96}).json()
    c = api.get(f"/api/v1/recipe-versions/compare?ids={recipe['current_version']['id']}&ids={v2['current_version']['id']}").json()
    rows = {row["key"]: row for row in c["rows"]}
    assert rows["changed"]["values"][1] == "temperature, grind setting, target time, pouring steps"


def test_overview_and_history_filters(api):
    coffee, bag = setup_bag(api)
    recipe = mk_recipe(api, coffee["id"], name="Morning")
    d = mk_draft(api, bag["id"], recipe_version_id=recipe["current_version"]["id"])
    mk_draft(api, bag["id"])
    complete(api, d["id"], observations="bright and juicy")
    o = api.get("/api/v1/brewing/overview").json()
    assert o["session_count"] == 1 and len(o["drafts"]) == 1 and o["recipes"][0]["name"] == "Morning"
    assert api.get(f"{S}?q=juicy").json()["total"] == 1
    assert api.get(f"{S}?q=morning").json()["total"] == 1
    assert api.get(f"{S}?recipe_id={recipe['id']}").json()["total"] == 1
    assert api.get(f"{S}?status=all").json()["total"] == 2


def test_brew_creation_requires_idempotency_key(api):
    _, bag = setup_bag(api)
    r = api.post(S, json={"bag_id": bag["id"]})
    assert r.status_code == 422 and "idempotency_key_required" in codes(r)


@pytest.mark.sqlite_only("reads sqlite_master; PostgreSQL objects: app/ops/pg_schema.py, tests/test_pg_migrations.py")
def test_brewing_triggers_exist_after_migration(migrated_db):
    from app.brewing.schema_checks import REQUIRED_TRIGGERS

    con = raw()
    names = {n for (n,) in con.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
    con.close()
    assert set(REQUIRED_TRIGGERS) <= names


# --- review follow-ups -----------------------------------------------------------


def test_patch_with_unchanged_locked_values_is_accepted(api):
    _, bag = setup_bag(api)
    d = mk_draft(api, bag["id"], planned_dose_mg=15_000)
    complete(api, d["id"])
    r = api.patch(f"{S}/{d['id']}", json={"bag_id": bag["id"], "planned_dose_mg": 15_000, "observations": "ok"})
    assert r.status_code == 200 and r.json()["observations"] == "ok"


def test_complete_rejects_null_brewed_at(api):
    _, bag = setup_bag(api)
    d = mk_draft(api, bag["id"])
    r = complete(api, d["id"], brewed_at=None)
    assert r.status_code == 422


def test_coffee_with_recipes_has_specific_delete_conflict(api):
    coffee = make_coffee(api)
    mk_recipe(api, coffee["id"])
    r = api.delete(f"/api/v1/coffees/{coffee['id']}")
    assert r.status_code == 409 and r.json()["code"] == "coffee_has_brewing_records"


def test_raw_correction_of_brew_owned_event_is_refused(api):
    """ADR-7 gap closed (d5c1e8f3a274): only the brew service, holding a single-use
    grant, can correct a brew's consumption event."""
    _, bag = setup_bag(api)
    s = mk_draft(api, bag["id"])
    brew_event = complete(api, s["id"]).json()["inventory_event_ids"][0]
    plain = consume(api, bag["id"], 1_000).json()["events"][0]["id"]
    template = correct(api, bag["id"], plain, 500).json()["events"][0]["id"]
    con = raw()
    cols = [c for c in con.columns("inventory_event") if c != "id"]
    copy = ", ".join("?" if c == "corrects_event_id" else "substr(lower(hex(randomblob(18))),1,36)" if c == "public_id" else c for c in cols)
    sql = f"INSERT INTO inventory_event ({', '.join(cols)}) SELECT {copy} FROM inventory_event WHERE id=?"
    with pytest.raises(dbraw.IntegrityError, match="brew_owned_event_correction"):
        con.execute(sql, (brew_event, template))
    con.execute(sql, (plain, template))  # ordinary corrections are untouched by the guard
    con.rollback()
    with pytest.raises(dbraw.IntegrityError, match="brew_correction_grant_invalid"):
        con.execute("INSERT INTO brew_correction_grant (workspace_id, event_id) VALUES (1, ?)", (plain,))
    con.close()
    # the service path still works, leaves no grant behind, and the brew stays consistent
    r = post(api, f"{S}/{s['id']}/correct-dose", {"dose_mg": 14_000, "reason": "misread"})
    assert r.status_code == 200
    r = post(api, f"{S}/{s['id']}/void", {"reason": None})
    assert r.status_code == 200 and r.json()["session"]["deducted_mg"] == 0
    con = raw()
    assert con.execute("SELECT count(*) FROM brew_correction_grant").fetchone()[0] == 0
    con.close()
    assert api.patch(f"{S}/{s['id']}", json={"observations": "still editable"}).status_code == 200
