"""Brew sessions: draft -> completed -> (voided). The only brewing code that touches
the inventory ledger.

Inventory policy (ADR-7)
- Completing a draft writes ONE consumption event of the actual dose on the chosen
  bag and links it (``consumption_event_id`` UNIQUE) in the same write transaction
  (BEGIN IMMEDIATE before the first read; ledger helpers never commit).
- A completed session's dose is corrected by an ABSOLUTE target: the service appends
  a ledger correction for the difference, so repeating the same correction is a
  no-op (no event) and can never double-compensate.
- Voiding appends one correction that reverses the remaining effective quantity and
  is permanent; a voided session can't be voided, corrected or completed again.
- Wrong bag: void and brew again on the right bag. Metadata edits never touch stock.
- The DB triggers assert dose == effective event quantity (0 once voided).
"""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterator, Optional, TypeVar

from fastapi.responses import Response
from sqlalchemy import func, insert, or_, select, tuple_
from sqlalchemy.orm import Session

from app.brewing.models import (
    BrewCorrectionGrant,
    BrewExperiment,
    BrewReview,
    BrewSession,
    ExperimentVariant,
    Recipe,
    RecipeVersion,
)
from app.brewing.schemas import (
    BagContext,
    DoseCorrection,
    ReviewIn,
    ReviewRead,
    SessionComplete,
    SessionCreate,
    SessionRead,
    SessionResult,
    SessionUpdate,
    SessionVoid,
    StepRead,
)
from app.brewing.service import (
    get_version,
    ratio_text,
    resolve_equipment,
    step_reads_by_version,
)
from app.core import clock
from app.core.errors import ConflictError, DomainValidationError, NotFoundError, commit
from app.db.ownership import exists_in
from app.db.session import write_transaction
from app.inventory import ledger
from app.inventory.idempotency import run_idempotent
from app.inventory.models import CoffeeBag, InventoryEvent
from app.inventory.schemas import BagRead
from app.inventory.service import read_bags
from app.library.models import Coffee
from app.library.schemas import ResponseWarning
from app.library.service import _escape_like

_PLANNED = ("planned_dose_mg", "planned_water_mg", "planned_temp_c", "planned_grind_setting", "planned_time_s")
_FROM_VERSION = {
    "planned_dose_mg": "dose_mg",
    "planned_water_mg": "water_mg",
    "planned_temp_c": "water_temp_c",
    "planned_grind_setting": "grind_setting",
    "planned_time_s": "target_time_s",
}
_ACTUALS = (
    "water_mg", "water_temp_c", "grind_setting", "brew_time_s",
    "brewer_id", "grinder_id", "filter_id", "water_note", "observations",
)  # fmt: skip
_EQUIPMENT = ("brewer_id", "grinder_id", "filter_id")


# --- reads -------------------------------------------------------------------


def review_read(review: BrewReview) -> ReviewRead:
    return ReviewRead(
        aroma=review.aroma, sweetness=review.sweetness, acidity=review.acidity, body=review.body,
        clarity=review.clarity, bitterness=review.bitterness, astringency=review.astringency,
        enjoyment=review.enjoyment, rating_5=review.rating_5, observed_notes=json.loads(review.observed_notes),
        objective_met=review.objective_met, would_repeat=review.would_repeat,
        next_time=review.next_time, notes=review.notes,
        compared_to_session_id=review.compared_to_session_id,
        created_at=review.created_at, updated_at=review.updated_at,
    )  # fmt: skip


def _roast_age(brewed_at: datetime, roast_date: Any) -> Optional[int]:
    if roast_date is None:
        return None
    return (clock.to_local_date(brewed_at) - roast_date).days


# Keeps an IN list well under SQLite's bound-parameter limit (32766). This is also the limit
# of the constant query count in ``session_reads``: up to _IN_CHUNK ids or id pairs per lookup
# it is one query each, and every further _IN_CHUNK brews add one each for bags, reviews and deductions.
_IN_CHUNK = 10_000
_T = TypeVar("_T")


