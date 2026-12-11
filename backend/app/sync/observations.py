"""Mobile brews, stock conflicts and their explicit resolution (docs/sync.md section 5).

Every function here runs inside the caller's ``write_transaction`` (workspace lock), so
the stock check and the deduction see the same ledger state: the existing brew service
(``_create`` + ``_complete``) records exactly one consumption event, guarded by the
permanent UNIQUE link ``brew_session.consumption_event_id`` and the ledger triggers.
Nothing here relaxes a ledger or brewing constraint.

A mobile brew becomes ONE of:

* a completed brew session with its deduction (the normal case);
* a ``brew_observation`` with ``stock_status='not_tracked'`` (no bag named);
* a ``brew_observation`` with ``stock_status='pending'`` when the named bag cannot give
  the requested dose (insufficient stock, finished, cancelled). The observed details
  are kept; no inventory changes; the user decides later:
  - ``deduct``: from a bag of the same coffee that they choose (possibly the same bag
    after a correction or a reopened bag); a normal completed brew session is created
    and linked (``resolved_deducted``);
  - ``record_without_deduction``: reason required (``resolved_no_deduction``).
  Never: negative stock, deduction from another bag automatically, invented stock,
  silently dropped brews.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brewing.models import BrewReview, BrewSession, Equipment, Recipe, RecipeVersion
from app.brewing.schemas import DoseMg, Grind, ReviewIn, Seconds, SessionComplete, SessionCreate, TempC, WaterMg
from app.library.schemas import LongText, TastingNotes
from app.brewing.sessions import _complete, _create, put_review_in_transaction
from app.core import clock
from app.core.errors import ConflictError, DomainValidationError
from app.inventory import ledger
from app.inventory.models import CoffeeBag
from app.inventory.schemas import Timestamp
from app.library.models import Coffee
from app.sync import templates
from app.sync.models import BrewObservation, BrewTemplateRun
from app.sync.schemas import SafeText, Uuid


class QuickReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    # The domain's own types: a review the brew service would refuse is refused here, before
    # anything is written, so a valid brew is never rolled back because of its review.
    enjoyment: Optional[int] = Field(default=None, ge=1, le=10)
    # Brew Bench's own 1-5 stars: a separate scale, never converted to or from enjoyment.
    # null = unrated (clears). Sent only to servers listing the ``review_rating_5`` feature.
    rating_5: Optional[int] = Field(default=None, ge=1, le=5)
    observed_notes: TastingNotes = []
    notes: LongText = None


class BrewIn(BaseModel):
    """``complete_brew`` payload: what was actually brewed, observed on the device."""

    model_config = ConfigDict(extra="forbid")

    brew_id: Uuid
    coffee_id: Uuid
    bag_id: Optional[Uuid] = None
    recipe_version_id: Optional[Uuid] = None
    template: Optional[templates.TemplateRun] = None
    method: Optional[Literal["pour_over", "immersion", "aeropress", "espresso", "cold_brew", "other"]] = None
    brewed_at: Timestamp = Field(description="Observed time on the device (informational; never orders conflicts).")
    # Bounds are the brew service's (DoseMg, WaterMg, ...): validated once, up front.
    dose_mg: DoseMg
    water_mg: Optional[WaterMg] = None
    water_temp_c: Optional[TempC] = None
    grind_setting: Grind = None
    grind_clicks: Optional[int] = Field(default=None, ge=0, le=1_000)
    brew_time_s: Optional[Seconds] = None
    grinder_id: Optional[Uuid] = None
    brewer_id: Optional[Uuid] = None
    observations: LongText = None
    review: Optional[QuickReviewIn] = None


class Missing(Exception):
    """A referenced entity is not known in this workspace (yet): retryable, not stored."""

    def __init__(self, what: str, public_id: str) -> None:
        super().__init__(f"{what} {public_id} is not known.")
        self.what = what
        self.public_id = public_id


def find(db: Session, model: Any, public_id: Optional[str], what: str) -> Any:
    if public_id is None:
        return None
    row = db.scalar(select(model).where(model.public_id == public_id))
    if row is None:
        raise Missing(what, public_id)
    return row


def brew_exists(db: Session, public_id: str) -> bool:
    return (db.scalar(select(BrewSession.id).where(BrewSession.public_id == public_id)) is not None
            or db.scalar(select(BrewObservation.id).where(BrewObservation.public_id == public_id)) is not None)


def stock_problem(db: Session, bag: CoffeeBag, dose_mg: int) -> Optional[dict]:
    """Why ``bag`` cannot give ``dose_mg`` now (under the workspace lock), or None."""
    available = ledger.bag_remaining_mg(db, bag.id)
    if bag.cancelled_at is not None:
        code = "bag_cancelled"
    elif bag.finished_at is not None:
        code = "bag_finished"
    elif available < dose_mg:
        code = "insufficient_stock"
    else:
        return None
    return {"code": code, "bag_id": bag.public_id, "requested_mg": dose_mg, "available_mg": max(available, 0)}


def _grind(p: BrewIn) -> Optional[str]:
    if p.grind_setting is not None:
        return p.grind_setting
    return None if p.grind_clicks is None else f"{p.grind_clicks} clicks"


def _template_run(db: Session, run: Optional[templates.TemplateRun], *, session_id=None, observation_id=None) -> None:
    if run is None:
        return
    db.add(BrewTemplateRun(
        session_id=session_id, observation_id=observation_id, template_id=run.template_id,
        engine_version=run.engine_version,
        inputs_json=json.dumps(run.inputs.model_dump(mode="json"), sort_keys=True, separators=(",", ":")),
        calculated_json=None if run.calculated is None else json.dumps(
            run.calculated.model_dump(mode="json"), sort_keys=True, separators=(",", ":")),
        created_at=clock.utcnow(),
    ))
    db.flush()


def _check_template(run: Optional[templates.TemplateRun]) -> Optional[templates.Template]:
    if run is None:
        return None
    t = templates.get_template(run.template_id)
    if t is None:
        raise DomainValidationError([{"in": "body", "field": "template.template_id", "code": "unknown_template",
                                      "message": "This recipe template is not in the registry."}])
    return t


def _session(db: Session, *, bag: CoffeeBag, version: Optional[RecipeVersion], template: Optional[templates.Template],
             run: Optional[templates.TemplateRun], method: Optional[str], brewed_at: datetime, dose_mg: int,
             water_mg, water_temp_c, grind_setting, brew_time_s, grinder: Optional[Equipment],
             brewer: Optional[Equipment], observations: Optional[str], public_id: Optional[str]) -> BrewSession:
    planned: dict[str, Any] = {}
    if version is None and run is not None:
        planned["planned_dose_mg"] = run.inputs.dose_mg
        calc = run.calculated
        if calc is not None:
            planned["planned_temp_c"] = calc.water_temp_c
            planned["planned_time_s"] = calc.finish_s
            if template is not None and template.kind == "filter":
                planned["planned_water_mg"] = calc.water_mg  # espresso "water" is beverage yield: not a plan
            if calc.grind_clicks is not None:
                planned["planned_grind_setting"] = f"{calc.grind_clicks} clicks"
    create = SessionCreate(
        bag_id=bag.id, recipe_version_id=None if version is None else version.id,
        method=method or (template.method if template else None), brewed_at=_iso(brewed_at),
        grinder_id=None if grinder is None else grinder.id, brewer_id=None if brewer is None else brewer.id,
        **{k: v for k, v in planned.items() if v is not None},
    )
    read = _create(db, create, public_id=public_id, equipment_snapshot=True)
    actual = {k: v for k, v in dict(water_mg=water_mg, water_temp_c=water_temp_c, grind_setting=grind_setting,
                                    brew_time_s=brew_time_s, observations=observations).items() if v is not None}
    _complete(db, read.id, SessionComplete(dose_mg=dose_mg, brewed_at=_iso(brewed_at), **actual))
    return db.get(BrewSession, read.id)


def _iso(value: datetime) -> str:
    """Domain schemas take timestamps as ISO text with a zone (stored values are UTC)."""
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()


_UNSENT = object()


def _review(db: Session, session: BrewSession, changes: dict[str, Any]) -> None:
    """Merge ``changes`` (only the quick-review fields the client sent) into the brew's
    review: fields it did not send, and the desktop's richer fields, are kept."""
    current = db.get(BrewReview, session.id)
    base: dict[str, Any] = {}
    if current is not None:
        base = {k: getattr(current, k) for k in ReviewIn.model_fields if k not in ("observed_notes",)}
        base["would_repeat"] = None if current.would_repeat is None else bool(current.would_repeat)
        base["observed_notes"] = json.loads(current.observed_notes)
    stars = changes.pop("rating_5", _UNSENT)
    base.update(changes)
    put_review_in_transaction(db, session.id, ReviewIn(**base))
    if stars is not _UNSENT:  # not a ReviewIn field: the desktop API can neither write nor drop it
        db.get(BrewReview, session.id).rating_5 = stars
        db.flush()


