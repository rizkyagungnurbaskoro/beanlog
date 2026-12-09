from tests.auth_helpers import relogin
import pytest

from tests.helpers import codes, fields_of, make_coffee, make_roaster

C = "/api/v1/coffees"
R = "/api/v1/roasters"

PROVENANCE = [
    "roaster_id", "country", "region", "farm", "producer", "cooperative", "lot", "variety",
    "process", "process_detail", "altitude_min_m", "altitude_max_m", "harvest_year",
    "harvest_note", "roast_level", "blend_description", "roaster_description",
    "personal_notes", "default_rest_days", "enjoyment_rating", "repurchase",
    "wishlisted_at", "wishlist_note", "archived_at", "roaster",
]  # fmt: skip


def patch(api, cid, **body):
    return api.patch(f"{C}/{cid}", json=body)


def test_create_with_only_name(api, clock):
    c = api.post(C, json={"name": "  Guji  "})
    assert c.status_code == 201
    b = c.json()
    assert b["name"] == "Guji"
    assert all(b[k] is None for k in PROVENANCE)
    assert b["tasting_notes"] == [] and b["warnings"] == []
    assert (b["is_blend"], b["is_favorite"], b["is_wishlisted"], b["is_archived"]) == (False,) * 4
    assert b["created_at"] == b["updated_at"] == "2025-06-15T12:00:00Z"


def test_create_full_provenance_and_get_shape(api, clock):
    r = make_roaster(api, "Onyx")
    body = {
        "roaster_id": r["id"], "name": "Gesha", "country": "Panama", "region": "Boquete",
        "farm": "Hacienda", "producer": "P", "cooperative": "Co", "lot": "L1", "variety": "Gesha",
        "process": "Washed", "process_detail": "72h", "altitude_min_m": 1600,
        "altitude_max_m": 1800, "harvest_year": 2025, "harvest_note": "early", "roast_level": "Light",
        "is_blend": False, "blend_description": "bd", "roaster_description": "rd",
        "personal_notes": "pn", "default_rest_days": 10, "enjoyment_rating": 9,
        "repurchase": "yes", "is_favorite": True, "tasting_notes": ["Jasmine", "Bergamot"],
    }  # fmt: skip
    created = api.post(C, json=body).json()
    got = api.get(f"{C}/{created['id']}").json()
    for k, v in body.items():
        if k != "tasting_notes":
            assert got[k] == v, k
    assert got["roaster"] == {"id": r["id"], "name": "Onyx", "is_archived": False}
    assert [(n["note"], n["position"]) for n in got["tasting_notes"]] == [("Jasmine", 0), ("Bergamot", 1)]
    assert all(isinstance(n["id"], int) for n in got["tasting_notes"])
    assert "warnings" not in got


def test_unknown_roaster_422(api):
    r = api.post(C, json={"name": "x", "roaster_id": 999})
    assert r.status_code == 422
    assert codes(r) == ["roaster_not_found"] and fields_of(r) == ["roaster_id"]
    assert api.get(C).json()["total"] == 0


def test_archived_roaster_409_on_create_and_move(api):
    r = make_roaster(api)
    api.post(f"{R}/{r['id']}/archive")
    c = api.post(C, json={"name": "x", "roaster_id": r["id"]})
    assert c.status_code == 409 and c.json()["code"] == "roaster_archived"
    plain = make_coffee(api)
    m = patch(api, plain["id"], roaster_id=r["id"])
    assert m.status_code == 409 and m.json()["code"] == "roaster_archived"
    assert api.get(f"{C}/{plain['id']}").json()["roaster_id"] is None


def test_unchanged_archived_roaster_patch_allowed(api):
    r = make_roaster(api)
    c = make_coffee(api, roaster_id=r["id"])
    api.post(f"{R}/{r['id']}/archive")
    ok = patch(api, c["id"], roaster_id=r["id"], name="Renamed")
    assert ok.status_code == 200 and ok.json()["roaster"]["is_archived"] is True
    assert patch(api, c["id"], personal_notes="still editable").status_code == 200


def test_clear_roaster_with_null(api):
    r = make_roaster(api)
    c = make_coffee(api, roaster_id=r["id"])
    p = patch(api, c["id"], roaster_id=None).json()
    assert p["roaster_id"] is None and p["roaster"] is None