def _chunks(ids: set[_T]) -> Iterator[list[_T]]:
    ordered = sorted(ids)
    for start in range(0, len(ordered), _IN_CHUNK):
        yield ordered[start : start + _IN_CHUNK]


def _by_id(db: Session, model: Any, ids: set[int]) -> dict[int, Any]:
    return {row.id: row for chunk in _chunks(ids) for row in db.scalars(select(model).where(model.id.in_(chunk)))}


def _effective_mg(db: Session, event_ids: set[int]) -> dict[int, int]:
    """Coffee each consumption event still deducts: the event plus its corrections."""
    totals = dict.fromkeys(event_ids, 0)
    for chunk in _chunks(event_ids):
        wanted = set(chunk)
        stmt = select(InventoryEvent.id, InventoryEvent.corrects_event_id, InventoryEvent.delta_mg).where(
            or_(InventoryEvent.id.in_(chunk), InventoryEvent.corrects_event_id.in_(chunk))
        )
        for event_id, corrects, delta in db.execute(stmt):
            for target in (event_id, corrects):
                if target in wanted:
                    totals[target] -= delta
    return totals


def session_read(db: Session, s: BrewSession) -> SessionRead:
    return session_reads(db, [s])[0]


def session_reads(db: Session, sessions: list[BrewSession]) -> list[SessionRead]:
    """Read models for ``sessions``, in the same order, loading every related row in bulk:
    the number of queries is constant up to ``_IN_CHUNK`` sessions (see above)."""
    coffees = _by_id(db, Coffee, {s.coffee_id for s in sessions})
    bags: dict[int, BagRead] = {}
    for chunk in _chunks({s.bag_id for s in sessions}):
        bags.update(read_bags(db, chunk))
    versions = _by_id(db, RecipeVersion, {s.recipe_version_id for s in sessions if s.recipe_version_id})
    recipes = _by_id(db, Recipe, {v.recipe_id for v in versions.values()})
    experiments = _by_id(db, BrewExperiment, {s.experiment_id for s in sessions if s.experiment_id})
    arm_labels: dict[tuple[int, int], str] = {}
    # Baseline brews are labelled without their experiment's variants, so don't load them for those.
    # Fetch only the requested arms, not every variant in each represented experiment.
    labelled = {
        (s.experiment_id, s.recipe_version_id) for s in sessions
        if s.experiment_id and s.recipe_version_id and s.experiment_id in experiments
        and experiments[s.experiment_id].baseline_version_id != s.recipe_version_id
    }  # fmt: skip
    for chunk in _chunks(labelled):
        stmt = select(ExperimentVariant).where(
            tuple_(ExperimentVariant.experiment_id, ExperimentVariant.recipe_version_id).in_(chunk)
        )
        for v in db.scalars(stmt):
            arm_labels[(v.experiment_id, v.recipe_version_id)] = v.label
    reviews: dict[int, BrewReview] = {}
    for chunk in _chunks({s.id for s in sessions}):
        reviews.update(
            (r.session_id, r) for r in db.scalars(select(BrewReview).where(BrewReview.session_id.in_(chunk)))
        )
    deducted = _effective_mg(db, {s.consumption_event_id for s in sessions if s.consumption_event_id})
    steps: dict[int, list[StepRead]] = {}
    for chunk in _chunks(set(versions)):
        steps.update(step_reads_by_version(db, chunk))

    reads: list[SessionRead] = []
    for s in sessions:
        bag = bags[s.bag_id]
        version = versions[s.recipe_version_id] if s.recipe_version_id else None
        recipe = recipes[version.recipe_id] if version else None
        experiment = experiments.get(s.experiment_id) if s.experiment_id else None
        arm = None
        if experiment is not None and version is not None:
            if experiment.baseline_version_id == version.id:
                arm = "Baseline"
            else:
                arm = arm_labels.get((experiment.id, version.id))
        reads.append(_session_read(
            s, coffees[s.coffee_id], bag, version, recipe, experiment, arm, reviews.get(s.id),
            deducted.get(s.consumption_event_id, 0), steps.get(s.recipe_version_id, []),
        ))  # fmt: skip
    return reads


