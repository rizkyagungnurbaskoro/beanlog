"""Pure schema validation (no DB)."""

import pytest
from pydantic import ValidationError

from app.library.schemas import CoffeeCreate, CoffeeUpdate, RoasterCreate, RoasterUpdate


def test_single_line_fields_collapse_whitespace():
    r = RoasterCreate(name="  Onyx \t  Coffee\nLab ", country="  New   Zealand ", city=" A  B ")
    assert (r.name, r.country, r.city) == ("Onyx Coffee Lab", "New Zealand", "A B")


def test_long_text_is_strip_only():
    r = RoasterCreate(name="x", notes="  line one\n\n  indented   words  \n")
    assert r.notes == "line one\n\n  indented   words"


@pytest.mark.parametrize("field", ["country", "city", "website", "notes"])
def test_empty_optional_becomes_none(field):
    assert getattr(RoasterCreate(name="x", **{field: "   "}), field) is None


@pytest.mark.parametrize("field", ["region", "farm", "personal_notes", "wishlist_note", "roast_level"])
def test_coffee_empty_optional_becomes_none(field):
    assert getattr(CoffeeCreate(name="x", **{field: " \n "}), field) is None


@pytest.mark.parametrize("name", ["", "   ", "\t\n"])
def test_blank_name_rejected(name):
    with pytest.raises(ValidationError):
        RoasterCreate(name=name)
    with pytest.raises(ValidationError):
        CoffeeCreate(name=name)


@pytest.mark.parametrize(
    "url", ["http://a.com", "https://a.com/x?y=1", " https://a.com "]
)
def test_website_ok(url):
    assert RoasterCreate(name="x", website=url).website == url.strip()


@pytest.mark.parametrize(
    "url",
    ["ftp://a.com", "javascript:alert(1)", "a.com", "http://", "https:///x", "http://a b.com", "//a.com", "http://[::1"],
)
def test_website_rejected(url):
    with pytest.raises(ValidationError):
        RoasterCreate(name="x", website=url)


def test_max_lengths():
    RoasterCreate(name="x" * 200, country="y" * 200, website="https://a.com/" + "p" * 486, notes="n" * 5000)
    for kw in (
        {"name": "x" * 201},
        {"name": "x", "country": "y" * 201},
        {"name": "x", "website": "https://a.com/" + "p" * 487},
        {"name": "x", "notes": "n" * 5001},
    ):
        with pytest.raises(ValidationError):
            RoasterCreate(**kw)


def test_collapse_applies_before_length_limit():
    assert RoasterCreate(name=("x " * 100).strip()).name == ("x " * 100).strip()  # 199 chars


@pytest.mark.parametrize("value", ["5", 5.5, "true", True])
def test_strict_ints_reject_non_ints(value):
    with pytest.raises(ValidationError):
        CoffeeCreate(name="x", enjoyment_rating=value)


@pytest.mark.parametrize(
    "field,value",
    [
        ("altitude_min_m", "100"), ("altitude_max_m", 100.0), ("harvest_year", "2024"),
        ("default_rest_days", 7.5), ("roaster_id", "1"), ("roaster_id", 0), ("roaster_id", True),
    ],
)  # fmt: skip
def test_strict_int_fields(field, value):
    with pytest.raises(ValidationError):
        CoffeeCreate(name="x", **{field: value})


@pytest.mark.parametrize("value", ["true", 1, 0, "yes", None])
def test_strict_bools(value):
    with pytest.raises(ValidationError):
        CoffeeCreate(name="x", is_favorite=value)
    with pytest.raises(ValidationError):
        RoasterCreate(name="x", is_favorite=value)


@pytest.mark.parametrize(
    "field,value",
    [
        ("enjoyment_rating", 0), ("enjoyment_rating", 11), ("harvest_year", 1899),
        ("harvest_year", 2101), ("altitude_max_m", 9001), ("altitude_min_m", -1),
        ("default_rest_days", 366), ("repurchase", "never"),
    ],
)  # fmt: skip
def test_range_violations(field, value):
    with pytest.raises(ValidationError):
        CoffeeCreate(name="x", **{field: value})


