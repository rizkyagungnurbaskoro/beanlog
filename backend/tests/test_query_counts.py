"""Query-count regressions: these reads must not issue one query per history row."""

import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from sqlalchemy import event

from app.brewing import sessions as brew_sessions
from app.brewing.models import BrewReview, BrewSession, ExperimentVariant
from app.db.session import get_engine, get_session_factory
from app.intelligence.facts import load_facts
from app.inventory.models import CoffeeBag, InventoryEvent
from app.library.models import Coffee, CoffeeTastingNote
from tests.auth_helpers import bind_authenticated
from tests.inv_helpers import post
from tests.test_brewing import S, X, _experiment, complete, mk_bag, mk_draft, mk_recipe, setup_bag

T0 = datetime(2025, 1, 1, 8, tzinfo=timezone.utc)


@contextmanager
def statements(engine):
    seen: list[str] = []

    def before(conn, cursor, statement, parameters, context, executemany):
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", before)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", before)


# --- experiment arms ---------------------------------------------------------


def _brewed_experiment(api):
    """An experiment with a baseline and one variation. ``brew(i)`` adds a completed brew to
    arm ``i % 2``; ``read()`` returns the statement count and body of the experiment read."""
    coffee, _ = setup_bag(api, 500_000)
    recipe = mk_recipe(api, coffee["id"])
    exp = _experiment(api, coffee, recipe)
    r = api.post(f"{X}/{exp['id']}/variants", json={"label": "Finer", "changes": {"grind_setting": "21 clicks"}})
    arms = r.json()["experiment"]["arms"]
    brewed: dict[int, dict] = {}  # session id -> what its read model must say

    def brew(i: int) -> None:
        # A new bag every time, so bag lookups grow with the brews too.
        bag = mk_bag(api, coffee["id"], 40_000 + i * 1_000)["bag"]
        arm = arms[i % 2]
        d = mk_draft(api, bag["id"], experiment_id=exp["id"], recipe_version_id=arm["version"]["id"],
                     brewed_at=(T0 + timedelta(days=i)).isoformat())  # fmt: skip
        assert complete(api, d["id"], 15_000).status_code == 200
        enjoyment = None
        if i % 3 != 2:
            enjoyment = 5 + i % 4
            assert api.put(f"{S}/{d['id']}/review", json={"enjoyment": enjoyment, "objective_met": "yes"}).status_code == 200
        dose = 15_000
        if i % 4 == 1:
            dose = 14_000 + i
            assert post(api, f"{S}/{d['id']}/correct-dose", {"dose_mg": dose, "reason": "reweighed"}).status_code == 200
        brewed[d["id"]] = {
            "arm_label": arm["label"], "bag_id": bag["id"], "remaining": 40_000 + i * 1_000 - dose,
            "deducted_mg": dose, "enjoyment": enjoyment,
        }  # fmt: skip

    def read() -> tuple[int, dict]:
        # The engine get_db serves requests from, looked up at read time.
        with statements(get_engine()) as seen:
            r = api.get(f"{X}/{exp['id']}")
        assert r.status_code == 200, r.text
        assert seen, "no statement was counted"
        return len(seen), r.json()

    return brew, read, brewed


def test_experiment_read_query_count_is_constant(api):
    brew, read, brewed = _brewed_experiment(api)
    for i in range(6):  # brews alternate between the arms: 3 in each
        brew(i)
    small, body = read()
    assert [arm["stats"]["brew_count"] for arm in body["arms"]] == [3, 3]
    for i in range(6, 60):  # 30 in each
        brew(i)
    large, body = read()

    assert large == small
    sessions = [s for arm in body["arms"] for s in arm["sessions"]]
    assert {
        s["id"]: {
            "arm_label": s["arm_label"], "bag_id": s["bag"]["id"], "remaining": s["bag"]["remaining_weight_mg"],
            "deducted_mg": s["deducted_mg"], "enjoyment": s["review"]["enjoyment"] if s["review"] else None,
        }
        for s in sessions
    } == brewed  # fmt: skip
    for arm in body["arms"]:
        ids = [s["id"] for s in arm["sessions"]]
        assert ids == sorted(ids) and arm["stats"]["brew_count"] == 30
        assert arm["stats"]["reviewed_count"] == sum(brewed[i]["enjoyment"] is not None for i in ids)
    # Each entry is exactly what the single-brew endpoint returns.
    for s in sessions:
        assert s == api.get(f"{S}/{s['id']}").json()
        assert len(s["steps"]) == 2 and s["experiment_title"] == "Sweeter cup"


