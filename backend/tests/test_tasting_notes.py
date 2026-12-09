"""Tasting-note reconciliation: stable ids, ordering, atomicity."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.ownership import bind_workspace

from app.library import service
from app.library.schemas import CoffeeCreate, CoffeeUpdate
from tests.helpers import make_coffee

C = "/api/v1/coffees"


def patch(api, cid, **body):
    return api.patch(f"{C}/{cid}", json=body)


def db_notes(engine, coffee_id):
    with engine.connect() as c:
        rows = c.execute(
            text("SELECT id, note, position FROM coffee_tasting_note WHERE coffee_id=:i ORDER BY position"),
            {"i": coffee_id},
        ).all()
    return [tuple(r) for r in rows]


def api_notes(resp):
    return [(n["id"], n["note"], n["position"]) for n in resp.json()["tasting_notes"]]


def coffee_row(engine, coffee_id):
    with engine.connect() as c:
        return tuple(c.execute(text("SELECT * FROM coffee WHERE id=:i"), {"i": coffee_id}).one())


def test_reorder_keeps_ids(api, migrated_db):
    c = make_coffee(api, tasting_notes=["A", "B", "C"])
    ids = {n["note"]: n["id"] for n in c["tasting_notes"]}
    r = patch(api, c["id"], tasting_notes=["C", "A", "B"])
    assert api_notes(r) == [(ids["C"], "C", 0), (ids["A"], "A", 1), (ids["B"], "B", 2)]
    assert db_notes(migrated_db, c["id"]) == api_notes(r)


def test_swap_two_positions(api, migrated_db):
    c = make_coffee(api, tasting_notes=["A", "B"])
    ids = {n["note"]: n["id"] for n in c["tasting_notes"]}
    r = patch(api, c["id"], tasting_notes=["B", "A"])
    assert r.status_code == 200
    assert api_notes(r) == [(ids["B"], "B", 0), (ids["A"], "A", 1)]


def test_add_and_remove_in_one_request(api, migrated_db):
    c = make_coffee(api, tasting_notes=["A", "B", "C"])
    ids = {n["note"]: n["id"] for n in c["tasting_notes"]}
    r = patch(api, c["id"], tasting_notes=["D", "C", "E", "A"])
    got = api_notes(r)
    assert [(n, p) for _, n, p in got] == [("D", 0), ("C", 1), ("E", 2), ("A", 3)]
    by_note = {n: i for i, n, _ in got}
    assert by_note["A"] == ids["A"] and by_note["C"] == ids["C"]
    assert ids["B"] not in by_note.values()
    assert db_notes(migrated_db, c["id"]) == got


def test_case_and_whitespace_normalization_keeps_id_takes_new_spelling(api):
    c = make_coffee(api, tasting_notes=["Jasmine"])
    nid = c["tasting_notes"][0]["id"]
    r = patch(api, c["id"], tasting_notes=["  jasmine "])
    assert api_notes(r) == [(nid, "jasmine", 0)]
    r = patch(api, c["id"], tasting_notes=["JASMINE"])
    assert api_notes(r) == [(nid, "JASMINE", 0)]
    r = patch(api, c["id"], tasting_notes=["Dark   Chocolate"])
    assert [n for _, n, _ in api_notes(r)] == ["Dark Chocolate"]


def test_stable_ids_across_several_patches(api):
    c = make_coffee(api, tasting_notes=["A", "B", "C"])
    ids = {n["note"]: n["id"] for n in c["tasting_notes"]}
    patch(api, c["id"], country="Peru")
    patch(api, c["id"], tasting_notes=["A", "B", "C"])
    patch(api, c["id"], tasting_notes=["B", "C"])
    r = patch(api, c["id"], tasting_notes=["B", "X", "C"])
    got = {n: i for i, n, _ in api_notes(r)}
    assert got["B"] == ids["B"] and got["C"] == ids["C"] and "A" not in got
    r = api.get(f"{C}/{c['id']}")
    assert {n: i for i, n, _ in api_notes(r)}["B"] == ids["B"]


def test_empty_list_removes_all(api, migrated_db):
    c = make_coffee(api, tasting_notes=["A", "B"])
    r = patch(api, c["id"], tasting_notes=[])
    assert r.json()["tasting_notes"] == [] and db_notes(migrated_db, c["id"]) == []
    assert make_coffee(api, tasting_notes=["", " "])["tasting_notes"] == []


def test_omitted_or_null_leaves_unchanged(api):
    c = make_coffee(api, tasting_notes=["A", "B"])
    before = api_notes(api.get(f"{C}/{c['id']}"))
    assert api_notes(patch(api, c["id"], country="X")) == before
    assert api_notes(patch(api, c["id"], tasting_notes=None)) == before


def test_duplicates_in_request_collapse(api):
    c = make_coffee(api, tasting_notes=["Berry", "berry ", "BERRY", "Plum"])
    assert [(n, p) for _, n, p in api_notes_from(c)] == [("Berry", 0), ("Plum", 1)]
    r = patch(api, c["id"], tasting_notes=["plum", "Plum", "fig", "FIG"])
    assert [(n, p) for _, n, p in api_notes(r)] == [("plum", 0), ("fig", 1)]


def api_notes_from(body):
    return [(n["id"], n["note"], n["position"]) for n in body["tasting_notes"]]


def test_positions_contiguous_after_many_edits(api, migrated_db):
    c = make_coffee(api, tasting_notes=list("abcde"))
    for seq in (["e", "c"], ["z", "e", "y", "c", "x"], ["x"], ["q", "x", "r"]):
        r = patch(api, c["id"], tasting_notes=seq)
        assert [p for _, _, p in api_notes(r)] == list(range(len(seq)))
        assert [n for _, n, _ in db_notes(migrated_db, c["id"])] == seq


def test_other_coffees_notes_untouched(api, migrated_db):
    a = make_coffee(api, tasting_notes=["A", "B"])
    b = make_coffee(api, tasting_notes=["A", "B"])
    patch(api, a["id"], tasting_notes=["B"])
    assert db_notes(migrated_db, b["id"]) == api_notes_from(b)


# --- atomicity ---------------------------------------------------------------


def _failing_reconcile(delete_first: bool):
    def boom(db, coffee, incoming):
        if delete_first and coffee.tasting_notes:
            coffee.tasting_notes.remove(coffee.tasting_notes[0])
            db.flush()  # a note deletion is now pending inside the transaction
        raise RuntimeError("boom mid-reconciliation")

    return boom


def test_failure_mid_reconciliation_changes_nothing_via_api(api_no_raise, migrated_db, monkeypatch, clock):
    api = api_no_raise
    c = make_coffee(api, country="Peru", tasting_notes=["A", "B", "C"])
    before_row = coffee_row(migrated_db, c["id"])
    before_notes = db_notes(migrated_db, c["id"])
    clock.tick(hours=1)
    with monkeypatch.context() as m:
        m.setattr(service, "_reconcile_notes", _failing_reconcile(True))
        r = patch(api, c["id"], country="Chile", name="Changed", tasting_notes=["B"])
    assert r.status_code == 500
    assert coffee_row(migrated_db, c["id"]) == before_row
    assert db_notes(migrated_db, c["id"]) == before_notes
    # app still works and sees the original data
    after = api.get(f"{C}/{c['id']}").json()
    assert after["country"] == "Peru" and api_notes_from(after) == before_notes
    assert patch(api, c["id"], country="Chile").status_code == 200


def test_failure_mid_reconciliation_session_stays_usable(migrated_db, monkeypatch):
    with Session(migrated_db) as s:
        bind_workspace(s, 1)
        coffee, _ = service.create_coffee(s, CoffeeCreate(name="X", country="Peru", tasting_notes=["A", "B"]))
        cid = coffee.id
        before = db_notes(migrated_db, cid)
        monkeypatch.setattr(service, "_reconcile_notes", _failing_reconcile(True))
        with pytest.raises(RuntimeError):
            service.update_coffee(s, cid, CoffeeUpdate(country="Chile", tasting_notes=["B"]))
        monkeypatch.undo()
        # same session, still usable, nothing leaked
        assert db_notes(migrated_db, cid) == before
        fresh = service.get_coffee(s, cid)
        assert fresh.country == "Peru" and [n.note for n in fresh.tasting_notes] == ["A", "B"]
        service.update_coffee(s, cid, CoffeeUpdate(tasting_notes=["B", "A"]))
        assert [n for _, n, _ in db_notes(migrated_db, cid)] == ["B", "A"]


def test_failure_on_create_leaves_no_coffee(api_no_raise, migrated_db, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(service, "_reconcile_notes", _failing_reconcile(False))
        r = api_no_raise.post(C, json={"name": "Ghost", "tasting_notes": ["A"]})
    assert r.status_code == 500
    with migrated_db.connect() as c:
        assert c.execute(text("SELECT count(*) FROM coffee")).scalar() == 0
        assert c.execute(text("SELECT count(*) FROM coffee_tasting_note")).scalar() == 0
    assert api_no_raise.post(C, json={"name": "Real", "tasting_notes": ["A"]}).status_code == 201


@pytest.mark.parametrize(
    "marker", ["FOREIGN KEY constraint failed", "UNIQUE constraint failed: coffee_tasting_note.position"]
)
def test_failed_commit_fk_unique_becomes_409_and_rolls_back(api_no_raise, migrated_db, monkeypatch, marker):
    api = api_no_raise
    c = make_coffee(api, country="Peru", tasting_notes=["A", "B"])
    before = (coffee_row(migrated_db, c["id"]), db_notes(migrated_db, c["id"]))

    def failing_commit(self):
        raise IntegrityError("INSERT secret_sql", {"p": 1}, Exception(marker))

    with monkeypatch.context() as m:
        m.setattr(Session, "commit", failing_commit)
        r = patch(api, c["id"], country="Chile", tasting_notes=["B", "Z"])
    assert r.status_code == 409
    assert r.json() == {"code": "integrity_conflict", "detail": "The change conflicts with existing data."}
    assert "secret_sql" not in r.text
    assert (coffee_row(migrated_db, c["id"]), db_notes(migrated_db, c["id"])) == before


def test_failed_commit_on_archive_is_409_and_unchanged(api_no_raise, migrated_db, monkeypatch):
    c = make_coffee(api_no_raise)

    def failing_commit(self):
        raise IntegrityError("x", {}, Exception("FOREIGN KEY constraint failed"))

    with monkeypatch.context() as m:
        m.setattr(Session, "commit", failing_commit)
        r = api_no_raise.post(f"{C}/{c['id']}/archive")
    assert r.status_code == 409
    assert api_no_raise.get(f"{C}/{c['id']}").json()["archived_at"] is None


def test_check_integrity_error_is_not_409(api_no_raise, migrated_db, monkeypatch):
    api = api_no_raise
    c = make_coffee(api, country="Peru")
    before = coffee_row(migrated_db, c["id"])

    def failing_commit(self):
        raise IntegrityError("UPDATE leak_table SET", {}, Exception("CHECK constraint failed: ck_coffee_x"))

    with monkeypatch.context() as m:
        m.setattr(Session, "commit", failing_commit)
        r = patch(api, c["id"], country="Chile")
    assert r.status_code == 500
    assert "integrity_conflict" not in r.text
    for leak in ("CHECK", "leak_table", "sqlite", "Traceback", "ck_coffee_x"):
        assert leak not in r.text
    assert coffee_row(migrated_db, c["id"]) == before