def _session_read(
    s: BrewSession,
    coffee: Coffee,
    bag: BagRead,
    version: Optional[RecipeVersion],
    recipe: Optional[Recipe],
    experiment: Optional[BrewExperiment],
    arm: Optional[str],
    review: Optional[BrewReview],
    deducted_mg: int,
    steps: list[StepRead],
) -> SessionRead:
    return SessionRead(
        id=s.id, status=s.status, coffee_id=s.coffee_id, coffee_name=coffee.name,
        roaster_name=bag.coffee.roaster_name,
        bag=BagContext(
            id=bag.id, status=bag.status, remaining_weight_mg=bag.remaining_weight_mg,
            purchased_weight_mg=bag.purchased_weight_mg,
            roast_date=bag.roast_date.isoformat() if bag.roast_date else None,
            freshness=bag.freshness,
        ),
        recipe_id=recipe.id if recipe else None, recipe_name=recipe.name if recipe else None,
        recipe_version_id=s.recipe_version_id,
        recipe_version_number=version.version_number if version else None,
        experiment_id=s.experiment_id, experiment_title=experiment.title if experiment else None,
        arm_label=arm, method=s.method, objective=s.objective, objective_text=s.objective_text,
        planned_dose_mg=s.planned_dose_mg, planned_water_mg=s.planned_water_mg,
        planned_temp_c=s.planned_temp_c, planned_grind_setting=s.planned_grind_setting,
        planned_time_s=s.planned_time_s, planned_ratio=ratio_text(s.planned_dose_mg, s.planned_water_mg),
        dose_mg=s.dose_mg, water_mg=s.water_mg, water_temp_c=s.water_temp_c,
        grind_setting=s.grind_setting, brew_time_s=s.brew_time_s,
        ratio=ratio_text(s.dose_mg, s.water_mg), brewer_id=s.brewer_id, grinder_id=s.grinder_id,
        filter_id=s.filter_id, brewer_name=s.brewer_name, grinder_name=s.grinder_name,
        filter_name=s.filter_name, water_note=s.water_note, observations=s.observations,
        brewed_at=s.brewed_at, roast_age_days=_roast_age(s.brewed_at, bag.roast_date),
        consumption_event_id=s.consumption_event_id,
        deducted_mg=deducted_mg,
        completed_at=s.completed_at, voided_at=s.voided_at, void_reason=s.void_reason,
        review=review_read(review) if review else None,
        steps=steps, created_at=s.created_at, updated_at=s.updated_at,
    )  # fmt: skip


def get_session(db: Session, session_id: int) -> BrewSession:
    s = db.get(BrewSession, session_id)
    if s is None:
        raise NotFoundError("Brew session")
    return s


@dataclass
class SessionQuery:
    coffee_id: Optional[int] = None
    bag_id: Optional[int] = None
    recipe_id: Optional[int] = None
    recipe_version_id: Optional[int] = None
    experiment_id: Optional[int] = None
    status: str = "completed"
    reviewed: Optional[bool] = None
    q: Optional[str] = None
    sort: str = "-brewed_at"
    limit: int = 50
    offset: int = 0


