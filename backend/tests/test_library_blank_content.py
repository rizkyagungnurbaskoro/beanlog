"""Names and notes with no meaningful content are rejected; real international text is kept.

API rule: text made ONLY of control / format (zero-width, joiners, direction marks, BOM) /
separator characters has no content. Text that merely *contains* such characters (e.g. a
ZWNJ inside a Persian word) is stored untouched. The database CHECK is a narrower backstop
(see test_library_constraints.py): it trims a fixed list of whitespace/format characters.
"""

import pytest

from tests.helpers import codes, fields_of, make_coffee, make_roaster

R, C = "/api/v1/roasters", "/api/v1/coffees"

INVISIBLE_ONLY = [
    "​", "‌", "‍", "⁠", "﻿", "‎‏", "­",
    "  ", "　", " ", "\t\n", "​ ‍ ﻿", "\x1f",
]  # fmt: skip
# NUL is not in this list: since Phase 7D it is refused at the boundary (422 unstorable_text,
# tests/test_unstorable_text.py) instead of being treated as blank.

MEANINGFUL = [
    "می‌خواهم",  # ZWNJ inside a Persian word
    "👨‍👩‍👧",  # ZWJ emoji sequence
    "​Africa",  # leading zero-width space is kept as submitted
    "東京 珈琲 ☕",
    "Café Ñandú",
    "Ünal Kahve",
    "  spaced   out  ",  # whitespace collapses, text survives
]


@pytest.mark.parametrize("name", INVISIBLE_ONLY, ids=lambda s: repr(s))
def test_invisible_only_names_rejected(api, name):
    for path in (R, C):
        r = api.post(path, json={"name": name})
        assert r.status_code == 422, (path, r.text)
        assert fields_of(r) == ["name"]
        assert name not in r.text or name.strip() == ""
    rid = make_roaster(api, "Real")["id"]
    cid = make_coffee(api, "Real coffee")["id"]
    assert api.patch(f"{R}/{rid}", json={"name": name}).status_code == 422
    assert api.patch(f"{C}/{cid}", json={"name": name}).status_code == 422
    assert api.get(f"{R}/{rid}").json()["name"] == "Real"
    assert api.get(f"{C}/{cid}").json()["name"] == "Real coffee"


@pytest.mark.parametrize("name", MEANINGFUL, ids=lambda s: repr(s))
def test_meaningful_international_names_preserved(api, name):
    expected = " ".join(name.split())
    assert make_roaster(api, name)["name"] == expected
    coffee = make_coffee(api, name)
    assert coffee["name"] == expected
    assert api.get(f"{C}/{coffee['id']}").json()["name"] == expected


@pytest.mark.parametrize("value", INVISIBLE_ONLY, ids=lambda s: repr(s))
def test_invisible_only_optional_fields_become_null(api, value):
    coffee = make_coffee(
        api, country="Kenya", region=value, farm=value, personal_notes=value, roaster_description=value
    )
    assert coffee["country"] == "Kenya"
    for field in ("region", "farm", "personal_notes", "roaster_description"):
        assert coffee[field] is None, field
    patched = api.patch(f"{C}/{coffee['id']}", json={"country": value}).json()
    assert patched["country"] is None


def test_invisible_only_tasting_notes_are_dropped_like_blank_ones(api):
    coffee = make_coffee(
        api, tasting_notes=["​", "  ", "Jasmine", "⁠﻿", "\t", "Peach"]
    )
    assert [n["note"] for n in coffee["tasting_notes"]] == ["Jasmine", "Peach"]
    assert [n["position"] for n in coffee["tasting_notes"]] == [0, 1]
    again = api.patch(f"{C}/{coffee['id']}", json={"tasting_notes": ["​", "Peach"]}).json()
    assert [n["note"] for n in again["tasting_notes"]] == ["Peach"]
    assert again["tasting_notes"][0]["id"] == coffee["tasting_notes"][1]["id"]


def test_meaningful_tasting_notes_with_invisible_characters_are_kept(api):
    coffee = make_coffee(api, tasting_notes=["می‌خواهم", "👨‍👩‍👧"])
    assert [n["note"] for n in coffee["tasting_notes"]] == ["می‌خواهم", "👨‍👩‍👧"]


def test_dedupe_still_case_insensitive_after_content_rule(api):
    coffee = make_coffee(api, tasting_notes=["Jasmine", "​", "jasmine", "JASMINE "])
    assert [n["note"] for n in coffee["tasting_notes"]] == ["Jasmine"]


def test_api_rejects_what_the_db_backstop_would_accept(api):
    """Soft hyphen (U+00AD) is a format character: not in the DB trim list, but the API
    rejects a name made only of it."""
    r = api.post(R, json={"name": "­"})
    assert r.status_code == 422 and codes(r) == ["value_error"]
