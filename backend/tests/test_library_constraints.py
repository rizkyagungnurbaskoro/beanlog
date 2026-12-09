"""Raw-SQL checks that the DB itself enforces the library invariants.

The API validates first, so these go straight to SQLite on a migrated temp DB.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.sqlite_only("SQLite CHECK constraints incl. typeof()/type affinity; PostgreSQL parity: tests/test_pg_parity.py")

NOW = "2025-01-01 00:00:00"


@pytest.fixture
def conn(migrated_db):
    with migrated_db.connect() as c:
        yield c
        c.rollback()


def _roaster(conn, **over):
    row = {"name": "R", "is_favorite": 0, "created_at": NOW, "updated_at": NOW, **over}
    cols = ", ".join(row)
    params = ", ".join(f":{k}" for k in row)
    conn.execute(text(f"INSERT INTO roaster (workspace_id, public_id, {cols}) VALUES (1, substr(lower(hex(randomblob(18))),1,36), {params})"), row)


def _coffee(conn, **over):
    row = {
        "name": "C", "is_blend": 0, "is_favorite": 0,
        "created_at": NOW, "updated_at": NOW, **over,
    }  # fmt: skip
    cols = ", ".join(row)
    params = ", ".join(f":{k}" for k in row)
    conn.execute(text(f"INSERT INTO coffee (workspace_id, public_id, {cols}) VALUES (1, substr(lower(hex(randomblob(18))),1,36), {params})"), row)


def _note(conn, **over):
    row = {"coffee_id": 1, "note": "jasmine", "position": 0, **over}
    cols = ", ".join(row)
    params = ", ".join(f":{k}" for k in row)
    conn.execute(text(f"INSERT INTO coffee_tasting_note (workspace_id, {cols}) VALUES (1, {params})"), row)


def _rejected(fn, conn, **kw):
    with pytest.raises(IntegrityError):
        with conn.begin_nested():  # SAVEPOINT: keep earlier inserts of the test
            fn(conn, **kw)


def _stored(conn, table, col):
    return conn.execute(text(f"SELECT {col}, typeof({col}) FROM {table}")).one()


def test_foreign_keys_pragma_on_for_app_engine(migrated_db):
    with migrated_db.connect() as c:
        assert c.execute(text("PRAGMA foreign_keys")).scalar() == 1


# --- blank names -------------------------------------------------------------


BLANKS = [
    "", " ", "   ", "\t", "\n", "\r\n", "\t \n", "\x0b", "\x0c", "\x85", "\u00a0", "\u1680",
    "\u2003", "\u200b", "\u200c", "\u200d", "\u200e", "\u2028", "\u2029", "\u202f", "\u205f",
    "\u2060", "\u3000", "\ufeff", "\u200b \u200d\t",
]  # fmt: skip


@pytest.mark.parametrize("name", BLANKS, ids=lambda s: repr(s))
def test_blank_or_invisible_only_values_rejected_by_db(conn, name):
    """SQLite trim() alone strips only spaces; the CHECK also trims tabs, newlines,
    NBSP and the common zero-width/format characters."""
    _rejected(_roaster, conn, name=name)
    _rejected(_coffee, conn, name=name)
    _coffee(conn)
    _rejected(_note, conn, note=name)


@pytest.mark.parametrize(
    "name", ["A\t", "\u200bA", "\u00a0x\u00a0", "می\u200cخواهم", "👨\u200d👩\u200d👧", "東京 珈琲"]
)
def test_meaningful_international_values_accepted(conn, name):
    _roaster(conn, name=name)
    _coffee(conn, name=name)
    _coffee(conn)
    _note(conn, note=name)
    assert conn.execute(text("SELECT name FROM roaster WHERE name=:n"), {"n": name}).scalar() == name


def test_db_check_is_a_backstop_not_full_unicode_validation(conn):
    """Documented difference: the DB trims a fixed list of whitespace/format characters.
    Other invisible code points (e.g. soft hyphen U+00AD) pass the DB CHECK; the API
    rejects them because it rejects any text made only of control/format/separator
    characters (see test_library_blank_content.py)."""
    _roaster(conn, name="\u00ad")


def test_valid_names_accepted(conn):
    _roaster(conn, name="x")
    _coffee(conn, name="x")
    _note(conn, note="x")


# --- numeric ranges: rejects, boundaries ------------------------------------

RANGES = [
    ("enjoyment_rating", [0, 11, 5.5, "abc", -1], [1, 10]),
    ("altitude_min_m", [-1, 9001, 100.5, "abc"], [0, 9000]),
    ("altitude_max_m", [-1, 9001, 100.5, "abc"], [0, 9000]),
    ("harvest_year", [1899, 2101, 2024.5, "abc"], [1900, 2100, 2024]),
    ("default_rest_days", [-1, 366, 7.5, "abc"], [0, 365]),
]


@pytest.mark.parametrize(
    "col,bad,good", RANGES, ids=[r[0] for r in RANGES]
)
def test_numeric_ranges(conn, col, bad, good):
    for value in bad:
        _rejected(_coffee, conn, **{col: value})
    for value in good:
        _coffee(conn, **{col: value})
        assert conn.execute(text(f"SELECT typeof({col}) FROM coffee ORDER BY id DESC")).scalar() == "integer"
    conn.execute(text("DELETE FROM coffee"))
    _coffee(conn, **{col: None})


def test_numeric_text_is_coerced_by_affinity_and_accepted(conn):
    """Actual SQLite behavior: INTEGER affinity converts '5' to integer 5 before CHECK runs.

    The typeof() guard therefore rejects REAL/non-numeric text, not numeric-looking text.
    """
    _coffee(conn, enjoyment_rating="5")
    assert _stored(conn, "coffee", "enjoyment_rating") == (5, "integer")


def test_integer_valued_real_is_coerced_and_accepted(conn):
    """Actual behavior: 5.0 is stored as integer 5 by affinity; 5.5 is rejected (above)."""
    _coffee(conn, enjoyment_rating=5.0)
    assert _stored(conn, "coffee", "enjoyment_rating") == (5, "integer")


def test_altitude_order(conn):
    _rejected(_coffee, conn, altitude_min_m=2000, altitude_max_m=1000)
    _coffee(conn, altitude_min_m=1000, altitude_max_m=1000)
    _coffee(conn, altitude_min_m=1000, altitude_max_m=2000)
    _coffee(conn, altitude_min_m=1000)
    _coffee(conn, altitude_max_m=1000)


@pytest.mark.parametrize("value", ["yes", "maybe", "no"])
def test_repurchase_valid(conn, value):
    _coffee(conn, repurchase=value)


@pytest.mark.parametrize("value", ["", "YES", "never", 1, "yes "])
def test_repurchase_invalid(conn, value):
    _rejected(_coffee, conn, repurchase=value)


# --- flags -------------------------------------------------------------------


@pytest.mark.parametrize("table_fn,col", [(_coffee, "is_favorite"), (_coffee, "is_blend"), (_roaster, "is_favorite")])
def test_flags(conn, table_fn, col):
    for bad in (2, -1, "x", 0.5):
        _rejected(table_fn, conn, **{col: bad})
    table_fn(conn, **{col: 0})
    table_fn(conn, **{col: 1})


def test_flag_integer_valued_real_is_coerced(conn):
    """Actual behavior: BOOLEAN has NUMERIC affinity, so 1.0 is stored as integer 1."""
    _coffee(conn, is_favorite=1.0)
    assert _stored(conn, "coffee", "is_favorite") == (1, "integer")


def test_flag_not_null(conn):
    _rejected(_coffee, conn, is_favorite=None)


# --- notes / wishlist --------------------------------------------------------


def test_position_range(conn):
    _coffee(conn)
    _rejected(_note, conn, position=-1)
    _rejected(_note, conn, position="x")
    _rejected(_note, conn, position=1.5)
    _note(conn, position=0)


def test_wishlist_note_requires_wishlisted_at(conn):
    _rejected(_coffee, conn, wishlist_note="want")
    _coffee(conn, wishlist_note="want", wishlisted_at=NOW)
    _coffee(conn, wishlisted_at=NOW)
    _coffee(conn)


# --- keys --------------------------------------------------------------------


def test_unique_coffee_position(conn):
    _coffee(conn)
    _coffee(conn, name="other")
    _note(conn, position=0)
    _rejected(_note, conn, note="different", position=0)
    _note(conn, note="x", position=1)
    _note(conn, coffee_id=2, position=0)  # same position, other coffee


def test_coffee_roaster_fk(conn):
    _rejected(_coffee, conn, roaster_id=999)
    _coffee(conn, roaster_id=None)
    _roaster(conn)
    _coffee(conn, roaster_id=1)


def test_roaster_delete_restricted_when_coffees_exist(conn):
    _roaster(conn)
    _coffee(conn, roaster_id=1)
    with pytest.raises(IntegrityError):
        with conn.begin_nested():
            conn.execute(text("DELETE FROM roaster WHERE id=1"))
    conn.execute(text("DELETE FROM coffee"))
    conn.execute(text("DELETE FROM roaster WHERE id=1"))


def test_note_requires_existing_coffee(conn):
    _rejected(_note, conn, coffee_id=42)


def test_notes_cascade_when_coffee_deleted(conn):
    _coffee(conn)
    _note(conn, position=0)
    _note(conn, note="b", position=1)
    conn.execute(text("DELETE FROM coffee WHERE id=1"))
    assert conn.execute(text("SELECT count(*) FROM coffee_tasting_note")).scalar() == 0
