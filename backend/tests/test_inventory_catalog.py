"""Catalog (coffee/roaster) interplay with bags: delete rules, inventory fields, filters, wishlist."""

import pytest
from fastapi.testclient import TestClient

from tests.helpers import make_coffee, make_roaster
from tests.inv_helpers import B, C, G250, cancel, consume, counts, finish, get_bag, mk_bag, post

R = "/api/v1/roasters"


def coffee(api, cid):
    r = api.get(f"{C}/{cid}")
    assert r.status_code == 200
    return r.json()


# --- delete ------------------------------------------------------------------------------


@pytest.mark.parametrize("state", ["active", "finished", "cancelled"])
def test_delete_coffee_blocked_by_any_bag(api, state, migrated_db):
    cid = make_coffee(api)["id"]
    b = mk_bag(api, cid)["bag"]["id"]
    if state == "finished":
        finish(api, b, disposition="consumed")
    elif state == "cancelled":
        cancel(api, b)
    before = counts(migrated_db)
    r = api.delete(f"{C}/{cid}")
    assert r.status_code == 409 and r.json()["code"] == "coffee_has_bags"
    assert coffee(api, cid)["id"] == cid and counts(migrated_db) == before
    assert get_bag(api, b)["status"] == state


def test_delete_coffee_without_bags_and_other_coffees_unaffected(api):
    a, b = make_coffee(api)["id"], make_coffee(api)["id"]
    mk_bag(api, b)
    assert api.delete(f"{C}/{a}").status_code == 204
    assert api.get(f"{C}/{a}").status_code == 404
    assert api.delete(f"{C}/{b}").status_code == 409
    assert api.delete(f"{C}/999").status_code == 404


def test_roaster_delete_still_blocked_by_coffees(api):
    r = make_roaster(api)["id"]
    cid = make_coffee(api, roaster_id=r)["id"]
    mk_bag(api, cid)
    resp = api.delete(f"{R}/{r}")
    assert resp.status_code == 409
    other = make_roaster(api, "Other")["id"]
    assert api.delete(f"{R}/{other}").status_code == 204


# --- archive / restore ------------------------------------------------------------------------


def test_archive_restore_independent_of_bag_lifecycle(api):
    cid = make_coffee(api)["id"]
    b = mk_bag(api, cid)["bag"]["id"]
    assert finish(api, b, disposition="consumed").status_code == 200
    assert coffee(api, cid)["is_archived"] is False  # finishing a bag never archives
    assert api.post(f"{C}/{cid}/archive").json()["is_archived"] is True
    bag = get_bag(api, b)
    assert bag["status"] == "finished" and bag["coffee"]["is_archived"] is True
    assert api.post(f"{C}/{cid}/restore").json()["is_archived"] is False
    assert get_bag(api, b)["status"] == "finished"


def test_archived_coffee_with_bags_readable_and_editable(api):
    cid = make_coffee(api)["id"]
    b = mk_bag(api, cid)["bag"]["id"]
    api.post(f"{C}/{cid}/archive")
    got = coffee(api, cid)
    assert got["is_archived"] and got["active_bag_count"] == 1 and got["remaining_weight_mg"] == G250
    assert api.patch(f"{C}/{cid}", json={"personal_notes": "still editable"}).status_code == 200
    assert api.patch(f"{B}/{b}", json={"notes": "bag editable"}).status_code == 200
    assert [x["id"] for x in api.get(B).json()["items"]] == [b]
    assert [x["id"] for x in api.get(f"{C}/{cid}/bags").json()["items"]] == [b]
    assert api.get(C, params={"status": "archived"}).json()["items"][0]["active_bag_count"] == 1


# --- additive fields ------------------------------------------------------------------------------


def test_new_coffee_has_zero_inventory_fields(api):
    c = make_coffee(api)
    assert c["active_bag_count"] == 0 and c["remaining_weight_mg"] == 0
    assert coffee(api, c["id"])["active_bag_count"] == 0