def test_archived_coffee_editable_and_independent_of_roaster(api, clock):
    r = make_roaster(api)
    c = make_coffee(api, roaster_id=r["id"])
    clock.tick(hours=1)
    a = api.post(f"{C}/{c['id']}/archive").json()
    assert a["is_archived"] and a["archived_at"] == a["updated_at"] == "2025-06-15T13:00:00Z"
    assert api.get(f"{R}/{r['id']}").json()["is_archived"] is False
    assert patch(api, c["id"], enjoyment_rating=8).status_code == 200
    clock.tick(hours=1)
    again = api.post(f"{C}/{c['id']}/archive").json()
    assert again["archived_at"] == "2025-06-15T13:00:00Z"
    restored = api.post(f"{C}/{c['id']}/restore").json()
    assert restored["is_archived"] is False and restored["archived_at"] is None
    assert api.post(f"{C}/{c['id']}/restore").json()["updated_at"] == restored["updated_at"]
    # archiving the roaster does not archive coffees
    api.post(f"{R}/{r['id']}/archive")
    assert api.get(f"{C}/{c['id']}").json()["is_archived"] is False


# --- wishlist ----------------------------------------------------------------


def test_wishlist_set_clear_and_note(api, clock):
    c = make_coffee(api)
    clock.tick(hours=1)
    w = patch(api, c["id"], is_wishlisted=True, wishlist_note="try me").json()
    assert w["is_wishlisted"] and w["wishlisted_at"] == "2025-06-15T13:00:00Z"
    assert w["wishlist_note"] == "try me"
    clock.tick(hours=1)
    again = patch(api, c["id"], is_wishlisted=True).json()
    assert again["wishlisted_at"] == "2025-06-15T13:00:00Z"  # original kept
    assert again["updated_at"] == "2025-06-15T13:00:00Z"  # no real change
    off = patch(api, c["id"], is_wishlisted=False).json()
    assert off["is_wishlisted"] is False and off["wishlisted_at"] is None
    assert off["wishlist_note"] is None  # unwishlisting clears the note
    clock.tick(hours=1)
    back = patch(api, c["id"], is_wishlisted=True).json()
    assert back["wishlisted_at"] == "2025-06-15T15:00:00Z"  # new wishlisting, new time


def test_wishlist_independent_of_archive(api):
    c = make_coffee(api, is_wishlisted=True)
    arch = api.post(f"{C}/{c['id']}/archive").json()
    assert arch["is_wishlisted"] is True
    assert api.post(f"{C}/{c['id']}/restore").json()["is_wishlisted"] is True
    wl = patch(api, c["id"], is_wishlisted=False).json()
    assert wl["is_archived"] is False


def test_wishlist_note_requires_wishlist(api):
    r = api.post(C, json={"name": "x", "wishlist_note": "n"})
    assert r.status_code == 422 and codes(r) == ["wishlist_note_requires_wishlist"]
    assert fields_of(r) == ["wishlist_note"]
    c = make_coffee(api)
    only_note = patch(api, c["id"], wishlist_note="n")
    assert only_note.status_code == 422 and fields_of(only_note) == ["wishlist_note"]
    both = api.post(C, json={"name": "y", "is_wishlisted": True, "wishlist_note": "n"})
    assert both.status_code == 201
    contradictory = patch(api, both.json()["id"], is_wishlisted=False, wishlist_note="n")
    assert contradictory.status_code == 422


def test_wishlist_note_can_be_cleared_and_edited_on_wishlisted(api):
    c = make_coffee(api, is_wishlisted=True, wishlist_note="a")
    assert patch(api, c["id"], wishlist_note="b").json()["wishlist_note"] == "b"
    p = patch(api, c["id"], wishlist_note=None).json()
    assert p["wishlist_note"] is None and p["is_wishlisted"] is True
    assert patch(api, make_coffee(api, "n")["id"], wishlist_note=None).status_code == 200


# --- merged-state validation -------------------------------------------------


def test_altitude_merged_with_stored_values(api):
    c = make_coffee(api, altitude_min_m=1000, altitude_max_m=2000)
    r = patch(api, c["id"], altitude_min_m=2500)
    assert r.status_code == 422 and fields_of(r) == ["altitude_min_m"]
    r = patch(api, c["id"], altitude_max_m=500)
    assert r.status_code == 422 and fields_of(r) == ["altitude_max_m"]
    assert patch(api, c["id"], altitude_min_m=2000).status_code == 200
    # nulling one side is fine
    assert patch(api, c["id"], altitude_max_m=None).json()["altitude_max_m"] is None
    assert patch(api, c["id"], altitude_min_m=9000).status_code == 200  # no max to compare with
    assert api.get(f"{C}/{c['id']}").json()["altitude_min_m"] == 9000