def record_brew(db: Session, p: BrewIn) -> dict:
    """Apply ``complete_brew``. Returns ``{outcome, entity_type, entity, conflict}``."""
    if brew_exists(db, p.brew_id):
        raise ConflictError("already_exists", "A brew with this id already exists.")
    coffee = find(db, Coffee, p.coffee_id, "coffee")
    bag = find(db, CoffeeBag, p.bag_id, "bag")
    version = find(db, RecipeVersion, p.recipe_version_id, "recipe_version")
    grinder = find(db, Equipment, p.grinder_id, "equipment")
    brewer = find(db, Equipment, p.brewer_id, "equipment")
    template = _check_template(p.template)
    # Every refusal happens here, before any write: past this point a brew is always kept,
    # as a completed brew or as an observation. Equipment the device chose is a snapshot of
    # what was used, so archiving it since does not refuse the brew.
    for field, item, category in (("grinder_id", grinder, "grinder"), ("brewer_id", brewer, "brewer")):
        if item is not None and item.category != category:
            raise DomainValidationError([{"in": "body", "field": field, "code": "equipment_category",
                                          "message": f"Choose equipment of category '{category}'."}])
    if p.brewed_at > clock.utcnow() + ledger.MAX_FUTURE:
        raise DomainValidationError([{"in": "body", "field": "brewed_at", "code": "date_in_future",
                                      "message": "Brew time is too far in the future; check the device clock."}])
    if bag is not None and bag.coffee_id != coffee.id:
        raise DomainValidationError([{"in": "body", "field": "bag_id", "code": "bag_other_coffee",
                                      "message": "The bag belongs to another coffee."}])
    if version is not None:
        recipe = db.get(Recipe, version.recipe_id)
        if recipe.coffee_id is not None and recipe.coffee_id != coffee.id:
            raise ConflictError("recipe_other_coffee", "That recipe belongs to a different coffee.")
    problem = None if bag is None else stock_problem(db, bag, p.dose_mg)
    if bag is not None and problem is None:
        s = _session(db, bag=bag, version=version, template=template, run=p.template, method=p.method,
                     brewed_at=p.brewed_at, dose_mg=p.dose_mg, water_mg=p.water_mg, water_temp_c=p.water_temp_c,
                     grind_setting=_grind(p), brew_time_s=p.brew_time_s, grinder=grinder, brewer=brewer,
                     observations=p.observations, public_id=p.brew_id)
        _template_run(db, p.template, session_id=s.id)
        if p.review is not None:
            _review(db, s, p.review.model_dump(exclude_unset=True))
        return {"outcome": "applied", "entity_type": "brew", "entity": s.public_id, "conflict": None}
    now = clock.utcnow()
    obs = BrewObservation(
        public_id=p.brew_id, origin="mobile", stock_status="not_tracked" if bag is None else "pending",
        coffee_id=coffee.id, coffee_name=coffee.name, bag_id=None if bag is None else bag.id,
        recipe_version_id=None if version is None else version.id,
        template_id=None if template is None else template.template_id,
        template_name=None if template is None else template.name,
        method=p.method or (template.method if template else None), dose_mg=p.dose_mg, water_mg=p.water_mg,
        water_temp_c=p.water_temp_c, brew_time_s=p.brew_time_s, grind_clicks=p.grind_clicks,
        grind_setting=p.grind_setting, grinder_id=None if grinder is None else grinder.id,
        grinder_name=None if grinder is None else grinder.name, brewed_at=p.brewed_at,
        enjoyment=p.review.enjoyment if p.review else None, rating_5=p.review.rating_5 if p.review else None,
        tags=json.dumps(p.review.observed_notes if p.review else [], ensure_ascii=False),
        note=p.review.notes if p.review else None,
        stock_conflict=None if problem is None else problem["code"], created_at=now, updated_at=now,
    )
    db.add(obs)
    db.flush()
    _template_run(db, p.template, observation_id=obs.id)
    if problem is None:
        return {"outcome": "applied", "entity_type": "brew_observation", "entity": obs.public_id, "conflict": None}
    return {"outcome": "recorded_with_conflict", "entity_type": "brew_observation", "entity": obs.public_id,
            "conflict": {"type": "stock_conflict", **problem,
                         "resolutions": ["deduct", "record_without_deduction"]}}


