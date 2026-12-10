"""Historical Brew Bench import (Phase 7C, scenarios 13-15) and the recipe template contract (16).

Synthetic export only: tests/fixtures/brewbench_export_synthetic.json.
"""

import copy
import json
from pathlib import Path

import pytest

from app.sync import templates
from tests.helpers import make_coffee
from tests.inv_helpers import mk_bag, post, remaining
from tests.sync_helpers import S, brew_payload, drain, find, one, register_coffee, uid

FIX = Path(__file__).parent / "fixtures"
EXPORT = json.loads((FIX / "brewbench_export_synthetic.json").read_text())
GOLDEN = json.loads((FIX / "brewbench_golden_v1.json").read_text())
I = "/api/v1/imports/brewbench"
HALO = "9a1f3c2e-6b7d-4e8f-a1b2-c3d4e5f60718"


def body(export=None, **options):
    return {"export": copy.deepcopy(export or EXPORT), "options": options}


def test_dry_run_reports_and_writes_nothing(api):
    before, _, _ = drain(api)
    r = api.post(f"{I}/validate", json=body())
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["dry_run"] is True and rep["errors"] == []
    c = rep["counts"]
    assert (c["coffees_created"], c["roasters_created"], c["observations_created"], c["favorites_created"]) == (2, 2, 3, 1)
    # "fictional roasters " folds onto "Fictional Roasters": suggested, never merged (Phase 7D).
    assert [w["code"] for w in rep["warnings"]].count("roaster_match_suggested") == 1
    assert c["skipped_deleted"] == 1 and c["unknown_templates"] == 1 and c["unrated"] == 1 and c["doses_rounded"] == 0
    after, _, _ = drain(api)
    assert after == before and api.get("/api/v1/imports").json()["items"] == []


def test_s13_s15_import_preserves_source_and_never_touches_inventory(api):
    coffee = make_coffee(api, name="Existing")
    bag = mk_bag(api, coffee["id"])["bag"]
    r = api.post(I, json=body())
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "committed" and r.json()["batch_id"]
    assert remaining(api, bag["id"]) == 250_000
    assert len(api.get("/api/v1/bags").json()["items"]) == 1  # no bag invented
    assert api.get("/api/v1/brews").json()["items"] == []  # history is not brew sessions
    obs = api.get("/api/v1/brew-observations", params={"origin": "import"}).json()
    assert obs["total"] == 3
    by_id = {o["source"]["source_id"]: o for o in obs["items"]}
    first = by_id["a0000000-0000-4000-8000-000000000001"]
    assert first["stock_status"] == "historical" and first["dose_mg"] == 20_000 and first["ratio_milli"] == 15_000
    assert first["grind_clicks"] == 24 and first["grinder_id"] is None and first["grinder_name"] is None
    assert first["rating_5"] == 5 and first["enjoyment"] is None and first["tags"] == ["sweet", "clean"]
    assert first["note"] == "<script>alert('x')</script> best cup"  # stored verbatim; the UI renders text
    assert first["template_id"] == "fourSix" and first["template_known"] is True and first["brewed_at"].startswith("2025-12-03")
    espresso = by_id["a0000000-0000-4000-8000-000000000002"]
    assert espresso["dose_mg"] == 18_250 and espresso["rating_5"] is None and espresso["brew_time_s"] is None
    orphan = by_id["a0000000-0000-4000-8000-000000000003"]
    assert orphan["coffee_id"] is None and orphan["coffee_name"] == "Café sans bean" and orphan["template_known"] is False
    changes, _, _ = drain(api)
    halo = find(changes, "coffee", name="Synthetic Halo Beriti")
    assert halo["tasting_notes"] == ["jasmine", "bergamot", "peach"] and halo["roaster_id"]
    roasters = [c for c in changes if c["type"] == "roaster"]
    # Folded spellings are kept apart (suggestion only, Phase 7D); the text is kept verbatim.
    assert sorted(r["data"]["name"] for r in roasters) == ["Fictional Roasters", "fictional roasters"]
    assert find(changes, "coffee", name="Synthetic Fazenda Blend")["roaster_id"] != halo["roaster_id"]
    assert find(changes, "recipe_favorite", template_id="fourSix")
    assert find(changes, "brew_observation", id=first["id"])["source"]["system"] == "brewbench"