def test_altitude_create_inverted(api):
    r = api.post(C, json={"name": "x", "altitude_min_m": 2000, "altitude_max_m": 1000})
    assert r.status_code == 422 and codes(r) == ["altitude_range"]


def test_multiple_domain_errors_reported_together(api):
    r = api.post(
        C,
        json={"name": "x", "altitude_min_m": 2000, "altitude_max_m": 1000, "roaster_id": 999, "wishlist_note": "n"},
    )
    assert r.status_code == 422
    assert sorted(codes(r)) == ["altitude_range", "roaster_not_found", "wishlist_note_requires_wishlist"]
    assert set(r.json()["errors"][0]) == {"in", "field", "code", "message"}


def test_domain_errors_beat_archived_conflict(api):
    r = make_roaster(api)
    api.post(f"{R}/{r['id']}/archive")
    resp = api.post(C, json={"name": "x", "roaster_id": r["id"], "wishlist_note": "n"})
    assert resp.status_code == 422


def test_rating_and_repurchase(api):
    c = make_coffee(api)
    for v in (1, 10):
        assert patch(api, c["id"], enjoyment_rating=v).json()["enjoyment_rating"] == v
    for v in (0, 11, "5", 5.5, True):
        assert patch(api, c["id"], enjoyment_rating=v).status_code == 422, v
    assert patch(api, c["id"], enjoyment_rating=None).json()["enjoyment_rating"] is None
    for v in ("yes", "maybe", "no"):
        assert patch(api, c["id"], repurchase=v).json()["repurchase"] == v
    assert patch(api, c["id"], repurchase="YES").status_code == 422
    assert patch(api, c["id"], repurchase=None).json()["repurchase"] is None


def test_patch_null_on_required_fields(api):
    c = make_coffee(api)
    for field in ("name", "is_blend", "is_favorite", "is_wishlisted"):
        r = patch(api, c["id"], **{field: None})
        assert r.status_code == 422 and fields_of(r) == [field]


def test_omitted_leaves_unchanged_null_clears(api):
    c = make_coffee(api, country="Peru", variety="Caturra", personal_notes="x")
    p = patch(api, c["id"], variety=None, personal_notes="").json()
    assert p["country"] == "Peru" and p["variety"] is None and p["personal_notes"] is None


# --- warnings ----------------------------------------------------------------


def test_duplicate_warning_rules(api):
    r = make_roaster(api)
    first = make_coffee(api, "Guji", roaster_id=r["id"], harvest_year=2024)
    dup = api.post(C, json={"name": "guji", "roaster_id": r["id"], "harvest_year": 2024})
    assert dup.status_code == 201
    w = dup.json()["warnings"]
    assert [x["code"] for x in w] == ["possible_duplicate"] and w[0]["existing_id"] == first["id"]
    other_roaster = make_roaster(api, "Other")
    for other in ({"harvest_year": 2023}, {"harvest_year": None}, {"roaster_id": other_roaster["id"]}, {"roaster_id": None}):
        body = {"name": "Guji", "roaster_id": r["id"], "harvest_year": 2024, **other}
        assert api.post(C, json=body).json()["warnings"] == [], other


def test_duplicate_null_roaster_and_harvest_match(api):
    a = make_coffee(api, "Blend")
    b = api.post(C, json={"name": "BLEND"}).json()
    assert b["warnings"][0]["existing_id"] == a["id"]


def test_duplicate_counts_archived_and_excludes_self(api):
    a = make_coffee(api, "Solo")
    assert patch(api, a["id"], name="Solo", personal_notes="x").json()["warnings"] == []
    b = make_coffee(api, "Other")
    api.post(f"{C}/{a['id']}/archive")
    hit = patch(api, b["id"], name="solo").json()
    assert hit["warnings"][0]["existing_id"] == a["id"]
    # self rename to same name with different case: self excluded
    assert patch(api, a["id"], name="SOLO").json()["warnings"][0]["existing_id"] == b["id"]
    single = make_coffee(api, "Unique")
    assert patch(api, single["id"], name="UNIQUE").json()["warnings"] == []


def test_duplicate_warning_only_when_relevant_fields_touched(api):
    make_coffee(api, "Dup")
    d = make_coffee(api, "Dup")
    assert patch(api, d["id"], personal_notes="x").json()["warnings"] == []
    assert patch(api, d["id"], harvest_year=None).json()["warnings"][0]["code"] == "possible_duplicate"