def review_observation(db: Session, obs: BrewObservation, r: QuickReviewIn) -> None:
    if obs.origin != "mobile":
        raise ConflictError("observation_immutable", "Imported history keeps its original values.")
    sent = r.model_fields_set  # only the fields sent change; the rest are kept
    if "enjoyment" in sent:
        obs.enjoyment = r.enjoyment
    if "rating_5" in sent:
        obs.rating_5 = r.rating_5
    if "observed_notes" in sent:
        obs.tags = json.dumps(r.observed_notes, ensure_ascii=False)
    if "notes" in sent:
        obs.note = r.notes
    obs.updated_at = clock.utcnow()
    db.flush()


class ResolveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["deduct", "record_without_deduction"]
    bag_id: Optional[Uuid] = Field(default=None, description="deduct: the bag the user chose (same coffee).")
    dose_mg: Optional[int] = Field(default=None, ge=1, le=2_000_000, description="deduct: defaults to the observed dose.")
    reason: Optional[SafeText] = Field(default=None, min_length=1, max_length=500)


def resolve(db: Session, obs: BrewObservation, r: ResolveIn) -> dict:
    """Explicit, user-driven resolution of a pending stock conflict."""
    if obs.stock_status != "pending":
        raise ConflictError("observation_not_pending", "This brew has no open stock conflict.")
    now = clock.utcnow()
    if r.action == "record_without_deduction":
        if r.reason is None:
            raise DomainValidationError([{"in": "body", "field": "reason", "code": "reason_required",
                                          "message": "Say why this brew is recorded without deducting stock."}])
        obs.stock_status, obs.resolution_reason, obs.resolved_at, obs.updated_at = "resolved_no_deduction", r.reason, now, now
        db.flush()
        return {"outcome": "applied", "entity_type": "brew_observation", "entity": obs.public_id, "conflict": None,
                "related": []}
    if r.bag_id is None:
        raise DomainValidationError([{"in": "body", "field": "bag_id", "code": "bag_required",
                                      "message": "Choose the bag to deduct from."}])
    bag = find(db, CoffeeBag, r.bag_id, "bag")
    if bag.coffee_id != obs.coffee_id:
        raise DomainValidationError([{"in": "body", "field": "bag_id", "code": "bag_other_coffee",
                                      "message": "Choose a bag of the same coffee."}])
    dose = r.dose_mg or obs.dose_mg
    problem = stock_problem(db, bag, dose)
    if problem is not None:
        return {"outcome": "conflict", "entity_type": "brew_observation", "entity": obs.public_id,
                "conflict": {"type": "stock_conflict", **problem}, "related": []}
    version = None if obs.recipe_version_id is None else db.get(RecipeVersion, obs.recipe_version_id)
    template = None if obs.template_id is None else templates.get_template(obs.template_id)
    grinder = None if obs.grinder_id is None else db.get(Equipment, obs.grinder_id)
    run_row = db.scalar(select(BrewTemplateRun).where(BrewTemplateRun.observation_id == obs.id))
    s = _session(db, bag=bag, version=version, template=template, run=None, method=obs.method,
                 brewed_at=obs.brewed_at, dose_mg=dose, water_mg=obs.water_mg, water_temp_c=obs.water_temp_c,
                 grind_setting=obs.grind_setting or (None if obs.grind_clicks is None else f"{obs.grind_clicks} clicks"),
                 brew_time_s=obs.brew_time_s, grinder=grinder, brewer=None, observations=None, public_id=None)
    if run_row is not None:  # the snapshot travels with the brew that now carries the deduction
        db.add(BrewTemplateRun(session_id=s.id, template_id=run_row.template_id, engine_version=run_row.engine_version,
                               inputs_json=run_row.inputs_json, calculated_json=run_row.calculated_json, created_at=now))
        db.flush()
    tags = json.loads(obs.tags)
    if obs.enjoyment is not None or obs.rating_5 is not None or tags or obs.note:
        _review(db, s, {"enjoyment": obs.enjoyment, "rating_5": obs.rating_5, "observed_notes": tags, "notes": obs.note})
    obs.stock_status, obs.resolved_session_id, obs.resolved_at, obs.updated_at = "resolved_deducted", s.id, now, now
    db.flush()
    return {"outcome": "applied", "entity_type": "brew_observation", "entity": obs.public_id, "conflict": None,
            "related": [("brew", s.public_id)]}
