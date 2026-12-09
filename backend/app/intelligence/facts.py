"""Load the records analytics need, once per request, as plain objects.

Rules applied here (and nowhere else), so every calculation inherits them:
- cancelled bags are not purchases: their events, price and weight are dropped;
- only ``completed`` brews are successful; voided and draft brews are dropped;
- a brew's ``dose_mg`` is already the effective (corrected) dose (ADR-7);
- consumption is read from the ledger: net of corrections, attributed to the original event's time;
- archived tastings/visits/cupping sessions are dropped;
- a blind cupping sample whose session is not revealed carries NO identity: no coffee, roaster
  or label, so no aggregate, filter or recommendation can reach it.
"""

import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brewing.models import BrewReview, BrewSession, CoffeePreferredRecipe, Equipment, Recipe, RecipeVersion
from app.core.clock import local_today, to_local_date
from app.inventory.freshness import Freshness, derive_freshness
from app.inventory.models import CoffeeBag, InventoryEvent
from app.library.models import Coffee, CoffeeTastingNote, Roaster
from app.sensory.models import CuppingSession, Tasting, Visit
from app.sync.models import BrewObservation

INTENSITIES = ("aroma", "sweetness", "acidity", "body", "clarity", "bitterness", "astringency", "aftertaste", "balance")
HIGH_ENJOYMENT = 8  # an assessment/coffee counts as "highly enjoyed" at 8/10 or more


@dataclass
class CoffeeFact:
    id: int
    name: str
    roaster_id: Optional[int]
    roaster: Optional[str]
    country: Optional[str]
    region: Optional[str]
    variety: Optional[str]
    process: Optional[str]
    roast_level: Optional[str]
    default_rest_days: Optional[int]
    catalogue_rating: Optional[int]
    repurchase: Optional[str]
    is_favorite: bool
    wishlisted: bool
    archived: bool
    roaster_notes: list[str] = field(default_factory=list)


@dataclass
class EventFact:
    id: int
    bag_id: int
    type: str
    delta_mg: int
    corrects: Optional[int]
    at: datetime
    day: date


@dataclass
class BagFact:
    id: int
    coffee_id: int
    purchased_mg: int
    purchased_on: Optional[date]
    created_day: date
    roast_date: Optional[date]
    opened_on: Optional[date]
    rest_days: Optional[int]
    price_minor: Optional[int]
    currency: Optional[str]
    finished: bool
    remaining_mg: int
    freshness: Freshness
    events: list[EventFact] = field(default_factory=list)

    @property
    def purchase_day(self) -> date:
        return self.purchased_on or self.created_day

    @property
    def active(self) -> bool:
        return not self.finished


@dataclass
class ConsumptionFact:
    """Net effective consumption of one original consumption event."""

    bag_id: int
    coffee_id: int
    day: date
    at: datetime
    mg: int
    event_id: int


@dataclass
class BrewFact:
    id: int
    coffee_id: int
    bag_id: int
    version_id: Optional[int]
    experiment_id: Optional[int]
    method: str
    brewed_at: datetime
    day: date
    dose_mg: Optional[int]
    water_mg: Optional[int]
    grind_setting: Optional[str]
    grinder_key: Optional[str]
    grinder_label: Optional[str]
    reviewed: bool
    enjoyment: Optional[int]
    would_repeat: Optional[bool]
    objective_met: Optional[str]
    notes: list[str]
    profile: dict[str, Optional[int]]


@dataclass
class AssessmentFact:
    """One reviewed brew or tasting, as a single row (never duplicated across kinds)."""

    source: str  # brew | tasting | history
    kind: str  # brew | tasting | cupping | history  (cupping = a cupping-session sample; history = 7C observation)
    id: int
    at: datetime
    day: date
    coffee_id: Optional[int]  # None when unidentified or hidden (blind, unrevealed)
    enjoyment: Optional[int]
    notes: list[str]
    profile: dict[str, Optional[int]]
    hidden: bool = False


@dataclass
class VisitFact:
    id: int
    venue: str
    kind: str
    day: date
    city: Optional[str]
    country: Optional[str]
    enjoyment: Optional[int]
    would_return: Optional[bool]
    roaster_id: Optional[int]