def test_s14_reimport_creates_nothing(api):
    assert api.post(I, json=body()).json()["status"] == "committed"
    _, cursor, _ = drain(api)
    again = api.post(I, json=body()).json()
    assert again["status"] == "no_changes" and again["counts"]["unchanged"] == 6
    assert drain(api, cursor)[0] == []
    assert len(api.get("/api/v1/imports").json()["items"]) == 1
    edited = copy.deepcopy(EXPORT)
    edited["brews"][0]["note"] = "edited later"
    rep = api.post(I, json=body(edited)).json()
    assert rep["status"] == "no_changes" and rep["counts"]["changed_in_source"] == 1
    assert any(w["code"] == "changed_in_source" for w in rep["warnings"])


def test_explicit_coffee_match_links_existing_coffee(api):
    coffee, _ = register_coffee(api, name="My Halo")
    rep = api.post(I, json=body(coffee_matches={HALO: coffee})).json()
    assert rep["counts"]["coffees_matched"] == 1 and rep["counts"]["coffees_created"] == 1
    obs = api.get("/api/v1/brew-observations").json()["items"]
    assert sum(o["coffee_id"] == coffee for o in obs) == 1
    names = [c["name"] for c in api.get("/api/v1/coffees").json()["items"]]
    assert "Synthetic Halo Beriti" not in names


def test_invalid_records_refuse_import_unless_skipped(api):
    bad = copy.deepcopy(EXPORT)
    bad["brews"].append({"id": "not-a-uuid", "dose": 18})
    bad["brews"].append({"id": "b0000000-0000-4000-8000-000000000009", "dose": -1, "brewedAt": 1, "beanName": "x"})
    assert api.post(f"{I}/validate", json=body(bad)).json()["counts"]["skipped_invalid"] == 2
    r = api.post(I, json=body(bad))
    assert r.status_code == 422
    assert api.get("/api/v1/imports").json()["items"] == []
    ok = api.post(I, json=body(bad, skip_invalid=True)).json()
    assert ok["status"] == "committed" and ok["counts"]["observations_created"] == 3


def test_import_rejects_foreign_matches_and_unknown_fields(api):
    with_other = body(coffee_matches={HALO: "01234567-89ab-4def-8123-456789abcdef"})
    assert api.post(f"{I}/validate", json=with_other).json()["errors"][0]["code"] == "coffee_not_found"
    assert api.post(I, json={"export": EXPORT, "options": {"nope": 1}}).status_code == 422
    assert api.post(I, json={"export": {"x": 1}}).status_code == 422


def test_import_grinder_context(api):
    g = api.post("/api/v1/equipment", json={"category": "grinder", "name": "Synthetic C40"})
    assert g.status_code == 201, g.text
    changes, _, _ = drain(api)
    gid = find(changes, "equipment", name="Synthetic C40")["id"]
    api.post(I, json=body(grinder_id=gid))
    items = api.get("/api/v1/brew-observations").json()["items"]
    assert {o["grinder_name"] for o in items} == {"Synthetic C40"}


def test_oversized_import_is_refused_before_parsing(api):
    r = api.post(I, content=b"{" + b" " * (9 * 1024 * 1024) + b"}", headers={"Content-Type": "application/json"})
    assert r.status_code == 413 and r.json()["code"] == "request_too_large"


# --- recipe template contract (scenario 16) ----------------------------------------------


