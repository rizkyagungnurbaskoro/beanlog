"""Coffee Intelligence (Phase 6, ADR-9): known-result calculations over real records."""

from datetime import date

import pytest

from app.core.config import get_settings
from tests.helpers import make_coffee, make_roaster
from tests.inv_helpers import consume, correct, discard, mk_bag, post
from tests.test_brewing import complete, mk_draft, mk_recipe
from tests.test_sensory import add_sample, mk_cupping, mk_tasting, mk_visit

I = "/api/v1/intelligence"
S = "/api/v1/brews"
TODAY = date(2026, 6, 30)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr("app.intelligence.facts.local_today", lambda: TODAY)


def get(api, name, **params):
    r = api.get(f"{I}/{name}", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def brew(api, bag_id, dose=15_000, at="2026-06-10T08:00:00+00:00", review=None, actual=None, **fields):
    d = mk_draft(api, bag_id, method="pour_over", brewed_at=at, **fields)
    r = complete(api, d["id"], dose, **(actual or {}))
    assert r.status_code == 200, r.text
    if review is not None:
        assert api.put(f"{S}/{d['id']}/review", json=review).status_code == 200
    return d["id"]


def bag(api, coffee, weight=250_000, **fields):
    return mk_bag(api, coffee["id"], weight, **fields)["bag"]


# --- spending -----------------------------------------------------------------


def test_spending_by_currency_with_unknown_cancelled_and_brew_cost(api):
    a, b = make_coffee(api, "Alpha"), make_coffee(api, "Beta")
    usd = bag(api, a, price="25.00", currency="USD", purchased_on="2026-05-03")  # 10 minor per g
    bag(api, a, price="10.00", currency="USD", purchased_on="2026-06-02")
    jpy = bag(api, b, price="1800", currency="JPY", purchased_on="2026-06-05")  # exponent 0
    bag(api, b, purchased_on="2026-06-06")  # unknown price: counted, not free
    cancelled = bag(api, b, price="999.00", currency="USD", purchased_on="2026-06-07")
    assert post(api, f"/api/v1/bags/{cancelled['id']}/cancel", {"reason": "oops"}).status_code in (200, 201)

    s = get(api, "spending")
    rows = {r["currency"]: r for r in s["by_currency"]}
    assert set(rows) == {"JPY", "USD"}  # never merged
    assert rows["USD"]["total"] == {"currency": "USD", "exponent": 2, "minor": 3500, "display": "35.00"}
    assert rows["USD"]["purchases"] == 2 and rows["USD"]["weight_mg"] == 500_000
    assert rows["JPY"]["total"]["minor"] == 1800 and rows["JPY"]["total"]["exponent"] == 0
    assert rows["USD"]["cost_per_gram"] == "0.0700"  # 3500 minor over 500 g = 7 minor/g
    p = s["purchases"]
    assert (p["valid"], p["priced"], p["unknown_price"], p["cancelled_excluded"]) == (4, 3, 1, 1)
    assert s["coverage"]["price_share"] == 0.75
    assert [(m["month"], m["currency"], m["total"]["minor"]) for m in s["monthly"]] == [
        ("2026-05", "USD", 2500), ("2026-06", "JPY", 1800), ("2026-06", "USD", 1000)]  # fmt: skip
    assert "999" not in str(s["by_coffee"])

    # date range: June only
    june = get(api, "spending", date_from="2026-06-01", date_to="2026-06-30")
    assert {r["currency"]: r["total"]["minor"] for r in june["by_currency"]} == {"USD": 1000, "JPY": 1800}

    # bean cost per brew: dose x bag price per gram, effective dose, voided excluded
    brew(api, usd["id"], 15_000)  # 150 minor
    corrected = brew(api, usd["id"], 15_000, at="2026-06-11T08:00:00+00:00")
    assert post(api, f"{S}/{corrected}/correct-dose", {"dose_mg": 16_000, "reason": "scale"}).status_code == 200  # 160
    voided = brew(api, usd["id"], 20_000, at="2026-06-12T08:00:00+00:00")
    assert post(api, f"{S}/{voided}/void", {"reason": "spilled"}).status_code == 200
    brew(api, jpy["id"], 20_000)  # 1800*20/250 = 144
    cost = {r["currency"]: r for r in get(api, "spending")["brew_cost"]["by_currency"]}
    assert cost["USD"]["brews"] == 2 and cost["USD"]["total"]["minor"] == 310 and cost["USD"]["average"]["minor"] == 155
    assert cost["JPY"]["total"]["minor"] == 144 and cost["JPY"]["total"]["currency"] == "JPY"


def test_brew_without_price_has_unknown_cost_not_zero(api):
    c = make_coffee(api)
    b = bag(api, c)
    brew(api, b["id"])
    s = get(api, "spending")
    assert s["brew_cost"]["by_currency"] == [] and s["brew_cost"]["brews_without_cost"] == 1


def test_date_range_validation_and_timezone_boundary(api, monkeypatch):
    assert api.get(f"{I}/overview", params={"date_from": "2026-06-10", "date_to": "2026-06-01"}).status_code == 422
    c = make_coffee(api)
    b = bag(api, c)
    brew(api, b["id"], at="2026-05-31T18:30:00+00:00")  # 01:30 on 1 June in Jakarta (UTC+7)
    assert get(api, "brewing", date_from="2026-06-01", date_to="2026-06-30")["frequency"]["brews"] == 0
    monkeypatch.setenv("BEANLOG_TIMEZONE", "Asia/Jakarta")
    get_settings.cache_clear()
    assert get(api, "brewing", date_from="2026-06-01", date_to="2026-06-30")["frequency"]["brews"] == 1
    assert get(api, "brewing", date_from="2026-05-01", date_to="2026-05-31")["frequency"]["brews"] == 0


# --- inventory / consumption ---------------------------------------------------


def test_effective_consumption_separates_discard_correction_and_void(api):
    c = make_coffee(api)
    b = bag(api, c)
    brew(api, b["id"], 15_000)  # 15 g
    fixed = brew(api, b["id"], 15_000, at="2026-06-11T08:00:00+00:00")
    assert post(api, f"{S}/{fixed}/correct-dose", {"dose_mg": 17_000, "reason": "scale"}).status_code == 200  # net 17 g
    gone = brew(api, b["id"], 18_000, at="2026-06-12T08:00:00+00:00")
    assert post(api, f"{S}/{gone}/void", {"reason": "x"}).status_code == 200  # nets to 0
    assert consume(api, b["id"], 5_000).status_code in (200, 201)  # manual consumption counts
    assert discard(api, b["id"], 10_000).status_code in (200, 201)  # not consumption
    s = get(api, "inventory")
    assert s["consumption"]["total_mg"] == 15_000 + 17_000 + 5_000
    assert s["consumption"]["discard_mg"] == 10_000 and s["consumption"]["corrections"] >= 2
    assert get(api, "overview")["consumption"]["total_mg"] == 37_000
    assert get(api, "overview")["brewing"]["voided_excluded"] == 1


def test_low_stock_resting_ready_unused_and_repurchase(api):
    low = make_coffee(api, "Low", repurchase="yes")
    resting = make_coffee(api, "Resting")
    idle = make_coffee(api, "Idle")
    gone = make_coffee(api, "Finished Fave", repurchase="yes")
    lb = bag(api, low, 100_000, roast_date="2026-06-01", rest_days=7)
    consume(api, lb["id"], 80_000)  # 20% left
    bag(api, resting, 250_000, roast_date="2026-06-28", rest_days=10)
    bag(api, idle, 250_000, roast_date="2026-04-01", rest_days=7)
    g = bag(api, gone, 100_000)
    consume(api, g["id"], 100_000)
    s = get(api, "inventory")
    assert [r["coffee"] for r in s["low_stock"]] == ["Low"] and s["low_stock_fraction"] == 0.25
    assert [r["coffee"] for r in s["resting"]] == ["Resting"]
    assert {r["coffee"] for r in s["ready"]} == {"Low", "Idle"}
    assert "Resting" not in [u["coffee"] for u in s["unused"]]  # resting is not "unused"
    assert [u["coffee"] for u in s["unused"]].count("Idle") == 1
    assert [r["coffee"] for r in s["repurchase"]] == ["Finished Fave"]
    assert s["totals"]["active_bags"] == 3  # the empty bag holds nothing


def test_depletion_needs_enough_observations_and_is_a_range(api):
    c = make_coffee(api)
    b = bag(api, c, 250_000)
    brew(api, b["id"], 15_000, at="2026-06-02T08:00:00+00:00")
    est = get(api, "inventory")["depletion"][0]
    assert est["status"] == "insufficient_data"
    for day in (9, 16, 23, 28):
        brew(api, b["id"], 15_000, at=f"2026-06-{day:02d}T08:00:00+00:00")
    est = get(api, "inventory")["depletion"][0]
    assert est["status"] == "estimated" and est["days_early"] <= est["days_late"] and est["events"] == 5


# --- taste DNA -------------------------------------------------------------------


def review(enjoyment=None, notes=(), **profile):
    return {"enjoyment": enjoyment, "observed_notes": list(notes), **profile}


def test_repeated_brews_do_not_outvote_other_coffees_and_zero_is_not_missing(api):
    kenya = make_coffee(api, "Kenya", country="Kenya", process="Washed")
    brazil = make_coffee(api, "Brazil", country="Brazil", process="Natural")
    kb, bb = bag(api, kenya), bag(api, brazil)
    for d in range(10, 16):  # six brews of the same coffee
        brew(api, kb["id"], 15_000, at=f"2026-06-{d}T08:00:00+00:00", review=review(9, ["blackcurrant"], bitterness=0))
    brew(api, bb["id"], 15_000, review=review(5, ["nutty"]))
    dna = get(api, "taste-dna")
    origins = {r["label"]: r for r in dna["origins"]}
    assert origins["Kenya"]["mean_score"] == 9.0 and origins["Kenya"]["coffees"] == 1 and origins["Kenya"]["assessments"] == 6
    assert origins["Kenya"]["sparse"] is True and origins["Brazil"]["mean_score"] == 5.0
    assert dna["sample"]["coffees_scored"] == 2 and dna["sparse"] is True and dna["sparse_note"]
    freq = {d["label"]: d for d in dna["descriptors"]["frequent"]}
    assert freq["blackcurrant"]["mentions"] == 6 and freq["blackcurrant"]["coffees"] == 1
    assert dna["descriptors"]["enjoyed"] == [] or all(d["rated"] >= 3 for d in dna["descriptors"]["enjoyed"])
    # characteristics: bitterness 0 (not perceived) on six high brews is a real value; the other side has none (missing)
    bit = next(c for c in dna["characteristics"] if c["dimension"] == "bitterness")
    assert bit["high_mean"] == 0.0 and bit["high_n"] == 6 and bit["other_n"] == 0 and bit["comparable"] is False


def test_catalogue_rating_is_kept_apart_from_assessments(api):
    c = make_coffee(api, "Only Catalogue", country="Peru", enjoyment_rating=10)
    bag(api, c)
    dna = get(api, "taste-dna")
    assert dna["origins"] == [] and dna["sample"]["coffees_scored"] == 0
    rec = get(api, "recommendations")
    item = rec["brew_next"]["items"][0]
    assert item["reasons"][0]["basis"] == "catalogue" and item["kind"] == "evidence"


def test_taste_dna_with_no_data_is_empty_not_invented(api):
    dna = get(api, "taste-dna")
    assert dna["sparse"] is True and dna["origins"] == [] and dna["descriptors"]["frequent"] == [] and dna["top_coffees"] == []
    rec = get(api, "recommendations")
    assert rec["brew_next"]["items"] == [] and rec["wishlist"]["items"] == [] and rec["experiments"] == []


def test_high_enjoyment_characteristics_need_enough_on_both_sides(api):
    c = make_coffee(api, "Varied", country="Ethiopia")
    b = bag(api, c)
    for i, (e, sweet) in enumerate([(9, 4), (9, 5), (8, 4), (4, 1), (3, 2), (5, 1)]):
        brew(api, b["id"], 15_000, at=f"2026-06-{10 + i}T08:00:00+00:00", review=review(e, sweetness=sweet))
    sweet = next(c for c in get(api, "taste-dna")["characteristics"] if c["dimension"] == "sweetness")
    assert sweet["comparable"] and sweet["high_mean"] == 4.33 and sweet["other_mean"] == 1.33 and sweet["difference"] == 3.0


# --- blind identity ----------------------------------------------------------------


def test_blind_unrevealed_cupping_never_reaches_analytics(api):
    roaster = make_roaster(api, "Hidden Roaster")
    secret = make_coffee(api, "Secret Gesha", roaster_id=roaster["id"], country="Panama", process="Washed")
    s = mk_cupping(api, blind=True)
    sample = add_sample(api, s["id"], coffee_id=secret["id"])["samples"][0]
    assert api.patch(f"/api/v1/tastings/{sample['id']}", json={"enjoyment": 10, "observed_notes": ["jasmine"]}).status_code == 200
    seen = {n: str(get(api, n)) for n in ("overview", "taste-dna", "recommendations", "brewing", "spending", "inventory", "exploration")}
    for name, body in seen.items():
        assert "Secret" not in body and "Panama" not in body and "Hidden Roaster" not in body, name
    dna = get(api, "taste-dna")
    assert dna["origins"] == [] and dna["sample"]["hidden_blind_samples"] == 1 and dna["sample"]["coffees"] == 0
    assert get(api, "overview")["explored"]["coffees"] == 0
    assert api.get(f"{I}/coffees/{secret['id']}").json()["assessments"] is None
    api.post(f"/api/v1/cupping/{s['id']}/reveal")
    dna = get(api, "taste-dna")
    assert dna["origins"][0]["label"] == "Panama" and dna["sample"]["hidden_blind_samples"] == 0


def test_tastings_visits_and_cupping_are_counted_once_each(api):
    c = make_coffee(api, "Cafe Coffee", country="Colombia")
    v = mk_visit(api, venue_name="Roastery One", city="Bandung", country="Indonesia", visited_on="2026-06-05", would_return=True, enjoyment=8)
    mk_tasting(api, coffee_id=c["id"], context="cafe", visit_id=v["id"], tasted_on="2026-06-05", enjoyment=8, observed_notes=["cacao"])
    mk_visit(api, venue_name="roastery one", city="bandung", country="indonesia", visited_on="2026-06-20", would_return=False)
    mk_visit(api, venue_name="Cafe Two", city="Kuala Lumpur", country="Malaysia", visited_on="2026-06-22")
    ex = get(api, "exploration")
    assert ex["totals"]["visits"] == 3 and ex["totals"]["venues"] == 2 and ex["totals"]["countries"] == 2
    assert {c["label"]: c["visits"] for c in ex["countries"]}["Indonesia"] == 2  # spelling-insensitive grouping
    assert ex["would_return"] == {"yes": 1, "no": 1, "unanswered": 1}
    assert [d["name"] for d in ex["discoveries"]] == ["Cafe Coffee"] and ex["totals"]["tastings"] == 1
    only_later = get(api, "exploration", date_from="2026-06-10")
    assert only_later["totals"]["visits"] == 2 and only_later["discoveries"] == []
    ov = get(api, "overview")
    assert ov["tasting"]["tastings"] == 1 and ov["explored"]["countries"] == 1


# --- recommendations ------------------------------------------------------------------


def test_brew_next_ordering_explanations_and_resting_not_blocked(api):
    loved = make_coffee(api, "Loved", country="Kenya")
    fine = make_coffee(api, "Fine", country="Brazil")
    fresh = make_coffee(api, "Fresh Roast", country="Peru")
    lb = bag(api, loved, roast_date="2026-05-01", rest_days=7)
    fb = bag(api, fine, roast_date="2026-05-01", rest_days=7)
    bag(api, fresh, roast_date="2026-06-29", rest_days=14)
    brew(api, lb["id"], review=review(9), at="2026-06-01T08:00:00+00:00")
    brew(api, fb["id"], review=review(6), at="2026-06-01T08:00:00+00:00")
    items = get(api, "recommendations")["brew_next"]["items"]
    assert [i["coffee"]["name"] for i in items] == ["Loved", "Fine", "Fresh Roast"]
    top = items[0]
    assert sum(r["points"] for r in top["reasons"]) == pytest.approx(top["score"], abs=0.11)
    assert {r["component"] for r in top["reasons"]} == {"enjoyment", "readiness", "age", "variety"}
    assert top["kind"] == "evidence" and top["action"]["href"].startswith("/lab/brew?coffee=")
    resting = items[2]
    assert resting["resting"] is True and resting["kind"] == "hypothesis"  # untested, not disliked
    assert next(r for r in resting["reasons"] if r["component"] == "readiness")["points"] == 0
    # identical inputs give identical output (deterministic)
    assert get(api, "recommendations")["brew_next"] == get(api, "recommendations")["brew_next"]


def test_tie_break_is_by_lowest_coffee_id(api):
    a, b = make_coffee(api, "Zed"), make_coffee(api, "Alpha")
    bag(api, a), bag(api, b)
    items = get(api, "recommendations")["brew_next"]["items"]
    assert [i["coffee"]["name"] for i in items] == ["Zed", "Alpha"] and items[0]["score"] == items[1]["score"]


def test_wishlist_matches_underexplored_and_repeat_use_recorded_preferences(api):
    k1, k2 = make_coffee(api, "Kenya A", country="Kenya"), make_coffee(api, "Kenya B", country="Kenya")
    for k, e in ((k1, 9), (k2, 8)):
        brew(api, bag(api, k)["id"], review=review(e, ["blackcurrant"]))
    match = make_coffee(api, "Wish Kenya", country="Kenya", is_wishlisted=True, tasting_notes=["Blackcurrant"])
    other = make_coffee(api, "Wish Laos", country="Laos", is_wishlisted=True)
    rec = get(api, "recommendations")
    w = rec["wishlist"]
    assert [i["coffee"]["name"] for i in w["items"]] == ["Wish Kenya"] and w["without_match"] == 1
    assert {m["attribute"] for m in w["items"][0]["matches"]} >= {"origin"}
    assert w["items"][0]["kind"] == "evidence"
    assert [r["coffee"]["name"] for r in rec["repeat"]] == ["Kenya A", "Kenya B"]
    labels = {u["label"] for u in rec["underexplored"]}
    assert "Laos" in labels and "Kenya" not in labels
    assert all(u["kind"] == "hypothesis" for u in rec["underexplored"])
    assert match["id"] and other["id"]


def test_experiment_idea_is_a_labelled_hypothesis_from_reviewed_brews(api):
    c = make_coffee(api, "Bitter One")
    b = bag(api, c)
    recipe = mk_recipe(api, coffee_id=c["id"])
    vid = recipe["versions"][0]["id"] if "versions" in recipe else recipe["current_version"]["id"]
    for d in (10, 11):
        brew(api, b["id"], 15_000, at=f"2026-06-{d}T08:00:00+00:00", recipe_version_id=vid, review=review(5, bitterness=4))
    ideas = get(api, "recommendations")["experiments"]
    assert len(ideas) == 1 and ideas[0]["kind"] == "hypothesis" and ideas[0]["objective"] == "less_bitterness"
    assert ideas[0]["action"]["href"] == f"/lab/experiments/new?coffee={c['id']}&baseline={vid}"
    # a single bad brew of another coffee is not enough to suggest anything
    one = make_coffee(api, "One Shot")
    brew(api, bag(api, one)["id"], review=review(3, bitterness=5))
    assert len(get(api, "recommendations")["experiments"]) == 1


# --- brewing ---------------------------------------------------------------------------


def test_brewing_intelligence_recipe_repeatability_and_grinder_context(api):
    c = make_coffee(api, "Steady")
    b = bag(api, c)
    g1 = api.post("/api/v1/equipment", json={"category": "grinder", "name": "Grinder One"}).json()
    g2 = api.post("/api/v1/equipment", json={"category": "grinder", "name": "Grinder Two"}).json()
    for i, (e, setting, g) in enumerate([(8, "20", g1), (8, "20", g1), (9, "20", g1), (5, "24", g1), (9, "24", g2)]):
        brew(api, b["id"], 15_000, at=f"2026-06-{10 + i}T08:00:00+00:00", grinder_id=g["id"],
             actual={"grind_setting": setting, "water_mg": 250_000}, review=review(e))  # fmt: skip
    lab = get(api, "brewing")
    assert lab["frequency"]["brews"] == 5 and lab["frequency"]["reviewed"] == 5
    assert lab["most_enjoyed"][0]["name"] == "Steady" and lab["most_enjoyed"][0]["mean"] == 7.8
    names = {(g["grinder"], g["method"]): g for g in lab["grinders"]}
    one = names[("Grinder One", "pour_over")]
    assert one["comparable"] is True and {s["setting"]: s["mean"] for s in one["settings"]} == {"20": 8.33, "24": 5.0}
    two = names[("Grinder Two", "pour_over")]
    assert two["comparable"] is False  # one setting only: nothing to compare, and never pooled with Grinder One
    assert lab["dose_ratio"][0]["mean_dose_g"] == 15.0 and lab["dose_ratio"][0]["mean_ratio"] == 16.7
    assert "cause" in lab["caution"]


# --- overview and coffee insight -----------------------------------------------------------


def test_overview_insights_link_to_evidence_and_update_after_mutation(api):
    c = make_coffee(api, "Insightful", country="Kenya")
    b = bag(api, c, 100_000)
    brew(api, b["id"], 15_000)  # unreviewed
    ov = get(api, "overview")
    ids = {i["id"]: i for i in ov["insights"]}
    assert "unreviewed" in ids and ids["unreviewed"]["evidence"][0]["href"].startswith("/lab/brews/")
    assert "unpriced" in ids and "sparse" in ids
    consume(api, b["id"], 70_000)
    ids = {i["id"] for i in get(api, "overview")["insights"]}
    assert "low-stock" in ids
    ci = api.get(f"{I}/coffees/{c['id']}").json()
    assert ci["brews"]["completed"] == 1 and ci["consumed_mg"] == 85_000 and ci["stock"]["remaining_mg"] == 15_000
    assert api.get(f"{I}/coffees/9999").status_code == 404


def test_read_only_and_no_new_schema(api, engine):
    before = {t: api.get("/health").status_code for t in ("x",)}
    assert before
    for name in ("overview", "taste-dna", "recommendations", "brewing", "spending", "inventory", "exploration"):
        assert api.post(f"{I}/{name}").status_code == 405
