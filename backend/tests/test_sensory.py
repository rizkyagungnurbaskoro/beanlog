"""Sensory Journal, independent tastings, cupping, visits, comparison (Phase 5, ADR-8)."""

import sqlite3

import pytest

from tests import dbraw

from app.core.config import get_settings
from tests.helpers import codes, make_coffee, make_roaster
from tests.inv_helpers import mk_bag, post
from tests.test_photos import png

T = "/api/v1/tastings"
J = "/api/v1/journal"
C = "/api/v1/cupping"
V = "/api/v1/visits"
S = "/api/v1/brews"


def raw():
    return dbraw.raw()


def mk_tasting(api, **body):
    r = api.post(T, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def mk_cupping(api, **body):
    r = api.post(C, json={"title": "Kenya table", **body})
    assert r.status_code == 201, r.text
    return r.json()


def add_sample(api, sid, **body):
    r = api.post(f"{C}/{sid}/samples", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def mk_visit(api, **body):
    r = api.post(V, json={"venue_name": "Little Cafe", **body})
    assert r.status_code == 201, r.text
    return r.json()


def brew_with_review(api, coffee_id, review):
    bag = mk_bag(api, coffee_id, 250_000)["bag"]
    draft = post(api, S, {"bag_id": bag["id"], "method": "pour_over"}).json()
    assert post(api, f"{S}/{draft['id']}/complete", {"dose_mg": 15_000}).status_code == 200
    r = api.put(f"{S}/{draft['id']}/review", json=review)
    assert r.status_code == 200, r.text
    return draft["id"], bag


def bag_stock(api, bag_id):
    return api.get(f"/api/v1/bags/{bag_id}").json()["remaining_weight_mg"]


# --- independent tastings ----------------------------------------------------


def test_minimal_tasting_needs_nothing_and_keeps_nulls(api):
    t = mk_tasting(api)
    assert t["context"] == "home" and t["coffee"] is None and t["coffee_label"] is None
    for f in ("aroma", "sweetness", "aftertaste", "balance", "enjoyment"):
        assert t[f] is None  # not assessed is never zero
    assert t["observed_notes"] == [] and t["stages"] == [] and t["time_known"] is False


def test_tasting_scales_and_validation(api):
    t = mk_tasting(api, context="cafe", coffee_label="  Gesha   lot ", roaster_label="Some Roaster", aroma=0,
                   aftertaste=5, balance=4, enjoyment=9, observed_notes=[" jasmine ", "Jasmine", "peach  tea"])  # fmt: skip
    assert t["aroma"] == 0 and t["aftertaste"] == 5 and t["balance"] == 4
    assert t["coffee_label"] == "Gesha lot" and t["observed_notes"] == ["jasmine", "peach tea"]
    for bad in ({"aroma": 6}, {"aroma": -1}, {"balance": 0}, {"enjoyment": 11}, {"enjoyment": 0},
                {"context": "cupping"}, {"context": "brew"}, {"aroma": "3"}, {"stages": [{}] * 7}):  # fmt: skip
        assert api.post(T, json=bad).status_code == 422, bad


def test_tasting_stages_are_structured(api):
    t = mk_tasting(api, stages=[{"label": "hot", "temperature_c": 70, "observed_notes": ["cocoa"]},
                                {"label": "cool", "notes": "more fruit"}])  # fmt: skip
    assert t["stages"][0] == {"label": "hot", "temperature_c": 70, "observed_notes": ["cocoa"], "notes": None}
    assert t["stages"][1]["temperature_c"] is None


def test_link_unidentified_tasting_later_keeps_original_labels(api):
    roaster = make_roaster(api, "Northern")
    t = mk_tasting(api, context="cafe", coffee_label="the washed one at the bar", enjoyment=8)
    coffee = make_coffee(api, "Kii AA", roaster_id=roaster["id"])
    r = api.patch(f"{T}/{t['id']}", json={"coffee_id": coffee["id"]})
    assert r.status_code == 200, r.text
    linked = r.json()
    assert linked["coffee"] == {"id": coffee["id"], "name": "Kii AA"}
    assert linked["coffee_label"] == "the washed one at the bar"  # as recorded, never overwritten
    assert linked["roaster"]["id"] == roaster["id"] and linked["roaster_label"] == "Northern"
    assert api.patch(f"{T}/{t['id']}", json={"coffee_id": 999}).status_code == 422
    # A coffee with tastings cannot be deleted (archive instead); the generic message hides blind samples.
    r = api.delete(f"/api/v1/coffees/{coffee['id']}")
    assert r.status_code == 409 and "coffee_has_tastings" in r.text and "cupping" not in r.text.lower()
    # Unlinking keeps the recorded names.
    after = api.patch(f"{T}/{t['id']}", json={"coffee_id": None}).json()
    assert after["coffee"] is None and after["coffee_label"] == "the washed one at the bar"


def test_tasting_never_touches_inventory(api):
    coffee = make_coffee(api)
    bag = mk_bag(api, coffee["id"], 250_000)["bag"]
    before = bag_stock(api, bag["id"])
    con = raw()
    events_before = con.execute("SELECT count(*) FROM inventory_event").fetchone()[0]
    con.close()
    t = mk_tasting(api, coffee_id=coffee["id"], enjoyment=7, purchased=True)
    api.patch(f"{T}/{t['id']}", json={"enjoyment": 8})
    api.delete(f"{T}/{t['id']}")
    con = raw()
    assert con.execute("SELECT count(*) FROM inventory_event").fetchone()[0] == events_before
    con.close()
    assert bag_stock(api, bag["id"]) == before


def test_archive_restore_and_delete_tasting(api):
    t = mk_tasting(api, enjoyment=5)
    assert api.post(f"{T}/{t['id']}/archive").json()["is_archived"] is True
    assert api.get(J).json()["total"] == 0
    assert api.get(J, params={"include_archived": True}).json()["total"] == 1
    assert api.post(f"{T}/{t['id']}/restore").json()["is_archived"] is False
    assert api.delete(f"{T}/{t['id']}").status_code == 204
    assert api.get(f"{T}/{t['id']}").status_code == 404


def test_null_clears_optional_values_but_not_required(api):
    t = mk_tasting(api, aroma=3, notes="x")
    r = api.patch(f"{T}/{t['id']}", json={"aroma": None, "notes": None})
    assert r.json()["aroma"] is None and r.json()["notes"] is None
    assert api.patch(f"{T}/{t['id']}", json={"context": None}).status_code == 422
    assert api.patch(f"{T}/{t['id']}", json={"observed_notes": None}).status_code == 422


# --- journal -----------------------------------------------------------------


def test_journal_unifies_brew_reviews_without_copying(api):
    coffee = make_coffee(api, "Halo")
    sid, _ = brew_with_review(api, coffee["id"], {"enjoyment": 8, "acidity": 4, "observed_notes": ["lemon"]})
    mk_tasting(api, coffee_id=coffee["id"], enjoyment=6, observed_notes=["Lemon", "honey"])
    con = raw()
    assert con.execute("SELECT count(*) FROM tasting").fetchone()[0] == 1  # brew review not copied
    con.close()
    page = api.get(J).json()
    assert page["total"] == 2
    brew = next(e for e in page["items"] if e["source"] == "brew")
    assert brew["id"] == sid and brew["origin"] == "brew" and brew["acidity"] == 4
    assert brew["aftertaste"] is None and brew["balance"] is None and brew["coffee"]["name"] == "Halo"
    # Editing the brew review is reflected in place.
    api.put(f"{S}/{sid}/review", json={"enjoyment": 9, "acidity": 4, "observed_notes": ["lemon"]})  # PUT replaces
    assert api.get(f"{J}", params={"origin": "brew"}).json()["items"][0]["enjoyment"] == 9
    # Summary counts each experience once and descriptors case-insensitively.
    summary = api.get(f"{J}/summary").json()
    assert summary["entries"] == 2 and summary["brew_reviews"] == 1 and summary["tastings"] == 1
    lemon = next(c for c in summary["top_descriptors"] if c["label"].lower() == "lemon")
    assert lemon["count"] == 2


def test_journal_excludes_drafts_and_voided_brews(api):
    coffee = make_coffee(api)
    sid, _ = brew_with_review(api, coffee["id"], {"enjoyment": 7})
    assert api.get(J).json()["total"] == 1
    assert post(api, f"{S}/{sid}/void", {"reason": "mistake"}).status_code == 200
    assert api.get(J).json()["total"] == 0


def test_journal_filters_search_and_pagination(api):
    roaster = make_roaster(api, "Square")
    a = make_coffee(api, "Ethiopia Guji", roaster_id=roaster["id"])
    b = make_coffee(api, "Brazil Cerrado")
    mk_tasting(api, coffee_id=a["id"], context="cafe", enjoyment=9, observed_notes=["bergamot"], tasted_on="2026-03-01")
    mk_tasting(api, coffee_id=b["id"], context="home", enjoyment=4, observed_notes=["cocoa"], tasted_on="2026-04-10")
    mk_tasting(api, coffee_label="mystery espresso", context="event", tasted_on="2026-05-20")
    assert api.get(J, params={"coffee_id": a["id"]}).json()["total"] == 1
    assert api.get(J, params={"roaster_id": roaster["id"]}).json()["total"] == 1
    assert api.get(J, params={"context": "home"}).json()["items"][0]["coffee"]["id"] == b["id"]
    assert api.get(J, params={"min_enjoyment": 8}).json()["total"] == 1
    assert api.get(J, params={"note": "BERGAMOT"}).json()["total"] == 1
    assert api.get(J, params={"q": "mystery"}).json()["total"] == 1
    assert api.get(J, params={"q": "Guji"}).json()["total"] == 1
    assert api.get(J, params={"q": "100%"}).json()["total"] == 0  # LIKE metacharacters are literal
    assert api.get(J, params={"date_from": "2026-04-01", "date_to": "2026-04-30"}).json()["total"] == 1
    assert api.get(J, params={"date_from": "2026-05-01", "date_to": "2026-04-01"}).status_code == 422
    page = api.get(J, params={"limit": 2}).json()
    assert page["total"] == 3 and [e["coffee_label"] for e in page["items"]][0] == "mystery espresso"
    rest = api.get(J, params={"limit": 2, "offset": 2}).json()["items"]
    assert len(rest) == 1 and rest[0]["coffee"]["id"] == a["id"]


def test_descriptor_suggestions_rank_own_then_roaster_then_common(api):
    coffee = make_coffee(api, tasting_notes=["Blackcurrant", "Jasmine tea"])
    mk_tasting(api, observed_notes=["jasmine", "honey"])
    mk_tasting(api, observed_notes=["Jasmine"])
    items = api.get(f"{J}/descriptors", params={"q": "jas"}).json()
    assert items[0] == {"text": "jasmine", "source": "yours", "count": 2}
    assert {"text": "Jasmine tea", "source": "roaster", "count": 0} in items
    assert [i["text"].casefold() for i in items].count("jasmine") == 1
    common = api.get(f"{J}/descriptors", params={"q": "cardamom"}).json()
    assert common == [{"text": "cardamom", "source": "common", "count": 0}]
    assert api.get(f"{J}/descriptors", params={"coffee_id": coffee["id"]}).status_code == 200


# --- cupping -----------------------------------------------------------------


def test_cupping_lifecycle_samples_and_completion(api):
    s = mk_cupping(api, dose_mg=11_000, water_mg=200_000, water_temp_c=93, purpose="compare Kenyans")
    assert s["status"] == "draft" and s["ratio"] == "1:18.2"
    coffee = make_coffee(api, "Kamwangi")
    s = add_sample(api, s["id"], coffee_id=coffee["id"])
    s = add_sample(api, s["id"], coffee_label="Unknown lot")
    s = add_sample(api, s["id"], sample_label="Z")
    assert [x["sample_label"] for x in s["samples"]] == ["A", "B", "Z"]
    assert api.post(f"{C}/{s['id']}/samples", json={"sample_label": "a"}).status_code == 422
    a, b, z = s["samples"]
    assert a["coffee"]["name"] == "Kamwangi" and a["context"] == "cupping"
    # Remove a sample while draft.
    assert api.delete(f"{T}/{z['id']}").status_code == 204
    api.patch(f"{T}/{a['id']}", json={"acidity": 5, "enjoyment": 9, "stages": [{"label": "warm", "observed_notes": ["tomato"]}]})
    r = post(api, f"{C}/{s['id']}/complete", {"preferred_sample_id": a["id"], "conclusion": "A was juicier"})
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "completed" and done["preferred_sample_id"] == a["id"] and done["assessed_count"] == 1
    # Completed: no more samples in or out; observations stay editable.
    assert api.post(f"{C}/{s['id']}/samples", json={}).status_code == 409
    assert api.delete(f"{T}/{b['id']}").status_code == 409
    assert api.patch(f"{T}/{b['id']}", json={"enjoyment": 6}).status_code == 200
    assert api.delete(f"{C}/{s['id']}").status_code == 409
    assert api.post(f"{C}/{s['id']}/complete", json={}).status_code == 409
    # The preferred sample is chosen at completion, then fixed; in a draft it must be one of its own samples.
    assert api.patch(f"{C}/{s['id']}", json={"preferred_sample_id": b["id"]}).status_code == 409
    other = mk_tasting(api)
    draft = mk_cupping(api)
    add_sample(api, draft["id"])
    assert api.patch(f"{C}/{draft['id']}", json={"preferred_sample_id": other["id"]}).status_code == 422
    # Sample-specific fields stay on the session.
    assert api.patch(f"{T}/{a['id']}", json={"context": "home"}).status_code == 422
    assert api.patch(f"{T}/{other['id']}", json={"sample_label": "Q"}).status_code == 422
    # Cupping samples appear in the journal once each.
    j = [e for e in api.get(J, params={"origin": "cupping"}).json()["items"] if e["cupping"]["id"] == s["id"]]
    assert len(j) == 2 and j[0]["detail"].startswith("Sample ")


def test_cupping_needs_samples_and_draft_delete_cascades(api):
    s = mk_cupping(api)
    assert api.post(f"{C}/{s['id']}/complete", json={}).status_code == 409
    add_sample(api, s["id"])
    assert api.delete(f"{C}/{s['id']}").status_code == 204
    con = raw()
    assert con.execute("SELECT count(*) FROM tasting").fetchone()[0] == 0
    con.close()


def test_blind_cupping_hides_identity_until_reveal(api):
    roaster = make_roaster(api, "Hidden Roaster")
    coffee = make_coffee(api, "Secret Gesha", roaster_id=roaster["id"], tasting_notes=["jasmine"])
    s = mk_cupping(api, blind=True)
    s = add_sample(api, s["id"], coffee_id=coffee["id"])
    sample = s["samples"][0]
    assert s["identity_hidden"] is True and sample["identity_hidden"] is True
    assert sample["coffee"] is None and sample["coffee_label"] is None and sample["roaster_notes"] == []
    assert "Secret" not in api.get(f"{T}/{sample['id']}").text
    api.patch(f"{T}/{sample['id']}", json={"enjoyment": 8, "observed_notes": ["florals"]})
    journal = api.get(J).json()
    assert "Secret" not in str(journal) and "Hidden Roaster" not in str(journal)
    assert api.get(J, params={"coffee_id": coffee["id"]}).json()["total"] == 0  # filters cannot leak
    assert api.get(J, params={"q": "Secret"}).json()["total"] == 0
    revealed = api.post(f"{C}/{s['id']}/reveal").json()
    assert revealed["identity_hidden"] is False
    shown = revealed["samples"][0]
    assert shown["coffee"]["name"] == "Secret Gesha" and shown["enjoyment"] == 8  # assessment kept
    assert shown["roaster_notes"] == ["jasmine"] and shown["observed_notes"] == ["florals"]
    assert api.get(J, params={"coffee_id": coffee["id"]}).json()["total"] == 1
    assert api.post(f"{C}/{mk_cupping(api)['id']}/reveal").status_code == 409


def test_cupping_triggers_hold_without_the_service(api):
    s = mk_cupping(api)
    add_sample(api, s["id"])
    post(api, f"{C}/{s['id']}/complete", {})
    con = raw()
    with pytest.raises(dbraw.IntegrityError, match="sensory_cupping_completed"):
        con.execute("INSERT INTO tasting (workspace_id,public_id,tasted_at,time_known,context,cupping_session_id,sample_label,sample_position,"
                    "is_preferred,observed_notes,stages,purchased,created_at,updated_at) VALUES "
                    "(1,substr(lower(hex(randomblob(18))),1,36),'2026-01-01 00:00:00.000000',1,'cupping',?,'X',5,0,'[]','[]',0,"
                    "'2026-01-01 00:00:00.000000','2026-01-01 00:00:00.000000')", (s["id"],))  # fmt: skip
    with pytest.raises(dbraw.IntegrityError, match="sensory_cupping_completed"):
        con.execute("DELETE FROM tasting WHERE cupping_session_id=?", (s["id"],))
    with pytest.raises(dbraw.IntegrityError, match="sensory_cupping_undeletable"):
        con.execute("DELETE FROM cupping_session WHERE id=?", (s["id"],))
    with pytest.raises(dbraw.IntegrityError, match="sensory_sample_session_fixed"):
        con.execute("UPDATE tasting SET cupping_session_id=NULL, sample_label=NULL, context='home'")
    con.close()
    mk_tasting(api)
    con = raw()
    with pytest.raises(dbraw.IntegrityError, match="cupping_sample"):
        con.execute("UPDATE tasting SET is_preferred=1 WHERE cupping_session_id IS NULL")
    con.close()


def test_cupping_held_at_moves_samples(api):
    s = mk_cupping(api, held_at="2026-02-01T09:00:00Z")
    s = add_sample(api, s["id"])
    assert s["samples"][0]["tasted_at"].startswith("2026-02-01T09:00")
    s = api.patch(f"{C}/{s['id']}", json={"held_at": "2026-02-03T10:00:00Z"}).json()
    assert s["samples"][0]["tasted_at"].startswith("2026-02-03T10:00")


# --- visits ------------------------------------------------------------------


def test_visit_with_tastings_purchase_link_and_policy(api):
    roaster = make_roaster(api, "Roastery One")
    v = mk_visit(api, venue_name="Roastery One HQ", kind="roastery", roaster_id=roaster["id"], city="Oslo",
                 country="Norway", enjoyment=9, would_return=True, is_favorite=True)  # fmt: skip
    assert v["roaster"]["name"] == "Roastery One" and v["tasting_count"] == 0
    coffee = make_coffee(api, roaster_id=roaster["id"])
    mk_bag(api, coffee["id"], 250_000)  # purchased: registered through the normal bag flow
    t = mk_tasting(api, context="roastery", visit_id=v["id"], coffee_id=coffee["id"], enjoyment=8, purchased=True)
    assert t["visit"] == {"id": v["id"], "name": "Roastery One HQ"}
    detail = api.get(f"{V}/{v['id']}").json()
    assert detail["tasting_count"] == 1 and detail["tastings"][0]["purchased"] is True
    assert api.get(J, params={"origin": "visit"}).json()["total"] == 1
    assert api.delete(f"{V}/{v['id']}").status_code == 409  # has tastings: archive instead
    assert api.post(f"{V}/{v['id']}/archive").json()["is_archived"] is True
    assert api.get(V).json()["total"] == 0 and api.get(V, params={"status": "all"}).json()["total"] == 1
    assert api.post(T, json={"visit_id": 999}).status_code == 422
    empty = mk_visit(api)
    assert api.delete(f"{V}/{empty['id']}").status_code == 204


def test_visit_filters_and_validation(api):
    mk_visit(api, venue_name="Cafe A", city="Tokyo", kind="cafe", visited_on="2026-01-10")
    mk_visit(api, venue_name="Fest", kind="festival", city="Berlin", visited_on="2026-06-01", is_favorite=True)
    assert api.get(V, params={"kind": "festival"}).json()["total"] == 1
    assert api.get(V, params={"city": "tokyo"}).json()["total"] == 1
    assert api.get(V, params={"favorite": True}).json()["items"][0]["venue_name"] == "Fest"
    assert api.get(V, params={"q": "caf"}).json()["total"] == 1
    assert api.get(V, params={"date_from": "2026-05-01"}).json()["total"] == 1
    for bad in ({"venue_name": " "}, {"venue_name": "x", "kind": "bar"}, {"venue_name": "x", "enjoyment": 11},
                {"venue_name": "x", "website": "javascript:alert(1)"}, {"venue_name": "x", "roaster_id": 999}):  # fmt: skip
        assert api.post(V, json=bad).status_code == 422, bad


def test_visit_photos_use_hardened_storage(api):
    from app.photos import maintenance, storage

    v = mk_visit(api)
    body = png(4, 3)
    r = api.post(f"{V}/{v['id']}/photos", content=body, headers={"content-type": "image/png"},
                 params={"caption": "the bar", "filename": "bar.png"})  # fmt: skip
    assert r.status_code == 201, r.text
    photo = r.json()
    assert photo["width"] == 4 and photo["caption"] == "the bar"
    f = api.get(f"/api/v1/visit-photos/{photo['id']}/file")
    assert f.status_code == 200 and f.content == body and f.headers["x-content-type-options"] == "nosniff"
    dup = api.post(f"{V}/{v['id']}/photos", content=body, headers={"content-type": "image/png"})
    assert dup.status_code == 409
    assert api.post(f"{V}/{v['id']}/photos", content=b"not an image", headers={"content-type": "image/png"}).status_code == 422
    assert api.post(f"{V}/{v['id']}/photos", content=body, headers={"content-type": "text/html"}).status_code == 415
    # Maintenance sees visit photos as referenced (no false orphans).
    orphans, missing, _ = maintenance.check(min_age_s=0)
    assert orphans == set() and missing == set()
    assert api.get(f"{V}/{v['id']}").json()["cover_photo_id"] == photo["id"]
    key = raw().execute("SELECT storage_key FROM visit_photo").fetchone()[0]
    assert storage.path_for_key(key).is_file()
    assert api.delete(f"{V}/{v['id']}").status_code == 204  # no tastings: photos go with it
    assert not storage.path_for_key(key).exists()


def test_visit_photo_limit_trigger(api):
    v = mk_visit(api)
    for i in range(10):
        r = api.post(f"{V}/{v['id']}/photos", content=png(2, 2, seed=i + 1), headers={"content-type": "image/png"})
        assert r.status_code == 201, r.text
    r = api.post(f"{V}/{v['id']}/photos", content=png(2, 2, seed=99), headers={"content-type": "image/png"})
    assert r.status_code == 409 and "photo_limit_reached" in r.text
    con = raw()
    row = con.execute("SELECT storage_key, content_type, byte_size, width, height, sha256 FROM visit_photo LIMIT 1").fetchone()
    with pytest.raises(dbraw.IntegrityError, match="sensory_visit_photo_limit"):
        con.execute("INSERT INTO visit_photo (workspace_id, public_id, visit_id,storage_key,content_type,byte_size,width,height,sha256,position,created_at)"
                    " VALUES (1, substr(lower(hex(randomblob(18))),1,36), ?,?,?,?,?,?,?,11,'2026-01-01 00:00:00.000000')",
                    (v["id"], "f" * 32 + ".png", *row[1:5], "e" * 64))  # fmt: skip
    with pytest.raises(dbraw.IntegrityError, match="sensory_visit_photo_immutable"):
        con.execute("UPDATE visit_photo SET sha256=? WHERE id=(SELECT min(id) FROM visit_photo)", ("d" * 64,))
    con.close()


# --- comparison and coffee sensory -------------------------------------------


def test_compare_keeps_evidence_types_apart(api):
    a = make_coffee(api, "A", country="Kenya", process="washed", tasting_notes=["blackcurrant"])
    b = make_coffee(api, "B", country="Brazil")
    brew_with_review(api, a["id"], {"enjoyment": 8, "acidity": 5})
    mk_tasting(api, coffee_id=a["id"], enjoyment=6, acidity=3, observed_notes=["tomato"])
    s = mk_cupping(api)
    s = add_sample(api, s["id"], coffee_id=a["id"])
    api.patch(f"{T}/{s['samples'][0]['id']}", json={"enjoyment": 7})
    r = api.get(f"{J}/compare", params={"coffee": [a["id"], b["id"]]})
    assert r.status_code == 200, r.text
    ca, cb = r.json()["columns"]
    assert [e["kind"] for e in ca["evidence"]] == ["brew", "tasting", "cupping"]
    brew = ca["evidence"][0]
    assert brew["mean_enjoyment"] == "8.0" and brew["count"] == 1
    acidity = next(p for p in brew["profile"] if p["dimension"] == "acidity")
    assert acidity == {"dimension": "acidity", "mean": "5.0", "n": 1}
    aft = next(p for p in brew["profile"] if p["dimension"] == "aftertaste")
    assert aft["mean"] is None and aft["n"] == 0  # unknown, not zero
    assert ca["roaster_notes"] == ["blackcurrant"] and ca["observed_notes"][0]["label"] == "tomato"
    assert cb["entries"] == 0 and cb["evidence"] == [] and cb["process"] is None
    t = mk_tasting(api, coffee_label="cafe filter", enjoyment=5)
    mixed = api.get(f"{J}/compare", params={"coffee": [a["id"]], "tasting": [t["id"]]}).json()
    assert mixed["columns"][1]["name"] == "cafe filter" and "not quality scores" in mixed["caution"]
    assert api.get(f"{J}/compare", params={"coffee": [a["id"]]}).status_code == 422
    assert api.get(f"{J}/compare", params={"coffee": [a["id"], a["id"]]}).status_code == 422
    assert api.get(f"{J}/compare", params={"coffee": [a["id"], 999]}).status_code == 404


def test_coffee_sensory_does_not_duplicate_brewing_or_touch_rating(api):
    coffee = make_coffee(api, enjoyment_rating=8)
    brew_with_review(api, coffee["id"], {"enjoyment": 9})
    # Dated before the brew (a date-only tasting sits at local noon, so "today" would depend on the clock).
    mk_tasting(api, coffee_id=coffee["id"], enjoyment=5, observed_notes=["plum"], tasted_on="2026-01-02")
    r = api.get(f"/api/v1/coffees/{coffee['id']}/sensory").json()
    assert r["brew_review_count"] == 1 and len(r["entries"]) == 1 and r["entries"][0]["source"] == "tasting"
    assert [h["enjoyment"] for h in r["enjoyment_history"]] == [5, 9]  # oldest first
    assert api.get(f"/api/v1/coffees/{coffee['id']}").json()["enjoyment_rating"] == 8
    assert api.get("/api/v1/coffees/999/sensory").status_code == 404


def test_summary_counts_and_unidentified(api):
    k = make_coffee(api, country="Kenya", process="washed", is_favorite=True)
    mk_tasting(api, coffee_id=k["id"], enjoyment=9)
    mk_tasting(api, coffee_label="unknown", enjoyment=3)
    mk_tasting(api)
    s = api.get(f"{J}/summary").json()
    assert s["entries"] == 3 and s["rated"] == 2 and s["coffees_tasted"] == 1 and s["unidentified"] == 2
    assert s["countries"] == [{"label": "Kenya", "count": 1}] and s["favorite_coffees"][0]["id"] == k["id"]
    assert s["highest_rated"][0]["enjoyment"] == 9 and s["recent_enjoyed"][0]["name"] == k["name"]
    assert codes  # imported helper kept available for future error-code assertions


# --- review regressions (Phase 5 integrity review) ---------------------------


@pytest.mark.sqlite_only("reads sqlite_master; PostgreSQL objects: app/ops/pg_schema.py, tests/test_pg_migrations.py")
def test_schema_has_sensory_triggers_and_indexes(api):
    from app.sensory.schema_checks import REQUIRED_INDEXES, REQUIRED_TRIGGERS

    con = raw()
    names = {n for (n,) in con.execute("SELECT name FROM sqlite_master WHERE type IN ('trigger','index')")}
    con.close()
    assert set(REQUIRED_TRIGGERS) <= names and set(REQUIRED_INDEXES) <= names


def test_completed_session_fixes_labels_identity_time_and_preference(api):
    coffee, other = make_coffee(api), make_coffee(api)
    s = mk_cupping(api)
    s = add_sample(api, s["id"], coffee_id=coffee["id"])
    s = add_sample(api, s["id"], coffee_label="unknown lot")
    s = add_sample(api, s["id"])
    a, b, c = s["samples"]
    post(api, f"{C}/{s['id']}/complete", {"preferred_sample_id": a["id"]})
    for sid, body in ((a["id"], {"sample_label": "Z"}), (a["id"], {"coffee_id": other["id"]}),
                      (b["id"], {"coffee_label": "renamed"})):  # fmt: skip
        r = api.patch(f"{T}/{sid}", json=body)
        assert r.status_code == 409 and "cupping_completed" in r.text, body
    assert api.patch(f"{T}/{a['id']}", json={"enjoyment": 3}).status_code == 200  # observations stay editable
    linked = api.patch(f"{T}/{c['id']}", json={"coffee_id": other["id"]})  # an unidentified sample: link once
    assert linked.status_code == 200 and linked.json()["coffee"]["id"] == other["id"]
    assert api.patch(f"{C}/{s['id']}", json={"held_at": "2020-01-01T00:00:00Z"}).status_code == 409
    assert api.patch(f"{C}/{s['id']}", json={"preferred_sample_id": b["id"]}).status_code == 409
    assert api.patch(f"{C}/{s['id']}", json={"conclusion": "A wins"}).json()["conclusion"] == "A wins"
    con = raw()
    for sql in (f"UPDATE tasting SET sample_label='Q' WHERE id={a['id']}", f"UPDATE tasting SET is_preferred=0 WHERE id={a['id']}",
                f"UPDATE cupping_session SET held_at='2020-01-01 00:00:00.000000' WHERE id={s['id']}",
                f"UPDATE cupping_session SET status='draft', completed_at=NULL WHERE id={s['id']}"):  # fmt: skip
        with pytest.raises(dbraw.IntegrityError, match="sensory_cupping_completed"):
            con.execute(sql)
    con.close()


def test_sample_label_unique_ignoring_case_on_rename(api):
    s = mk_cupping(api)
    s = add_sample(api, s["id"])
    s = add_sample(api, s["id"])
    r = api.patch(f"{T}/{s['samples'][1]['id']}", json={"sample_label": "a"})
    assert r.status_code == 422 and "label_taken" in r.text


def test_revealed_session_cannot_be_hidden_again(api):
    s = mk_cupping(api, blind=True)
    add_sample(api, s["id"], coffee_id=make_coffee(api)["id"])
    api.post(f"{C}/{s['id']}/reveal")
    r = api.patch(f"{C}/{s['id']}", json={"blind": False})
    assert r.status_code == 409 and "cupping_blind_fixed" in r.text
    assert api.get(f"{C}/{s['id']}").json()["identity_hidden"] is False


def test_archived_cupping_session_hides_its_samples(api):
    s = mk_cupping(api)
    s = add_sample(api, s["id"])
    api.patch(f"{T}/{s['samples'][0]['id']}", json={"enjoyment": 9})
    post(api, f"{C}/{s['id']}/complete", {})
    api.post(f"{C}/{s['id']}/archive")
    assert api.get(J).json()["total"] == 0
    summary = api.get(f"{J}/summary").json()
    assert summary["tastings"] == 0 and summary["highest_rated"] == []
    assert api.get(J, params={"include_archived": True}).json()["items"][0]["is_archived"] is True


def test_compare_rejects_out_of_range_ids(api):
    r = api.get(f"{J}/compare", params={"tasting": [1, 10**23]})
    assert r.status_code == 422


def test_brew_reviews_searchable_by_roaster(api):
    roaster = make_roaster(api, "Distinct Roastworks")
    coffee = make_coffee(api, roaster_id=roaster["id"])
    brew_with_review(api, coffee["id"], {"enjoyment": 7})
    items = api.get(J, params={"q": "Roastworks"}).json()["items"]
    assert [e["source"] for e in items] == ["brew"] and items[0]["roaster_label"] == "Distinct Roastworks"


def test_visit_tasting_defaults_to_visit_day_and_kind(api):
    v = mk_visit(api, kind="festival", visited_on="2026-03-14")
    t = mk_tasting(api, visit_id=v["id"])
    assert t["context"] == "event" and t["tasted_at"].startswith("2026-03-1")
    explicit = mk_tasting(api, visit_id=v["id"], context="cafe", tasted_on="2026-03-15")
    assert explicit["context"] == "cafe"


@pytest.mark.sqlite_only("drops a table as the app user; the PostgreSQL runtime role cannot (DDL is owner-only)")
def test_maintenance_tolerates_missing_visit_photo_table(api):
    from app.photos import maintenance

    con = raw()
    con.execute("DROP TABLE visit_photo")
    con.commit()
    con.close()
    orphans, missing, _ = maintenance.check(min_age_s=0)
    assert orphans == set() and missing == set()