def list_sessions(db: Session, query: SessionQuery) -> tuple[list[SessionRead], int]:
    stmt = select(BrewSession)
    if query.status != "all":
        stmt = stmt.where(BrewSession.status == query.status)
    for column, value in (
        (BrewSession.coffee_id, query.coffee_id),
        (BrewSession.bag_id, query.bag_id),
        (BrewSession.recipe_version_id, query.recipe_version_id),
        (BrewSession.experiment_id, query.experiment_id),
    ):
        if value is not None:
            stmt = stmt.where(column == value)
    if query.recipe_id is not None:
        stmt = stmt.where(
            BrewSession.recipe_version_id.in_(
                select(RecipeVersion.id).where(RecipeVersion.recipe_id == query.recipe_id)
            )
        )
    if query.reviewed is not None:
        has = exists_in(BrewReview,BrewReview.session_id == BrewSession.id)
        stmt = stmt.where(has if query.reviewed else ~has)
    if query.q:
        for word in query.q.split()[:8]:
            like = _escape_like(word)
            stmt = stmt.where(
                or_(
                    BrewSession.coffee_id.in_(select(Coffee.id).where(Coffee.name.ilike(like, escape="\\"))),
                    BrewSession.recipe_version_id.in_(
                        select(RecipeVersion.id)
                        .join(Recipe, Recipe.id == RecipeVersion.recipe_id)
                        .where(Recipe.name.ilike(like, escape="\\"))
                    ),
                    BrewSession.observations.ilike(like, escape="\\"),
                    BrewSession.objective_text.ilike(like, escape="\\"),
                    exists_in(BrewReview,
                        BrewReview.session_id == BrewSession.id,
                        or_(
                            BrewReview.notes.ilike(like, escape="\\"),
                            BrewReview.observed_notes.ilike(like, escape="\\"),
                        ),
                    ),
                )
            )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    if query.sort.lstrip("-") == "enjoyment":
        enjoyment = (
            select(BrewReview.enjoyment).where(BrewReview.session_id == BrewSession.id).scalar_subquery()
        )
        order = [enjoyment.is_(None), enjoyment.desc() if query.sort.startswith("-") else enjoyment.asc()]
    else:
        order = [BrewSession.brewed_at.desc() if query.sort.startswith("-") else BrewSession.brewed_at.asc()]
    rows = db.scalars(stmt.order_by(*order, BrewSession.id.desc()).limit(query.limit).offset(query.offset))
    return [session_read(db, s) for s in rows], total


# --- create / update / delete drafts -----------------------------------------


def _check_brewed_at(value: Optional[datetime]) -> datetime:
    now = clock.utcnow()
    if value is None:
        return now
    if value > now + ledger.MAX_FUTURE:
        raise DomainValidationError(
            [ledger.field_error("brewed_at", "date_in_future", "Brew time is too far in the future.")]
        )
    return value


def _active_bag(db: Session, bag_id: int):
    bag = db.get(CoffeeBag, bag_id)
    if bag is None:
        raise DomainValidationError([ledger.field_error("bag_id", "bag_not_found", "Bag not found.")])
    ledger.assert_accepts_events(bag)
    return bag


def _experiment_arm(db: Session, experiment_id: int, coffee_id: int, version_id: Optional[int]) -> BrewExperiment:
    exp = db.get(BrewExperiment, experiment_id)
    if exp is None:
        raise DomainValidationError(
            [ledger.field_error("experiment_id", "experiment_not_found", "Experiment not found.")]
        )
    if exp.coffee_id != coffee_id:
        raise ConflictError("experiment_other_coffee", "That experiment is for a different coffee.")
    if exp.status != "active":
        raise ConflictError("experiment_concluded", "That experiment is concluded.")
    arms = {exp.baseline_version_id} | set(
        db.scalars(select(ExperimentVariant.recipe_version_id).where(ExperimentVariant.experiment_id == exp.id))
    )
    if version_id not in arms:
        raise DomainValidationError(
            [ledger.field_error("recipe_version_id", "not_an_experiment_arm", "Brew the baseline or one of the experiment's variations.")]
        )
    return exp