def test_range_boundaries_ok():
    CoffeeCreate(
        name="x", enjoyment_rating=1, harvest_year=1900, altitude_min_m=0, altitude_max_m=9000,
        default_rest_days=365, repurchase="maybe",
    )  # fmt: skip


def test_tasting_notes_normalization():
    c = CoffeeCreate(
        name="x",
        tasting_notes=["  Jasmine ", "jasmine", "JASMINE", "Dark   Chocolate", "", "   ", "dark chocolate", "Berry"],
    )
    assert c.tasting_notes == ["Jasmine", "Dark Chocolate", "Berry"]


def test_tasting_notes_default_none_and_empty_list():
    assert CoffeeCreate(name="x").tasting_notes is None
    assert CoffeeCreate(name="x", tasting_notes=[]).tasting_notes == []
    assert CoffeeCreate(name="x", tasting_notes=["", " "]).tasting_notes == []


def test_tasting_note_length_limits():
    assert CoffeeCreate(name="x", tasting_notes=["a" * 100]).tasting_notes == ["a" * 100]
    with pytest.raises(ValidationError):
        CoffeeCreate(name="x", tasting_notes=["a" * 101])


def test_tasting_note_count_limits():
    ok = [f"n{i}" for i in range(30)]
    assert CoffeeCreate(name="x", tasting_notes=ok).tasting_notes == ok
    with pytest.raises(ValidationError):
        CoffeeCreate(name="x", tasting_notes=ok + ["n30"])
    # duplicates/empties do not count toward the cap
    assert len(CoffeeCreate(name="x", tasting_notes=ok + ["N0", ""]).tasting_notes) == 30


@pytest.mark.parametrize("value", ["jasmine", [1, 2], [["a"]], {"a": 1}])
def test_tasting_notes_wrong_type(value):
    with pytest.raises(ValidationError):
        CoffeeCreate(name="x", tasting_notes=value)


@pytest.mark.parametrize("model", [RoasterCreate, RoasterUpdate, CoffeeCreate, CoffeeUpdate])
def test_extra_fields_forbidden(model):
    with pytest.raises(ValidationError):
        model(name="x", id=5)
    with pytest.raises(ValidationError):
        model(bogus=1)


@pytest.mark.parametrize("field", ["created_at", "updated_at", "archived_at", "is_archived", "warnings"])
def test_read_only_fields_forbidden(field):
    with pytest.raises(ValidationError):
        CoffeeUpdate(**{field: "2025-01-01T00:00:00Z"})
    with pytest.raises(ValidationError):
        RoasterUpdate(**{field: "2025-01-01T00:00:00Z"})


def test_update_distinguishes_omitted_from_null():
    u = CoffeeUpdate.model_validate({"country": None})
    assert u.model_dump(exclude_unset=True) == {"country": None}
    assert CoffeeUpdate().model_dump(exclude_unset=True) == {}


@pytest.mark.parametrize("field", ["name", "is_blend", "is_favorite", "is_wishlisted"])
def test_update_null_on_required_rejected(field):
    with pytest.raises(ValidationError):
        CoffeeUpdate.model_validate({field: None})


@pytest.mark.parametrize("field", ["name", "is_favorite"])
def test_roaster_update_null_on_required_rejected(field):
    with pytest.raises(ValidationError):
        RoasterUpdate.model_validate({field: None})


def test_validation_messages_do_not_echo_input():
    with pytest.raises(ValidationError) as ei:
        RoasterCreate(name="x", website="ftp://SENTINEL-SECRET-123")
    assert "SENTINEL-SECRET-123" not in "".join(e["msg"] for e in ei.value.errors())


def test_raw_tasting_note_list_is_bounded_before_normalization():
    with pytest.raises(ValidationError):
        CoffeeCreate(name="X", tasting_notes=[" "] * 100_000)
    assert CoffeeCreate(name="X", tasting_notes=[" "] * 50 + ["a"]).tasting_notes == ["a"]
