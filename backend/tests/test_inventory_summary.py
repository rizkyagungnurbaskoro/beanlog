"""Overview aggregates (GET /inventory/summary) and bag coffee context."""

from tests.helpers import make_coffee, make_roaster
from tests.inv_helpers import G250, bag_id_of, consume, mk_bag, post
from tests.test_photos import png, upload

S = "/api/v1/inventory/summary"


def test_empty_summary(api):
    body = api.get(S).json()
    assert body["active_bag_count"] == 0 and body["remaining_weight_mg"] == 0
    assert body["low_stock"] == [] and body["resting"] == []


def test_summary_aggregates_active_bags_only(api, clock):
    rested = make_coffee(api, default_rest_days=7)
    resting = make_coffee(api, default_rest_days=30)
    unknown = make_coffee(api)
    low = mk_bag(api, rested["id"], roast_date="2025-06-01")  # 14 days: rest reached
    consume(api, bag_id_of(low), G250 - 50_000)  # 50 g left of 250 g = 20 %: low stock
    r = mk_bag(api, resting["id"], roast_date="2025-06-10")  # ready 2025-07-10
    mk_bag(api, unknown["id"])  # no roast date: unknown freshness
    finished = mk_bag(api, unknown["id"])
    assert post(api, f"/api/v1/bags/{bag_id_of(finished)}/finish", {"disposition": "consumed"}).status_code == 200

    body = api.get(S).json()
    assert body["active_bag_count"] == 3
    assert body["remaining_weight_mg"] == 50_000 + 2 * G250
    assert body["coffees_in_stock"] == 3
    assert (body["resting_bag_count"], body["ready_bag_count"], body["unknown_freshness_count"]) == (1, 1, 1)
    assert [b["id"] for b in body["low_stock"]] == [bag_id_of(low)] and body["low_stock_bag_count"] == 1
    assert [b["id"] for b in body["resting"]] == [bag_id_of(r)]
    assert body["resting"][0]["freshness"]["ready_from"] == "2025-07-10"


def test_bag_coffee_carries_roaster_name_and_photo(api):
    roaster = make_roaster(api, "Fictional Roasters")
    coffee = make_coffee(api, roaster_id=roaster["id"])
    photo = upload(api, coffee["id"], png()).json()
    bag = mk_bag(api, coffee["id"])["bag"]
    assert bag["coffee"]["roaster_name"] == "Fictional Roasters"
    assert bag["coffee"]["primary_photo_id"] == photo["id"]
    listed = api.get("/api/v1/bags").json()["items"][0]["coffee"]
    assert listed["roaster_name"] == "Fictional Roasters" and listed["primary_photo_id"] == photo["id"]


def test_coffee_facets_are_distinct_case_insensitive(api):
    make_coffee(api, country="Ethiopia", process="Washed", variety="Heirloom")
    make_coffee(api, country="ethiopia", process="Natural")
    make_coffee(api, country="Colombia", roast_level="Light")
    body = api.get("/api/v1/coffees/facets").json()
    assert body["countries"] == ["Colombia", "Ethiopia"]
    assert body["processes"] == ["Natural", "Washed"]
    assert body["roast_levels"] == ["Light"] and body["varieties"] == ["Heirloom"]
    assert api.get("/api/v1/coffees/1").status_code == 200  # id route unaffected
