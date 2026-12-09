"""Coffee listing: search, filters, sorting, pagination, query count.

Case-insensitivity limitation (documented, asserted below): SQLite LIKE and lower()
fold ASCII letters only, so 'É' does not match 'é'. That is accepted for v0.1.
"""

import pytest

from tests.auth_helpers import AUTH_STATEMENTS
from sqlalchemy import event

from tests.helpers import make_coffee, make_roaster

C = "/api/v1/coffees"


def ls(api, **params):
    r = api.get(C, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def names(api, **params):
    return [i["name"] for i in ls(api, **params)["items"]]


@pytest.fixture
def catalog(api, clock):
    onyx = make_roaster(api, "Onyx")["id"]
    tim = make_roaster(api, "Tim Wendelboe")["id"]
    rows = [
        dict(name="Guji Natural", roaster_id=onyx, country="Ethiopia", process="Natural",
             variety="Heirloom", roast_level="Light", enjoyment_rating=9, harvest_year=2025,
             repurchase="yes", is_favorite=True, tasting_notes=["Blueberry", "Jasmine", "Blueberry jam"]),
        dict(name="Huila Washed", roaster_id=onyx, country="Colombia", process="Washed",
             variety="Caturra, Castillo", roast_level="Medium", enjoyment_rating=6, harvest_year=2024,
             repurchase="maybe", personal_notes="Great 100% for _milk_", tasting_notes=["Caramel"]),
        dict(name="Kenya AA", roaster_id=tim, country="Kenya", process="Washed", variety="SL28",
             roast_level="Light", repurchase="no", is_wishlisted=True, wishlist_note="try"),
        dict(name="house blend", is_blend=True, country="Brazil", enjoyment_rating=3),
        dict(name="Old Archived", roaster_id=tim, country="Ethiopia", process="Washed",
             enjoyment_rating=7, harvest_year=2023),
    ]
    out = {}
    for row in rows:
        clock.tick(minutes=1)
        out[row["name"]] = make_coffee(api, **row)["id"]
    api.post(f"{C}/{out['Old Archived']}/archive")
    return out


# --- search ------------------------------------------------------------------


def test_default_is_active_sorted_by_name_case_insensitive(api, catalog):
    assert names(api) == ["Guji Natural", "house blend", "Huila Washed", "Kenya AA"]


def test_search_across_coffee_roaster_and_note_fields(api, catalog):
    assert names(api, q="guji") == ["Guji Natural"]  # coffee name
    assert names(api, q="tim") == ["Kenya AA"]  # roaster name
    assert names(api, q="colombia") == ["Huila Washed"]  # country
    assert names(api, q="jasmine") == ["Guji Natural"]  # tasting note
    assert names(api, q="caturra") == ["Huila Washed"]  # variety
    assert names(api, q="MILK") == ["Huila Washed"]  # personal notes, ASCII ci


def test_search_tokens_and_across_fields_or_within(api, catalog):
    assert names(api, q="onyx jasmine") == ["Guji Natural"]  # roaster AND note
    assert names(api, q="onyx tim") == []  # no coffee matches both
    assert names(api, q="washed onyx") == ["Huila Washed"]
    assert names(api, q="  onyx   washed ") == ["Huila Washed"]


def test_note_match_does_not_duplicate_rows_or_inflate_total(api, catalog):
    page = ls(api, q="blueberry")  # matches two notes of the same coffee
    assert [i["name"] for i in page["items"]] == ["Guji Natural"]
    assert page["total"] == 1
    page = ls(api, q="blueberry jam")  # AND: both tokens on possibly different notes
    assert page["total"] == 1
    assert ls(api, q="b", status="all")["total"] == len(names(api, q="b", status="all"))


@pytest.mark.parametrize("q,expected", [("100%", ["Huila Washed"]), ("_milk_", ["Huila Washed"]), ("%", ["Huila Washed"]), ("_", ["Huila Washed"])])
def test_like_wildcards_matched_literally(api, catalog, q, expected):
    assert names(api, q=q) == expected


def test_backslash_literal_and_no_wildcard_leak(api, catalog):
    assert names(api, q="\\") == []
    assert names(api, q="g_ji") == []  # '_' must not act as a single-char wildcard
    assert names(api, q="g%i") == []


def test_q_limits(api, catalog):
    assert api.get(C, params={"q": "a" * 101}).status_code == 422
    r = api.get(C, params={"q": "a b c d e f g h i"})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "q"
    assert r.json()["errors"][0]["in"] == "query"
    assert api.get(C, params={"q": "a b c d e f g h"}).status_code == 200


@pytest.mark.sqlite_only("documents SQLite's ASCII-only lower(); PostgreSQL folds Unicode (next test)")
def test_ascii_only_case_insensitivity_documented_limitation(api):
    make_coffee(api, "Café Éclair", country="Éthiopie", personal_notes="ÉCLAT")
    assert names(api, q="café") == ["Café Éclair"]  # exact-case non-ASCII matches
    assert names(api, q="CAFé") == ["Café Éclair"]  # ASCII letters fold
    assert names(api, q="cafÉ") == []  # 'É' vs stored 'é' does not match
    assert names(api, q="éclat") == []  # 'é' vs stored 'É' does not match
    assert names(api, q="ÉCLAT") == ["Café Éclair"]
    assert names(api, country="éthiopie") == []  # filters share the limitation
    assert names(api, country="Éthiopie") == ["Café Éclair"]


@pytest.mark.postgresql_only
def test_unicode_case_insensitivity_on_postgresql(api):
    make_coffee(api, "Café Éclair", country="Éthiopie", personal_notes="ÉCLAT")
    for q in ("café", "CAFÉ", "cafÉ", "éclat", "ÉCLAT"):
        assert names(api, q=q) == ["Café Éclair"], q
    assert names(api, country="éthiopie") == ["Café Éclair"]


# --- filters -----------------------------------------------------------------


def test_filters(api, catalog):
    assert names(api, roaster_id=1)  # Onyx == ["Guji Natural", "Huila Washed"]
    assert names(api, country="ETHIOPIA") == ["Guji Natural"]
    assert names(api, process="washed") == ["Huila Washed", "Kenya AA"]
    assert names(api, variety="cast") == ["Huila Washed"]  # contains
    assert names(api, variety="heirloom") == ["Guji Natural"]
    assert names(api, roast_level="LIGHT") == ["Guji Natural", "Kenya AA"]
    assert names(api, is_favorite=True) == ["Guji Natural"]
    assert names(api, is_favorite=False) == ["house blend", "Huila Washed", "Kenya AA"]
    assert names(api, wishlisted=True) == ["Kenya AA"]
    assert names(api, wishlisted=False) == ["Guji Natural", "house blend", "Huila Washed"]
    assert names(api, repurchase="maybe") == ["Huila Washed"]


def test_min_rating_excludes_nulls(api, catalog):
    assert names(api, min_rating=1) == ["Guji Natural", "house blend", "Huila Washed"]
    assert names(api, min_rating=6) == ["Guji Natural", "Huila Washed"]
    assert names(api, min_rating=10) == []


def test_status_filter(api, catalog):
    assert names(api, status="archived") == ["Old Archived"]
    assert len(names(api, status="all")) == 5
    assert api.get(C, params={"status": "x"}).status_code == 422


def test_filter_combinations(api, catalog):
    assert names(api, status="all", country="ethiopia", process="washed") == ["Old Archived"]
    assert names(api, roaster_id=1, process="washed", min_rating=7) == []
    assert names(api, roaster_id=1, process="washed", min_rating=6) == ["Huila Washed"]
    assert names(api, q="light", roast_level="light", wishlisted=True) == ["Kenya AA"]
    assert ls(api, country="nowhere")["total"] == 0


def test_filter_validation(api):
    for params in ({"min_rating": 0}, {"min_rating": 11}, {"repurchase": "never"}, {"roaster_id": 0}, {"sort": "country"}):
        assert api.get(C, params=params).status_code == 422, params


# --- sort / paging -----------------------------------------------------------


@pytest.fixture
def sortable(api, clock):
    spec = [
        ("b-two", 5, 2024), ("A-one", None, None), ("c-three", 9, 2025),
        ("B-dup", 5, 2024), ("d-four", 1, None), ("e-five", None, 2022),
    ]
    ids = {}
    for name, rating, year in spec:
        clock.tick(minutes=1)
        ids[name] = make_coffee(api, name, enjoyment_rating=rating, harvest_year=year)["id"]
    clock.tick(minutes=1)
    api.patch(f"{C}/{ids['b-two']}", json={"country": "touch"})  # updated_at differs
    return ids


def test_sort_name_case_insensitive(api, sortable):
    assert names(api, sort="name") == ["A-one", "B-dup", "b-two", "c-three", "d-four", "e-five"]
    got = names(api, sort="name")
    assert [n.lower() for n in got] == sorted(n.lower() for n in got)
    assert names(api, sort="-name") == list(reversed(got))


def test_sort_timestamps(api, sortable):
    assert names(api, sort="created_at") == ["b-two", "A-one", "c-three", "B-dup", "d-four", "e-five"]
    assert names(api, sort="-created_at") == ["e-five", "d-four", "B-dup", "c-three", "A-one", "b-two"]
    assert names(api, sort="updated_at")[-1] == "b-two"
    assert names(api, sort="-updated_at")[0] == "b-two"


def test_sort_rating_nulls_last_both_directions_ties_by_id(api, sortable):
    assert names(api, sort="-enjoyment_rating") == ["c-three", "b-two", "B-dup", "d-four", "A-one", "e-five"]
    assert names(api, sort="enjoyment_rating") == ["d-four", "b-two", "B-dup", "c-three", "A-one", "e-five"]


def test_sort_harvest_year_nulls_last_both_directions(api, sortable):
    assert names(api, sort="harvest_year") == ["e-five", "b-two", "B-dup", "c-three", "A-one", "d-four"]
    assert names(api, sort="-harvest_year") == ["c-three", "b-two", "B-dup", "e-five", "A-one", "d-four"]


@pytest.mark.parametrize(
    "sort",
    ["name", "-name", "created_at", "-created_at", "updated_at", "-updated_at",
     "enjoyment_rating", "-enjoyment_rating", "harvest_year", "-harvest_year"],
)  # fmt: skip
def test_pagination_covers_every_row_exactly_once(api, sortable, sort):
    full = [i["id"] for i in ls(api, sort=sort)["items"]]
    paged = []
    for offset in range(0, 6, 2):
        page = ls(api, sort=sort, limit=2, offset=offset)
        assert page["total"] == 6
        paged += [i["id"] for i in page["items"]]
    assert paged == full and sorted(paged) == sorted(sortable.values())


def test_total_and_offset_beyond(api, sortable):
    page = ls(api, offset=100)
    assert page["items"] == [] and page["total"] == 6 and page["offset"] == 100
    assert api.get(C, params={"limit": 201}).status_code == 422
    assert ls(api, limit=200)["limit"] == 200


def test_unknown_sort_422(api):
    r = api.get(C, params={"sort": "-bogus"})
    assert r.status_code == 422 and r.json()["code"] == "validation_error"


# --- N+1 ---------------------------------------------------------------------


def _count_statements(engine, call):
    seen = []

    def before(conn, cursor, statement, parameters, context, executemany):
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", before)
    try:
        call()
    finally:
        event.remove(engine, "before_cursor_execute", before)
    return len(seen)


def test_listing_has_constant_query_count(api, migrated_db):
    r = make_roaster(api, "R")
    for i in range(5):
        make_coffee(api, f"c{i}", roaster_id=r["id"], tasting_notes=["a", "b", "c"])
    small = _count_statements(migrated_db, lambda: ls(api, limit=50))
    for i in range(5, 20):
        make_coffee(api, f"c{i}", roaster_id=r["id"], tasting_notes=["a", "b", "c"])
    page = {}
    large = _count_statements(migrated_db, lambda: page.update(ls(api, limit=50)))
    assert len(page["items"]) == 20 and all(len(i["tasting_notes"]) == 3 for i in page["items"])
    assert large == small
    assert large <= 5 + AUTH_STATEMENTS


@pytest.mark.parametrize("path", ["/api/v1/coffees", "/api/v1/roasters"])
def test_offset_beyond_sqlite_integer_is_422_not_500(api, path):
    r = api.get(path, params={"offset": 2**63})
    assert r.status_code == 422
    assert r.json()["code"] == "validation_error"
    assert api.get(path, params={"offset": 2**63 - 1}).json()["items"] == []


def test_blank_filters_are_treated_as_absent(api, catalog):
    everything = ls(api)["total"]
    assert everything > 0
    for blank in ("", "   "):
        for key in ("country", "process", "roast_level", "variety"):
            assert ls(api, **{key: blank})["total"] == everything, key
    assert api.get("/api/v1/roasters", params={"country": "  "}).json()["total"] >= 1