def test_golden_fixtures_match_registry_contract():
    reg = templates.registry()
    assert reg.engine_version == 1 and len(reg.templates) == 24
    assert len(GOLDEN["cases"]) == 96
    ids = {c["template_id"] for c in GOLDEN["cases"]}
    assert ids == {t.template_id for t in reg.templates}
    for case in GOLDEN["cases"]:
        run = templates.TemplateRun.model_validate({"template_id": case["template_id"], "engine_version": 1,
                                                    "inputs": case["inputs"], "calculated": case["calculated"]})
        assert run.calculated.water_mg > 0 and run.calculated.steps


@pytest.mark.parametrize("case", GOLDEN["cases"][:8], ids=lambda c: f"{c['template_id']}-{c['inputs']['dose_mg']}")
def test_s16_template_run_is_stored_verbatim_and_reproducible(api, case):
    coffee, bag = register_coffee(api)
    run = {"template_id": case["template_id"], "engine_version": 1, "inputs": case["inputs"],
           "calculated": case["calculated"]}
    r = one(api, "complete_brew", brew_payload(coffee, bag, dose=case["inputs"]["dose_mg"], template=run))
    assert r["outcome"] == "applied", r
    changes, _, _ = drain(api)
    brew = find(changes, "brew", id=r["entity"]["id"])
    stored = brew["template_run"]
    assert stored["template_known"] is True and stored["engine_version"] == 1
    want = templates.TemplateRun.model_validate(run)
    assert stored["inputs"] == want.inputs.model_dump(mode="json")
    assert stored["calculated"] == want.calculated.model_dump(mode="json")


def test_unknown_template_rejected_for_new_brews(api):
    coffee, bag = register_coffee(api)
    run = {"template_id": "fromTheFuture", "engine_version": 1, "inputs": {"dose_mg": 18000, "roast": "light"}}
    r = one(api, "complete_brew", brew_payload(coffee, bag, template=run))
    assert r["outcome"] == "rejected" and r["error"]["fields"][0]["code"] == "unknown_template"


def test_meta_lists_templates(api):
    meta = api.get(f"{S}/meta").json()
    assert {t["template_id"] for t in meta["templates"]} == {t.template_id for t in templates.registry().templates}


# --- journal and intelligence (history keeps its own semantics) ----------------------------


def test_history_joins_journal_and_intelligence_without_conversion(api):
    assert api.post(I, json=body()).json()["status"] == "committed"
    journal = api.get("/api/v1/journal", params={"origin": "history"}).json()
    assert journal["total"] == 3
    e = next(x for x in journal["items"] if x["coffee_label"] == "Synthetic Halo Beriti")
    assert e["source"] == "observation" and e["context"] == "brew" and e["enjoyment"] is None  # 5/5 is NOT 10/10
    assert e["observed_notes"] == ["sweet", "clean"] and e["detail"] == "4:6 Method · Brew Bench history"
    assert api.get("/api/v1/journal", params={"note": "sweet"}).json()["total"] == 1
    assert api.get("/api/v1/journal", params={"origin": "brew"}).json()["total"] == 0  # not mixed with brew reviews
    taste = api.get("/api/v1/intelligence/taste-dna").json()
    assert taste["sample"]["by_kind"]["history"] == 3
    assert api.get("/api/v1/intelligence/brewing").status_code == 200
    assert api.get("/api/v1/intelligence/overview").status_code == 200


def test_deducted_resolution_is_counted_once(api):
    coffee, bag = register_coffee(api, weight=1_000)
    r = one(api, "complete_brew", brew_payload(coffee, bag, review={"enjoyment": 8, "observed_notes": ["plum"]}))
    obs = r["entity"]["id"]
    assert api.get("/api/v1/journal", params={"note": "plum"}).json()["total"] == 1
    bag2 = uid()
    one(api, "register_bag", {"coffee_id": coffee, "bag": {"id": bag2, "purchased_weight_mg": 250_000}})
    assert post(api, f"/api/v1/brew-observations/{obs}/resolve", {"action": "deduct", "bag_id": bag2}).status_code == 200
    entries = api.get("/api/v1/journal", params={"note": "plum"}).json()
    assert entries["total"] == 1 and entries["items"][0]["source"] == "brew"