@dataclass
class Facts:
    today: date
    coffees: dict[int, CoffeeFact]
    bags: list[BagFact]  # valid (non-cancelled) only
    cancelled_bags: int
    consumption: list[ConsumptionFact]
    brews: list[BrewFact]  # completed only
    voided_brews: int
    draft_brews: int
    assessments: list[AssessmentFact]
    visits: list[VisitFact]
    cupping_sessions: int
    cupping_hidden_samples: int
    version_labels: dict[int, str]
    version_recipe: dict[int, int]
    preferred: dict[int, tuple[int, Optional[int]]]  # coffee -> (recipe_id, version_id)
    first_brew_at: dict[int, datetime] = field(default_factory=dict)

    def bag_coffee(self, bag_id: int) -> Optional[int]:
        for b in self.bags:
            if b.id == bag_id:
                return b.coffee_id
        return None


def _flag(value) -> Optional[bool]:
    """SQLite stores booleans as 0/1 integers (or NULL = not answered)."""
    return None if value is None else bool(value)


def _notes(raw: Optional[str]) -> list[str]:
    try:
        value = json.loads(raw or "[]")
    except ValueError:
        return []
    return [str(v) for v in value if isinstance(v, str) and v.strip()]


def _profile(obj) -> dict[str, Optional[int]]:
    return {k: getattr(obj, k, None) for k in INTENSITIES}


