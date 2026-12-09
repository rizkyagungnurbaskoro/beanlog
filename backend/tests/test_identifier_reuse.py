"""Catalog identifiers are never reused after a delete (SQLite AUTOINCREMENT).

AUTOINCREMENT only prevents a *deleted* id from being handed to a new row. It does
NOT replace historical snapshots: future brewing/sensory records must still store
the descriptor/coffee values they used instead of relying on an id alone.
"""

import pytest
from sqlalchemy import text

from tests.helpers import make_coffee, make_roaster

R, C = "/api/v1/roasters", "/api/v1/coffees"
TABLES = ["roaster", "coffee", "coffee_tasting_note"]


def _notes(api, coffee_id):
    return api.get(f"{C}/{coffee_id}").json()["tasting_notes"]


def test_deleted_highest_roaster_id_is_not_reused(api):
    make_roaster(api, "A")
    b = make_roaster(api, "B")
    assert api.delete(f"{R}/{b['id']}").status_code == 204
    c = make_roaster(api, "C")
    assert c["id"] > b["id"]


def test_deleted_highest_coffee_id_is_not_reused(api):
    make_coffee(api, "A")
    b = make_coffee(api, "B")
    assert api.delete(f"{C}/{b['id']}").status_code == 204
    c = make_coffee(api, "C")
    assert c["id"] > b["id"]


def test_deleted_highest_tasting_note_id_is_not_reused(api):
    coffee = make_coffee(api, tasting_notes=["a", "b"])
    ids = {n["note"]: n["id"] for n in coffee["tasting_notes"]}
    api.patch(f"{C}/{coffee['id']}", json={"tasting_notes": ["a"]})
    after = api.patch(f"{C}/{coffee['id']}", json={"tasting_notes": ["a", "c"]}).json()
    by_note = {n["note"]: n["id"] for n in after["tasting_notes"]}
    assert by_note["a"] == ids["a"]
    assert by_note["c"] > ids["b"]


def test_replaced_notes_in_one_patch_get_fresh_ids(api):
    """a(1) b(2) c(3) d(4) -> [b, x]: b keeps its id, x must not take c's old id."""
    coffee = make_coffee(api, tasting_notes=["a", "b", "c", "d"])
    old = {n["note"]: n["id"] for n in coffee["tasting_notes"]}
    new = api.patch(f"{C}/{coffee['id']}", json={"tasting_notes": ["b", "x"]}).json()
    by_note = {n["note"]: n["id"] for n in new["tasting_notes"]}
    assert by_note["b"] == old["b"]
    assert by_note["x"] > max(old.values())


def test_all_notes_removed_then_readded_get_new_ids(api):
    coffee = make_coffee(api, tasting_notes=["a", "b"])
    old_ids = {n["id"] for n in coffee["tasting_notes"]}
    api.patch(f"{C}/{coffee['id']}", json={"tasting_notes": []})
    again = api.patch(f"{C}/{coffee['id']}", json={"tasting_notes": ["a", "b"]}).json()
    assert not ({n["id"] for n in again["tasting_notes"]} & old_ids)


def test_reorder_and_normalization_keep_stable_ids(api):
    coffee = make_coffee(api, tasting_notes=["Jasmine", "Peach", "Berry"])
    ids = {n["note"].casefold(): n["id"] for n in coffee["tasting_notes"]}
    new = api.patch(
        f"{C}/{coffee['id']}", json={"tasting_notes": ["  berry ", "JASMINE", "peach"]}
    ).json()
    assert {n["note"].casefold(): n["id"] for n in new["tasting_notes"]} == ids
    assert [n["position"] for n in new["tasting_notes"]] == [0, 1, 2]


@pytest.mark.sqlite_only("sqlite_autoincrement; PostgreSQL identity sequences: tests/test_pg_parity.py")
@pytest.mark.parametrize("table", TABLES)
def test_sqlite_never_reuses_highest_id_at_db_level(migrated_db, table):
    """Direct SQL, independent of the API: delete the highest id, insert again."""
    now = "2025-01-01 00:00:00"
    with migrated_db.begin() as c:
        for i in (1, 2):
            c.execute(
                text(
                    "INSERT INTO roaster (workspace_id, public_id, name,is_favorite,created_at,updated_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), 'r',0,:n,:n)"
                ),
                {"n": now},
            )
            c.execute(
                text(
                    "INSERT INTO coffee (workspace_id, public_id, name,is_blend,is_favorite,created_at,updated_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), 'c',0,0,:n,:n)"
                ),
                {"n": now},
            )
            c.execute(
                text("INSERT INTO coffee_tasting_note (workspace_id, coffee_id,note,position) VALUES (1, 1,'n',:p)"),
                {"p": i},
            )
        c.execute(text(f"DELETE FROM {table} WHERE id = 2"))
    with migrated_db.begin() as c:
        if table == "roaster":
            c.execute(text("INSERT INTO roaster (workspace_id, public_id, name,is_favorite,created_at,updated_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), 'r',0,:n,:n)"), {"n": now})
        elif table == "coffee":
            c.execute(text("INSERT INTO coffee (workspace_id, public_id, name,is_blend,is_favorite,created_at,updated_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), 'c',0,0,:n,:n)"), {"n": now})
        else:
            c.execute(text("INSERT INTO coffee_tasting_note (workspace_id, coffee_id,note,position) VALUES (1, 1,'n',9)"))
        new_id = c.execute(text(f"SELECT MAX(id) FROM {table}")).scalar()
    assert new_id == 3