def test_active_bag_count_and_remaining_semantics(api):
    cid = make_coffee(api)["id"]
    a = mk_bag(api, cid, weight=300_000)["bag"]["id"]
    zero = mk_bag(api, cid, weight=100_000)["bag"]["id"]
    consume(api, zero, 100_000)  # zero stock but lifecycle-active: counts
    fin = mk_bag(api, cid, weight=500_000)["bag"]["id"]
    finish(api, fin, disposition="consumed")
    can = mk_bag(api, cid, weight=700_000)["bag"]["id"]
    cancel(api, can)
    consume(api, a, 50_000)
    c = coffee(api, cid)
    assert c["active_bag_count"] == 2 and c["remaining_weight_mg"] == 250_000
    listed = next(x for x in api.get(C).json()["items"] if x["id"] == cid)
    assert (listed["active_bag_count"], listed["remaining_weight_mg"]) == (2, 250_000)
    finish(api, zero)
    assert coffee(api, cid)["active_bag_count"] == 1
    assert api.post(f"{B}/{fin}/reopen", json={}, headers={"Idempotency-Key": "reopen-key-0001"}).status_code == 200
    assert coffee(api, cid)["active_bag_count"] == 2  # reopened bag (zero stock) is active again


def test_inventory_fields_present_in_write_responses(api):
    cid = make_coffee(api)["id"]
    mk_bag(api, cid)
    r = api.patch(f"{C}/{cid}", json={"personal_notes": "x"})
    assert r.json()["active_bag_count"] == 1 and r.json()["remaining_weight_mg"] == G250


# --- in_stock filter -----------------------------------------------------------------------------------


def _names(r):
    assert r.status_code == 200, r.text
    return [c["name"] for c in r.json()["items"]]


@pytest.fixture
def stocked(api):
    """Coffees: Alpha (stock), Bravo (zero-stock active bag), Charlie (no bags),
    Delta (finished only), Echo (cancelled only), Foxtrot (many bags, one empty)."""
    r1, r2 = make_roaster(api, "R1")["id"], make_roaster(api, "R2")["id"]
    ids = {}
    for name, rid in [("Alpha", r1), ("Bravo", r1), ("Charlie", r2), ("Delta", r2), ("Echo", r1),
                      ("Foxtrot", r2)]:
        ids[name] = make_coffee(api, name, roaster_id=rid)["id"]
    mk_bag(api, ids["Alpha"])
    z = mk_bag(api, ids["Bravo"], weight=1_000)["bag"]["id"]
    consume(api, z, 1_000)
    finish(api, mk_bag(api, ids["Delta"])["bag"]["id"], disposition="consumed")
    cancel(api, mk_bag(api, ids["Echo"])["bag"]["id"])
    for _ in range(4):
        mk_bag(api, ids["Foxtrot"])
    e = mk_bag(api, ids["Foxtrot"], weight=1_000)["bag"]["id"]
    consume(api, e, 1_000)
    return ids, r1, r2


def test_in_stock_true_false(api, stocked):
    assert _names(api.get(C, params={"in_stock": "true"})) == ["Alpha", "Foxtrot"]
    assert _names(api.get(C, params={"in_stock": "false"})) == ["Bravo", "Charlie", "Delta", "Echo"]
    assert api.get(C, params={"in_stock": "true"}).json()["total"] == 2
    assert api.get(C).json()["total"] == 6
    assert api.get(C, params={"in_stock": "maybe"}).status_code == 422


def test_in_stock_combined_filters_sort_and_pagination(api, stocked):
    ids, r1, r2 = stocked
    assert _names(api.get(C, params={"in_stock": "true", "roaster_id": r2})) == ["Foxtrot"]
    assert _names(api.get(C, params={"in_stock": "false", "roaster_id": r1})) == ["Bravo", "Echo"]
    assert _names(api.get(C, params={"in_stock": "false", "q": "ravo"})) == ["Bravo"]
    assert _names(api.get(C, params={"in_stock": "true", "q": "ravo"})) == []
    assert _names(api.get(C, params={"in_stock": "false", "sort": "-name"})) == ["Echo", "Delta", "Charlie", "Bravo"]
    page = api.get(C, params={"in_stock": "false", "limit": 2, "offset": 1})
    assert _names(page) == ["Charlie", "Delta"] and page.json()["total"] == 4
    assert _names(api.get(C, params={"in_stock": "true", "offset": 5})) == []
    # status interplay
    api.post(f"{C}/{ids['Alpha']}/archive")
    assert _names(api.get(C, params={"in_stock": "true"})) == ["Foxtrot"]
    assert _names(api.get(C, params={"in_stock": "true", "status": "all"})) == ["Alpha", "Foxtrot"]