def test_duplicate_ids_and_bad_matches_are_reported_not_500(api):
    bean = {"id": uid(), "name": "Twice", "roaster": "Somewhere"}
    brew = {"id": uid(), "beanID": bean["id"], "dose": 18, "brewedAt": 1_760_000_000_000, "ratio": 0.0001}
    export = {"beans": [bean, dict(bean)], "brews": [brew, dict(brew)], "favorites": []}
    r = api.post(f"{I}/validate", json=body(export)).json()
    assert sorted(e["code"] for e in r["errors"]) == ["duplicate_id", "duplicate_id"]
    assert api.post(I, json=body(export)).status_code == 422
    done = api.post(I, json=body(export, skip_invalid=True))
    assert done.status_code == 200 and done.json()["status"] == "committed"
    obs = api.get("/api/v1/brew-observations", params={"origin": "import"}).json()["items"]
    assert len(obs) == 1 and obs[0]["ratio_milli"] is None  # below 1:0.0005 is unknown, never 0
    other = {"id": uid(), "name": "Other", "roaster": "Nowhere"}
    r = api.post(f"{I}/validate", json=body({"beans": [other]}, roaster_matches={"Nowhere": uid()})).json()
    assert [e["code"] for e in r["errors"]] == ["roaster_not_found"] and r["counts"]["roasters_created"] == 0


def test_reimport_after_coffee_deleted_keeps_brews_by_name(api):
    bean = {"id": uid(), "name": "Short-lived"}
    assert api.post(I, json=body({"beans": [bean]})).json()["status"] == "committed"
    coffee = next(c for c in api.get("/api/v1/coffees").json()["items"] if c["name"] == "Short-lived")
    assert api.delete(f"/api/v1/coffees/{coffee['id']}").status_code == 204
    named = {"id": uid(), "beanID": bean["id"], "beanName": "Short-lived", "dose": 15, "brewedAt": 1_760_000_000_000}
    nameless = {"id": uid(), "beanID": bean["id"], "dose": 15, "brewedAt": 1_760_000_000_000}
    r = api.post(f"{I}/validate", json=body({"beans": [bean], "brews": [named, nameless]})).json()
    assert "coffee_deleted" in [w["code"] for w in r["warnings"]]
    assert [e["code"] for e in r["errors"]] == ["invalid_brew"]  # no coffee and no name: refused, never a 500
    done = api.post(I, json=body({"beans": [bean], "brews": [named, nameless]}, skip_invalid=True))
    assert done.status_code == 200 and done.json()["status"] == "committed", done.text


def test_folded_roaster_names_suggest_and_only_an_explicit_choice_links(api):
    """Phase 7D owner decision: a case/space-folded match is a suggestion, never a merge."""
    existing = api.post("/api/v1/roasters", json={"name": "FICTIONAL  roasters"}).json()
    rows, _, _ = drain(api)
    existing_id = find(rows, "roaster", name=existing["name"])["id"]
    rep = api.post(f"{I}/validate", json=body()).json()
    suggested = [w for w in rep["warnings"] if w["code"] == "roaster_match_suggested"]
    assert suggested and any(existing_id in w["detail"] for w in suggested)
    assert rep["counts"]["roasters_matched"] == 0 and rep["counts"]["roasters_created"] == 2
    # The user accepts the suggestion explicitly for one spelling.
    rep = api.post(f"{I}/validate", json=body(roaster_matches={"Fictional Roasters": existing_id})).json()
    assert rep["counts"]["roasters_matched"] == 1 and rep["counts"]["roasters_created"] == 1
    assert api.post(I, json=body(roaster_matches={"Fictional Roasters": existing_id})).json()["status"] == "committed"
    changes, _, _ = drain(api)
    assert find(changes, "coffee", name="Synthetic Halo Beriti")["roaster_id"] == existing_id
    assert find(changes, "roaster", id=existing_id)["name"] == existing["name"]  # linked, never renamed