def load_facts(db: Session) -> Facts:
    today = local_today()
    roasters = {r.id: r.name for r in db.scalars(select(Roaster))}
    notes: dict[int, list[str]] = defaultdict(list)
    for cid, note in db.execute(select(CoffeeTastingNote.coffee_id, CoffeeTastingNote.note).order_by(CoffeeTastingNote.position)):
        notes[cid].append(note)
    coffees = {
        c.id: CoffeeFact(
            id=c.id, name=c.name, roaster_id=c.roaster_id, roaster=roasters.get(c.roaster_id),
            country=c.country, region=c.region, variety=c.variety, process=c.process, roast_level=c.roast_level,
            default_rest_days=c.default_rest_days, catalogue_rating=c.enjoyment_rating, repurchase=c.repurchase,
            is_favorite=bool(c.is_favorite), wishlisted=c.wishlisted_at is not None, archived=c.archived_at is not None,
            roaster_notes=notes.get(c.id, []),
        )
        for c in db.scalars(select(Coffee))
    }  # fmt: skip

    # --- bags and ledger ---------------------------------------------------------
    all_bags = list(db.scalars(select(CoffeeBag).order_by(CoffeeBag.id)))
    cancelled = {b.id for b in all_bags if b.cancelled_at is not None}
    events_by_bag: dict[int, list[EventFact]] = defaultdict(list)
    for e in db.scalars(select(InventoryEvent).order_by(InventoryEvent.occurred_at, InventoryEvent.id)):
        if e.bag_id in cancelled:
            continue
        events_by_bag[e.bag_id].append(
            EventFact(e.id, e.bag_id, e.event_type, e.delta_mg, e.corrects_event_id, e.occurred_at, to_local_date(e.occurred_at))
        )
    bags: list[BagFact] = []
    consumption: list[ConsumptionFact] = []
    for b in all_bags:
        if b.id in cancelled:
            continue
        evs = events_by_bag.get(b.id, [])
        corrections: dict[int, int] = defaultdict(int)
        for e in evs:
            if e.corrects is not None:
                corrections[e.corrects] += e.delta_mg
        for e in evs:
            if e.type == "consumption":
                net = -(e.delta_mg + corrections.get(e.id, 0))
                if net > 0:
                    consumption.append(ConsumptionFact(b.id, b.coffee_id, e.day, e.at, net, e.id))
        coffee = coffees.get(b.coffee_id)
        bags.append(BagFact(
            id=b.id, coffee_id=b.coffee_id, purchased_mg=b.purchased_weight_mg, purchased_on=b.purchased_on,
            created_day=to_local_date(b.created_at), roast_date=b.roast_date, opened_on=b.opened_on, rest_days=b.rest_days,
            price_minor=b.price_minor, currency=b.currency, finished=b.finished_at is not None,
            remaining_mg=sum(e.delta_mg for e in evs),
            freshness=derive_freshness(b.roast_date, b.rest_days, coffee.default_rest_days if coffee else None, today),
            events=evs,
        ))  # fmt: skip

    # --- brews ---------------------------------------------------------------------
    equipment = {e.id: e for e in db.scalars(select(Equipment))}
    reviews = {r.session_id: r for r in db.scalars(select(BrewReview))}
    brews: list[BrewFact] = []
    voided = draft = 0
    assessments: list[AssessmentFact] = []
    for s in db.scalars(select(BrewSession).order_by(BrewSession.brewed_at, BrewSession.id)):
        if s.status == "voided":
            voided += 1
            continue
        if s.status != "completed":
            draft += 1
            continue
        if s.bag_id in cancelled:
            continue
        r = reviews.get(s.id)
        grinder = equipment.get(s.grinder_id) if s.grinder_id else None
        if s.grinder_id and grinder:
            gkey, glabel = f"id:{grinder.id}", grinder.name
        elif s.grinder_name and s.grinder_name.strip():
            gkey, glabel = f"name:{s.grinder_name.strip().casefold()}", s.grinder_name.strip()
        else:
            gkey = glabel = None
        day = to_local_date(s.brewed_at)
        brews.append(BrewFact(
            id=s.id, coffee_id=s.coffee_id, bag_id=s.bag_id, version_id=s.recipe_version_id, experiment_id=s.experiment_id,
            method=s.method, brewed_at=s.brewed_at, day=day, dose_mg=s.dose_mg, water_mg=s.water_mg,
            grind_setting=(s.grind_setting or "").strip() or None, grinder_key=gkey, grinder_label=glabel,
            reviewed=r is not None, enjoyment=r.enjoyment if r else None, would_repeat=_flag(r.would_repeat) if r else None,
            objective_met=r.objective_met if r else None, notes=_notes(r.observed_notes) if r else [],
            profile=_profile(r) if r else {k: None for k in INTENSITIES},
        ))  # fmt: skip
        if r is not None:
            assessments.append(AssessmentFact(
                "brew", "brew", s.id, s.brewed_at, day, s.coffee_id, r.enjoyment, _notes(r.observed_notes), _profile(r),
            ))  # fmt: skip

    # --- brews outside the ledger (Phase 7C) ------------------------------------------------
    # Brew Bench history and mobile brews that did not deduct take part in taste analytics
    # as their own kind ("history"); they never enter stock, spending or brew-parameter
    # analytics (no BrewFact). Imported 1-5 ratings are not converted to enjoyment. An
    # observation later deducted became a real brew and is skipped (never counted twice).
    for o in db.scalars(select(BrewObservation).where(BrewObservation.stock_status != "resolved_deducted")
                        .order_by(BrewObservation.brewed_at, BrewObservation.id)):
        assessments.append(AssessmentFact(
            "history", "history", o.id, o.brewed_at, to_local_date(o.brewed_at), o.coffee_id, o.enjoyment,
            _notes(o.tags), {k: None for k in INTENSITIES},
        ))  # fmt: skip

    # --- independent tastings, visits, cupping ----------------------------------------
    sessions = {c.id: c for c in db.scalars(select(CuppingSession))}
    hidden_samples = 0
    for t in db.scalars(select(Tasting).order_by(Tasting.tasted_at, Tasting.id)):
        cup = sessions.get(t.cupping_session_id) if t.cupping_session_id else None
        if t.archived_at is not None or (cup is not None and cup.archived_at is not None):
            continue
        hidden = bool(cup is not None and cup.blind and cup.revealed_at is None)
        hidden_samples += hidden
        kind = "cupping" if t.cupping_session_id else "tasting"
        assessments.append(AssessmentFact(
            "tasting", kind, t.id, t.tasted_at, to_local_date(t.tasted_at), None if hidden else t.coffee_id,
            t.enjoyment, _notes(t.observed_notes), _profile(t), hidden,
        ))  # fmt: skip
    visits = [
        VisitFact(v.id, v.venue_name, v.kind, v.visited_on, v.city, v.country, v.enjoyment, _flag(v.would_return), v.roaster_id)
        for v in db.scalars(select(Visit).where(Visit.archived_at.is_(None)).order_by(Visit.visited_on, Visit.id))
    ]  # fmt: skip

    versions = {}
    version_recipe = {}
    for v, name in db.execute(select(RecipeVersion, Recipe.name).join(Recipe, Recipe.id == RecipeVersion.recipe_id)):
        versions[v.id] = f"{name} v{v.version_number}"
        version_recipe[v.id] = v.recipe_id
    preferred = {p.coffee_id: (p.recipe_id, p.recipe_version_id) for p in db.scalars(select(CoffeePreferredRecipe))}
    facts = Facts(
        today=today, coffees=coffees, bags=bags, cancelled_bags=len(cancelled), consumption=consumption, brews=brews,
        voided_brews=voided, draft_brews=draft, assessments=assessments, visits=visits,
        cupping_sessions=sum(1 for c in sessions.values() if c.archived_at is None),
        cupping_hidden_samples=hidden_samples, version_labels=versions, version_recipe=version_recipe, preferred=preferred,
    )  # fmt: skip
    for b in brews:
        facts.first_brew_at.setdefault(b.coffee_id, b.brewed_at)
    return facts