def test_in_stock_no_duplicates_for_many_bags(api):
    cid = make_coffee(api, "Many")["id"]
    for _ in range(8):
        mk_bag(api, cid)
    r = api.get(C, params={"in_stock": "true"})
    assert [c["name"] for c in r.json()["items"]] == ["Many"] and r.json()["total"] == 1
    c = r.json()["items"][0]
    assert c["active_bag_count"] == 8 and c["remaining_weight_mg"] == 8 * G250


def test_stock_follows_bag_changes(api):
    cid = make_coffee(api, "Flip")["id"]
    b = mk_bag(api, cid, weight=1_000)["bag"]["id"]
    assert _names(api.get(C, params={"in_stock": "true"})) == ["Flip"]
    consume(api, b, 1_000)
    assert _names(api.get(C, params={"in_stock": "true"})) == []
    assert _names(api.get(C, params={"in_stock": "false"})) == ["Flip"]


# --- statement counts --------------------------------------------------------------------------------------


def _count(engine, fn):
    from sqlalchemy import event

    stmts = []

    def before(conn, cursor, statement, params, context, executemany):
        stmts.append(statement)

    event.listen(engine, "before_cursor_execute", before)
    try:
        fn()
    finally:
        event.remove(engine, "before_cursor_execute", before)
    return len(stmts)


def test_coffee_list_statement_count_constant(api, migrated_db):
    def add(n):
        for _ in range(n):
            cid = make_coffee(api)["id"]
            mk_bag(api, cid)
            mk_bag(api, cid)

    add(3)
    queries = [{}, {"in_stock": "true"}, {"in_stock": "false", "sort": "-name"}]
    small = [_count(migrated_db, lambda q=q: api.get(C, params={**q, "limit": 200})) for q in queries]
    add(9)
    assert api.get(C, params={"limit": 200}).json()["total"] == 12
    large = [_count(migrated_db, lambda q=q: api.get(C, params={**q, "limit": 200})) for q in queries]
    assert small == large


# --- purchased weight ----------------------------------------------------------------------


def listed(api, cid):
    r = api.get(C, params={"limit": 100})
    assert r.status_code == 200
    return next(c for c in r.json()["items"] if c["id"] == cid)


def purchased(api, cid):
    """The value from the single-coffee endpoint, checked against the list endpoint."""
    value = coffee(api, cid)["purchased_weight_mg"]
    assert listed(api, cid)["purchased_weight_mg"] == value
    return value


def test_purchased_weight_without_bags_is_zero(api):
    assert purchased(api, make_coffee(api)["id"]) == 0


def test_purchased_weight_counts_a_bag_once_despite_many_events(api):
    cid = make_coffee(api)["id"]
    b = mk_bag(api, cid)["bag"]["id"]
    consume(api, b, 10_000)
    consume(api, b, 15_000)
    assert purchased(api, cid) == G250
    assert coffee(api, cid)["remaining_weight_mg"] == G250 - 25_000


def test_purchased_weight_sums_active_bags_only(api):
    cid = make_coffee(api)["id"]
    first = mk_bag(api, cid)["bag"]["id"]
    mk_bag(api, cid, weight=100_000)
    consume(api, first, 10_000)
    assert purchased(api, cid) == G250 + 100_000

    done = mk_bag(api, cid, weight=200_000)["bag"]["id"]
    assert finish(api, done, disposition="consumed").status_code == 200
    mistake = mk_bag(api, cid, weight=300_000)["bag"]["id"]
    assert cancel(api, mistake).status_code == 200
    assert purchased(api, cid) == G250 + 100_000
    c = coffee(api, cid)
    assert c["active_bag_count"] == 2 and c["remaining_weight_mg"] == G250 + 90_000