def _create(
    db: Session, data: SessionCreate, *, public_id: Optional[str] = None, equipment_snapshot: bool = False
) -> SessionRead:
    """``equipment_snapshot``: the equipment was chosen when the brew happened (a synced
    mobile brew), so an item archived since is accepted like an inherited one."""
    bag = _active_bag(db, data.bag_id)
    given = data.model_fields_set
    values: dict[str, Any] = {k: getattr(data, k) for k in _PLANNED}
    inherited: dict[str, Any] = {}
    method = data.method
    if data.recipe_version_id is not None:
        version = get_version(db, data.recipe_version_id)
        recipe = db.get(Recipe, version.recipe_id)
        if recipe.coffee_id is not None and recipe.coffee_id != bag.coffee_id:
            raise ConflictError("recipe_other_coffee", "That recipe belongs to a different coffee.")
        for planned, source in _FROM_VERSION.items():
            if planned not in given:
                values[planned] = getattr(version, source)
        for slot in _EQUIPMENT:
            inherited[slot] = getattr(version, slot)
            inherited[slot.replace("_id", "_name")] = getattr(version, slot.replace("_id", "_name"))
        if data.water_note is None and "water_note" not in given:
            values["water_note"] = version.water_note
        method = method or recipe.method
    objective, objective_text = data.objective, data.objective_text
    if data.experiment_id is not None:
        exp = _experiment_arm(db, data.experiment_id, bag.coffee_id, data.recipe_version_id)
        if objective is None:
            objective, objective_text = exp.objective, exp.objective_text
    if (objective in ("tasting_note", "custom")) != (objective_text is not None) and objective is not None:
        raise DomainValidationError(
            [ledger.field_error("objective_text", "objective_text_required", "A tasting-note or custom objective needs a text.")]
        )
    if objective is None and objective_text is not None:
        raise DomainValidationError(
            [ledger.field_error("objective_text", "objective_text_not_applicable", "Choose an objective first.")]
        )
    equipment = {slot: getattr(data, slot) if slot in given else inherited.get(slot) for slot in _EQUIPMENT}
    if equipment_snapshot:
        inherited.update(equipment)
    names = resolve_equipment(db, equipment, inherited=inherited)
    now = clock.utcnow()
    session = BrewSession(
        coffee_id=bag.coffee_id, bag_id=bag.id, recipe_version_id=data.recipe_version_id,
        experiment_id=data.experiment_id, status="draft", method=method or "pour_over",
        objective=objective, objective_text=objective_text,
        brewed_at=_check_brewed_at(data.brewed_at), observations=data.observations,
        water_note=values.pop("water_note", data.water_note),
        created_at=now, updated_at=now, **values, **equipment, **names,
    )  # fmt: skip
    if public_id is not None:
        session.public_id = public_id
    db.add(session)
    db.flush()
    return session_read(db, session)


def create_session(db: Session, key: str, data: SessionCreate) -> Response:
    return run_idempotent(
        db, key=key, operation="brew.create", path={}, body=data, status_code=201,
        handler=lambda: _create(db, data),
    )  # fmt: skip


def update_session(db: Session, session_id: int, data: SessionUpdate) -> SessionRead:
    changes = data.model_dump(exclude_unset=True)
    with write_transaction(db):
        s = get_session(db, session_id)
        # A client may resend the whole form: unchanged values are not edits.
        changes = {k: v for k, v in changes.items() if getattr(s, k) != v}
        if s.status != "draft":
            locked = sorted(set(changes) - set(_ACTUALS))
            if locked:
                raise ConflictError(
                    "session_locked",
                    "A completed brew keeps its bag, dose, planned values and time; "
                    "correct the dose or void the brew instead.",
                )
            if s.status == "voided" and set(changes) - {"observations", "water_note"}:
                raise ConflictError("session_voided", "A voided brew only accepts notes.")
        if "bag_id" in changes and changes["bag_id"] != s.bag_id:
            bag = _active_bag(db, changes["bag_id"])
            if bag.coffee_id != s.coffee_id:
                raise ConflictError("bag_other_coffee", "Choose a bag of the same coffee.")
        if "brewed_at" in changes:
            changes["brewed_at"] = _check_brewed_at(changes["brewed_at"])
        if any(slot in changes for slot in _EQUIPMENT):
            current = {slot: getattr(s, slot) for slot in _EQUIPMENT}
            current.update({slot.replace("_id", "_name"): getattr(s, slot.replace("_id", "_name")) for slot in _EQUIPMENT})
            merged = {slot: changes.get(slot, current[slot]) for slot in _EQUIPMENT}
            changes.update(resolve_equipment(db, merged, inherited=current))
        for name, value in changes.items():
            setattr(s, name, value)
        s.updated_at = clock.utcnow()
        db.flush()
    return session_read(db, get_session(db, session_id))