def test_single_baseline_brew_read_skips_variant_labels(api):
    """Only a variation needs a label lookup, and it fetches just its own arm's label."""
    brew, _, brewed = _brewed_experiment(api)
    brew(0)
    brew(1)
    for session_id, expected in zip(brewed, (0, 1)):  # baseline, then variation
        with statements(get_engine()) as seen:
            assert api.get(f"{S}/{session_id}").status_code == 200
        assert seen
        variant_statements = [q for q in seen if ExperimentVariant.__tablename__ in q]
        assert len(variant_statements) == expected
        if expected:
            where = variant_statements[0].split("WHERE", 1)[1]
            assert "experiment_variant.recipe_version_id" in where


def test_experiment_arm_crosses_chunk_boundary(api, monkeypatch):
    """The stated limit: constant up to ``_IN_CHUNK`` brews per arm, then one more query each
    for bags, reviews and deductions, with every brew still read correctly."""
    monkeypatch.setattr(brew_sessions, "_IN_CHUNK", 3)
    brew, read, brewed = _brewed_experiment(api)
    for i in range(2):
        brew(i)
    one_each, _ = read()
    for i in range(2, 6):
        brew(i)
    full_chunk, _ = read()  # three brews per arm: exactly one chunk
    brew(6)
    crossed, body = read()  # a fourth brew in one arm

    assert 0 < one_each == full_chunk
    assert crossed == full_chunk + 3
    sessions = [s for arm in body["arms"] for s in arm["sessions"]]
    assert {s["id"] for s in sessions} == set(brewed)
    for s in sessions:
        assert s == api.get(f"{S}/{s['id']}").json()


# --- analytics facts ---------------------------------------------------------

BREWS_PER_BAG = 10
DOSE = 15_000


def _add_history(start: int, count: int) -> None:
    """``count`` completed, reviewed brews, numbered from ``start``, with a new coffee and
    bag every ``BREWS_PER_BAG``. Written through the ORM so the database triggers apply."""
    with get_session_factory()() as db:
        bind_authenticated(db, 1)
        coffees = [
            Coffee(name=f"History {start + i}", tasting_notes=[CoffeeTastingNote(position=0, note="cocoa")])
            for i in range(0, count, BREWS_PER_BAG)
        ]
        db.add_all(coffees)
        db.flush()
        bags = [CoffeeBag(coffee_id=c.id, purchased_weight_mg=BREWS_PER_BAG * DOSE) for c in coffees]
        db.add_all(bags)
        db.flush()
        db.add_all(
            InventoryEvent(bag_id=b.id, event_type="purchase", delta_mg=b.purchased_weight_mg, occurred_at=T0) for b in bags
        )
        uses = [
            InventoryEvent(
                bag_id=bags[i // BREWS_PER_BAG].id, event_type="consumption", delta_mg=-DOSE,
                occurred_at=T0 + timedelta(hours=start + i),
            )
            for i in range(count)
        ]  # fmt: skip
        db.add_all(uses)
        db.flush()
        brews = [
            BrewSession(
                coffee_id=coffees[i // BREWS_PER_BAG].id, bag_id=use.bag_id, method="pour_over", status="completed",
                dose_mg=DOSE, brewed_at=use.occurred_at, completed_at=use.occurred_at, consumption_event_id=use.id,
            )
            for i, use in enumerate(uses)
        ]  # fmt: skip
        db.add_all(brews)
        db.flush()
        db.add_all(BrewReview(session_id=b.id, enjoyment=7, observed_notes='["cocoa"]') for b in brews)
        db.commit()


def _load(expected_brews: int) -> tuple[int, float]:
    with get_session_factory()() as db:
        bind_authenticated(db, 1)
        with statements(get_engine()) as seen:
            started = time.perf_counter()
            facts = load_facts(db)
            elapsed = time.perf_counter() - started
    assert seen, "no statement was counted"
    brews = len(facts.brews)
    assert brews == expected_brews
    assert len(facts.consumption) == len(facts.assessments) == brews
    assert len(facts.bags) == len(facts.coffees) == brews // BREWS_PER_BAG
    assert all(b.reviewed and b.enjoyment == 7 and b.notes == ["cocoa"] for b in facts.brews)
    assert all(c.roaster_notes == ["cocoa"] for c in facts.coffees.values())
    assert all(b.remaining_mg == 0 for b in facts.bags)
    return len(seen), elapsed


def test_load_facts_query_count_is_constant(api):
    _add_history(0, 20)
    small, _ = _load(20)
    _add_history(20, 4_980)
    runs = [_load(5_000) for _ in range(3)]

    assert {count for count, _ in runs} == {small}
    times = ", ".join(f"{elapsed * 1000:.0f} ms" for _, elapsed in runs)
    print(f"\nload_facts at 5000 brews, 500 coffees, 500 bags: {small} statements; {times}")