def test_harvest_year_unusual_uses_clock(api, clock):
    assert make_coffee(api, harvest_year=2026)["warnings"] == []  # clock year 2025 -> 2026 ok
    w = make_coffee(api, harvest_year=2027)["warnings"]
    assert [x["code"] for x in w] == ["harvest_year_unusual"]
    assert [x["code"] for x in make_coffee(api, harvest_year=1999)["warnings"]] == ["harvest_year_unusual"]
    assert make_coffee(api, harvest_year=2000)["warnings"] == []
    clock.set(clock.now.replace(year=2030))
    relogin(api)  # the fake clock jumped past the session's lifetime
    assert make_coffee(api, harvest_year=2027)["warnings"] == []


def test_altitude_unusual(api):
    assert make_coffee(api, altitude_max_m=3000)["warnings"] == []
    w = make_coffee(api, altitude_max_m=3001)["warnings"]
    assert [x["code"] for x in w] == ["altitude_unusual"]
    c = make_coffee(api)
    assert [x["code"] for x in patch(api, c["id"], altitude_max_m=4000).json()["warnings"]] == ["altitude_unusual"]
    assert patch(api, c["id"], personal_notes="x").json()["warnings"] == []  # untouched field


# --- updated_at --------------------------------------------------------------


def test_updated_at_bumps_only_on_real_change(api, clock):
    c = make_coffee(api, country="Peru", tasting_notes=["Plum"])
    base = "2025-06-15T12:00:00Z"
    clock.tick(hours=1)
    for body in (
        {}, {"country": "Peru"}, {"country": " Peru "},
        {"tasting_notes": [" Plum "]}, {"is_favorite": False}, {"is_wishlisted": False},
    ):  # fmt: skip
        got = patch(api, c["id"], **body)
        assert got.status_code == 200
        assert got.json()["updated_at"] == base, body
    # note spelling-only change is a real change
    assert patch(api, c["id"], tasting_notes=["PLUM"]).json()["updated_at"] == "2025-06-15T13:00:00Z"
    clock.tick(hours=1)
    # notes-only change
    p = patch(api, c["id"], tasting_notes=["PLUM", "Fig"]).json()
    assert p["updated_at"] == "2025-06-15T14:00:00Z" and p["created_at"] == base
    clock.tick(hours=1)
    assert patch(api, c["id"], country="Chile").json()["updated_at"] == "2025-06-15T15:00:00Z"


def test_delete_cascades_notes(api, migrated_db):
    from sqlalchemy import text

    c = make_coffee(api, tasting_notes=["a", "b"])
    assert api.delete(f"{C}/{c['id']}").status_code == 204
    assert api.get(f"{C}/{c['id']}").status_code == 404
    with migrated_db.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM coffee_tasting_note")).scalar() == 0


def test_404_shapes(api):
    for call in (
        lambda: api.get(f"{C}/999"),
        lambda: api.patch(f"{C}/999", json={"name": "x"}),
        lambda: api.delete(f"{C}/999"),
        lambda: api.post(f"{C}/999/archive"),
        lambda: api.post(f"{C}/999/restore"),
    ):
        r = call()
        assert r.status_code == 404
        assert r.json() == {"detail": "Coffee not found.", "code": "not_found"}


@pytest.mark.parametrize("big", [2**31, 3_000_000_000, 2**63 - 1])
def test_ids_beyond_32_bits_are_not_found_not_500(api, big):
    """Ids are 64-bit on both backends: a large id is simply unknown (PostgreSQL once bound
    it as a 32-bit INTEGER and answered 500, Phase 7B review)."""
    for path in (f"{C}/{big}", f"/api/v1/roasters/{big}", f"/api/v1/bags/{big}", f"/api/v1/brews/{big}",
                 f"/api/v1/tastings/{big}", f"/api/v1/coffees/{big}/photos"):
        r = api.get(path)
        assert r.status_code == 404, (path, r.status_code, r.text)
    r = api.post(C, json={"name": "Big id roaster", "roaster_id": big})
    assert r.status_code == 422 and r.json()["code"] != "internal_error", r.text


@pytest.mark.parametrize(
    "body",
    [{"id": 1}, {"is_archived": True}, {"archived_at": None}, {"wishlisted_at": None}, {"roaster": {}}, {"bogus": 1}],
)
def test_readonly_and_unknown_fields_422(api, body):
    c = make_coffee(api)
    assert patch(api, c["id"], **body).status_code == 422
    assert api.post(C, json={"name": "x", **body}).status_code == 422