def delete_session(db: Session, session_id: int) -> None:
    with write_transaction(db):  # the status check and the delete see the same state
        s = get_session(db, session_id)
        if s.status != "draft":
            raise ConflictError(
                "session_not_draft", "Only an unfinished draft can be deleted; void a completed brew."
            )
        db.delete(s)
        db.flush()


# --- ledger-changing use cases ------------------------------------------------


def _result(db: Session, s: BrewSession, events: list[InventoryEvent], warnings=()) -> SessionResult:
    db.flush()
    return SessionResult(
        session=session_read(db, s),
        bag_remaining_weight_mg=ledger.bag_remaining_mg(db, s.bag_id),
        inventory_event_ids=[e.id for e in events],
        warnings=list(warnings),
    )


def _state_error(s: BrewSession, wanted: str) -> ConflictError:
    if s.status == "voided":
        return ConflictError("session_voided", "This brew was voided; its stock was already restored.")
    if s.status == "completed":
        return ConflictError(
            "session_already_completed",
            "This brew is already completed and its coffee deducted.",
        )
    return ConflictError("session_not_completed", f"Only a completed brew can be {wanted}.")


def _complete(db: Session, session_id: int, data: SessionComplete) -> SessionResult:
    s = get_session(db, session_id)
    if s.status != "draft":
        raise _state_error(s, "completed")
    given = data.model_fields_set
    brewed_at = _check_brewed_at(data.brewed_at) if "brewed_at" in given else s.brewed_at
    event = ledger.record_consumption(
        db, s.bag_id, data.dose_mg, reason=f"Brew session #{s.id}", occurred_at=brewed_at
    )
    current = {slot: getattr(s, slot) for slot in _EQUIPMENT}
    current.update({slot.replace("_id", "_name"): getattr(s, slot.replace("_id", "_name")) for slot in _EQUIPMENT})
    for name in _ACTUALS:
        if name in given:
            setattr(s, name, getattr(data, name))
    names = resolve_equipment(db, {slot: getattr(s, slot) for slot in _EQUIPMENT}, inherited=current)
    for name, value in names.items():
        setattr(s, name, value)
    now = clock.utcnow()
    s.dose_mg = data.dose_mg
    s.brewed_at = brewed_at
    s.status = "completed"
    s.completed_at = now
    s.consumption_event_id = event.id
    s.updated_at = now
    warnings = []
    if s.planned_dose_mg and s.planned_dose_mg != data.dose_mg:
        warnings.append(
            ResponseWarning(code="dose_differs_from_plan", detail="The actual dose differs from the planned dose.")
        )
    return _result(db, s, [event], warnings)


def complete_session(db: Session, key: str, session_id: int, data: SessionComplete) -> Response:
    return run_idempotent(
        db, key=key, operation="brew.complete", path={"session_id": session_id}, body=data,
        status_code=200, handler=lambda: _complete(db, session_id, data),
    )  # fmt: skip


def record_completed_brew(
    db: Session, create: SessionCreate, completion: SessionComplete, *, public_id: Optional[str] = None
) -> BrewSession:
    """Record a brew that already happened: create its session and complete it, writing its
    one consumption event, inside the caller's write transaction.

    Equipment counts as chosen when the brew happened, so an item archived since is accepted.
    """
    read = _create(db, create, public_id=public_id, equipment_snapshot=True)
    _complete(db, read.id, completion)
    return db.get(BrewSession, read.id)