# --- wishlist -------------------------------------------------------------------------------------------------


def wishlisted(api, note="try me"):
    c = make_coffee(api, is_wishlisted=True, wishlist_note=note)
    assert c["is_wishlisted"]
    return c["id"]


def test_purchase_without_clear_keeps_wishlist(api):
    cid = wishlisted(api)
    res = mk_bag(api, cid)
    assert res["wishlist_cleared"] is False
    c = coffee(api, cid)
    assert c["is_wishlisted"] and c["wishlist_note"] == "try me" and c["wishlisted_at"] is not None


def test_clear_wishlist_on_purchase(api, clock):
    cid = wishlisted(api)
    before = coffee(api, cid)
    clock.tick(hours=2)
    res = mk_bag(api, cid, clear_wishlist=True)
    assert res["wishlist_cleared"] is True
    c = coffee(api, cid)
    assert c["is_wishlisted"] is False and c["wishlisted_at"] is None and c["wishlist_note"] is None
    assert c["updated_at"] != before["updated_at"] and c["active_bag_count"] == 1


def test_clear_wishlist_on_non_wishlisted_coffee(api):
    cid = make_coffee(api)["id"]
    before = coffee(api, cid)
    res = mk_bag(api, cid, clear_wishlist=True)
    assert res["wishlist_cleared"] is False
    after = coffee(api, cid)
    assert after["updated_at"] == before["updated_at"] and after["is_wishlisted"] is False


def test_clear_wishlist_must_be_boolean(api):
    cid = wishlisted(api)
    assert post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": 5, "clear_wishlist": "yes"}).status_code == 422
    assert post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": 5, "clear_wishlist": 1}).status_code == 422
    assert coffee(api, cid)["is_wishlisted"]


def test_wishlist_clear_rolls_back_with_failed_purchase(api_no_raise, monkeypatch, migrated_db):
    from app.inventory import service

    api = api_no_raise
    cid = wishlisted(api)
    before = coffee(api, cid)

    def boom(*a, **k):
        raise RuntimeError("fail after the wishlist was cleared")

    monkeypatch.setattr(service, "_operation_result", boom)  # runs after the clear flush
    r = post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": G250, "clear_wishlist": True})
    assert r.status_code == 500
    monkeypatch.undo()
    after = coffee(api, cid)
    assert after["is_wishlisted"] and after["wishlist_note"] == "try me"
    assert after["wishlisted_at"] == before["wishlisted_at"] and after["updated_at"] == before["updated_at"]
    assert counts(migrated_db) == {"coffee_bag": 0, "inventory_event": 0, "idempotency_key": 0}


def test_wishlist_replay_does_not_clear_again(api):
    cid = wishlisted(api)
    first = post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": 5, "clear_wishlist": True}, key="wish-key-0001")
    api.patch(f"{C}/{cid}", json={"is_wishlisted": True, "wishlist_note": "again"})
    again = post(api, f"{C}/{cid}/bags", {"purchased_weight_mg": 5, "clear_wishlist": True}, key="wish-key-0001")
    assert again.content == first.content
    assert coffee(api, cid)["is_wishlisted"] is True  # replay performed no second clear


# --- smoke ------------------------------------------------------------------------------------------------------


def test_existing_catalog_endpoints_unchanged_smoke(api):
    r = make_roaster(api, "Smoke")
    assert api.get(f"{R}/{r['id']}").json()["name"] == "Smoke"
    c = api.post(C, json={"name": "Smoke Coffee", "roaster_id": r["id"], "tasting_notes": ["Plum"]}).json()
    assert [n["note"] for n in c["tasting_notes"]] == ["Plum"]
    assert api.patch(f"{C}/{c['id']}", json={"enjoyment_rating": 8}).json()["enjoyment_rating"] == 8
    listing = api.get(C, params={"q": "Smoke"}).json()
    assert listing["total"] == 1 and listing["items"][0]["tasting_notes"][0]["note"] == "Plum"
    assert api.delete(f"{C}/{c['id']}").status_code == 204
    assert api.delete(f"{R}/{r['id']}").status_code == 204
    assert api.get("/api/v1/roasters").json()["total"] == 0