def _grant(db: Session, s: BrewSession) -> None:
    """Allow exactly one correction of this brew's consumption event (database-enforced)."""
    db.execute(
        insert(BrewCorrectionGrant).values(event_id=s.consumption_event_id, workspace_id=s.workspace_id)
    )


def _correct(db: Session, session_id: int, data: DoseCorrection) -> SessionResult:
    s = get_session(db, session_id)
    if s.status != "completed":
        raise _state_error(s, "corrected")
    delta = s.dose_mg - data.dose_mg  # positive returns coffee to the bag
    if delta == 0:
        return _result(
            db, s, [], [ResponseWarning(code="no_change", detail="The dose already has this value; nothing was recorded.")]
        )
    _grant(db, s)
    event = ledger.record_correction(
        db, s.bag_id, s.consumption_event_id, delta, f"Brew session #{s.id}: {data.reason}"
    )
    s.dose_mg = data.dose_mg
    s.updated_at = clock.utcnow()
    return _result(db, s, [event])


def correct_dose(db: Session, key: str, session_id: int, data: DoseCorrection) -> Response:
    return run_idempotent(
        db, key=key, operation="brew.correct_dose", path={"session_id": session_id}, body=data,
        status_code=200, handler=lambda: _correct(db, session_id, data),
    )  # fmt: skip


def _void(db: Session, session_id: int, data: SessionVoid) -> SessionResult:
    s = get_session(db, session_id)
    if s.status != "completed":
        raise _state_error(s, "voided")
    reason = f"Brew session #{s.id} voided" + (f": {data.reason}" if data.reason else "")
    _grant(db, s)
    event = ledger.record_correction(db, s.bag_id, s.consumption_event_id, s.dose_mg, reason)
    now = clock.utcnow()
    s.status = "voided"
    s.voided_at = now
    s.void_reason = data.reason
    s.updated_at = now
    return _result(db, s, [event])


def void_session(db: Session, key: str, session_id: int, data: SessionVoid) -> Response:
    return run_idempotent(
        db, key=key, operation="brew.void", path={"session_id": session_id}, body=data,
        status_code=200, handler=lambda: _void(db, session_id, data),
    )  # fmt: skip


# --- reviews -----------------------------------------------------------------


def put_review(db: Session, session_id: int, data: ReviewIn) -> ReviewRead:
    with write_transaction(db):
        result = put_review_in_transaction(db, session_id, data)
    return result


def put_review_in_transaction(db: Session, session_id: int, data: ReviewIn) -> ReviewRead:
    """Create or replace a completed brew's review inside the caller's write transaction."""
    s = get_session(db, session_id)
    if s.status != "completed":
        raise ConflictError("review_requires_completed", "Only a completed brew can be reviewed.")
    other_id = data.compared_to_session_id
    if other_id is not None:
        other = db.get(BrewSession, other_id)
        if other is None or other.status == "draft" or other_id == session_id:
            raise DomainValidationError(
                [ledger.field_error("compared_to_session_id", "invalid_comparison", "Compare with another completed brew.")]
            )
    values = data.model_dump()
    values["observed_notes"] = json.dumps(values["observed_notes"], ensure_ascii=False)
    review = db.get(BrewReview, session_id)
    now = clock.utcnow()
    if review is None:
        review = BrewReview(session_id=session_id, created_at=now)
        db.add(review)
    for name, value in values.items():
        setattr(review, name, value)
    review.updated_at = now
    db.flush()
    return review_read(review)


def delete_review(db: Session, session_id: int) -> None:
    get_session(db, session_id)
    review = db.get(BrewReview, session_id)
    if review is not None:
        db.delete(review)
        commit(db)
