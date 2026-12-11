"""Mobile operations: explicit, typed, idempotent (docs/sync.md section 4).

Batch semantics: operations are processed in order, each in its OWN write transaction
(workspace lock). A failed operation never undoes an earlier one, and a later operation
that depends on a failed or deferred one is itself deferred (``retry``). The response
lists one result per operation, in order.

Durability and idempotency: the outcome of an operation is stored in ``sync_operation``
keyed by ``(workspace, op_id)`` in the SAME transaction as its effect (or, for a
rejection, in a transaction of its own). A retry with the same id and the same content
returns the stored result (``replayed: true``) and changes nothing; the same id with
different content is refused (``op_id_reused``, not stored). Only transient answers are
not stored (``retry``: a referenced entity is unknown so far, the database is busy), so
their retry runs the operation for real.

Outcomes: ``applied``; ``recorded_with_conflict`` (the observation is durable, the
inventory change was refused, user action needed); ``conflict`` (nothing changed:
stale revision, deleted entity, insufficient stock on resolution, ...); ``rejected``
(invalid; nothing changed); ``retry`` (transient; nothing stored).
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import date, datetime
from typing import Any, Callable, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brewing import service as brewing
from app.brewing.models import BrewSession, Recipe, RecipeVersion
from app.brewing.schemas import PreferredSet
from app.core import clock
from app.core.errors import AppError, ConflictError, DatabaseBusyError, DomainValidationError, NotFoundError, guarded
from app.db.ownership import bound_workspace
from app.db.session import read_snapshot, write_transaction
from app.inventory import service as inventory
from app.inventory.models import CoffeeBag
from app.inventory.schemas import BagCreate, BagUpdate
from app.library import service as library
from app.library.models import Coffee, Roaster
from app.library.schemas import CoffeeCreate, CoffeeUpdate, RoasterCreate
from app.sync import feed, observations, serialize, templates
from app.sync.models import MAX_JSON, BrewObservation, RecipeFavorite, SyncChange, SyncOperation
from app.sync.observations import BrewIn, Missing, QuickReviewIn, ResolveIn, find
from app.sync.schemas import Uuid

logger = logging.getLogger(__name__)


class _P(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RoasterNew(_P):
    id: Uuid
    name: str = Field(min_length=1, max_length=200)
    country: Optional[str] = Field(default=None, max_length=200)
    city: Optional[str] = Field(default=None, max_length=200)


class RoasterChoice(_P):
    """Exactly one: an existing roaster (``id``) or an explicit new one (``create``)."""

    id: Optional[Uuid] = None
    create: Optional[RoasterNew] = None

    @model_validator(mode="after")
    def _one(self) -> "RoasterChoice":
        if (self.id is None) == (self.create is None):
            raise ValueError("give exactly one of id or create")
        return self


class BagNew(_P):
    id: Uuid
    purchased_weight_mg: int = Field(ge=1, le=50_000_000)
    purchased_on: Optional[date] = None
    roast_date: Optional[date] = None
    opened_on: Optional[date] = None
    rest_days: Optional[int] = Field(default=None, ge=0, le=365)
    price: Optional[str] = Field(default=None, max_length=32)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    notes: Optional[str] = Field(default=None, min_length=1, max_length=4000)


_COFFEE_FIELDS = ("country", "region", "variety", "process", "roast_level", "personal_notes")


class RegisterCoffee(_P):
    coffee_id: Uuid
    name: str = Field(min_length=1, max_length=200)
    roaster: Optional[RoasterChoice] = None
    country: Optional[str] = None
    region: Optional[str] = None
    variety: Optional[str] = None
    process: Optional[str] = None
    roast_level: Optional[str] = None
    personal_notes: Optional[str] = None
    tasting_notes: list[str] = Field(default_factory=list, max_length=20)
    is_favorite: bool = False
    bag: Optional[BagNew] = None


class RegisterBag(_P):
    coffee_id: Uuid
    bag: BagNew


class CoffeeChanges(_P):
    name: Optional[str] = None
    country: Optional[str] = None
    region: Optional[str] = None
    variety: Optional[str] = None
    process: Optional[str] = None
    roast_level: Optional[str] = None
    personal_notes: Optional[str] = None
    enjoyment_rating: Optional[int] = None
    repurchase: Optional[Literal["yes", "maybe", "no"]] = None
    is_favorite: Optional[bool] = None
    tasting_notes: Optional[list[str]] = None
    archived: Optional[bool] = None


def _check_base(base: BaseModel, changes: BaseModel) -> None:
    missing = changes.model_fields_set - base.model_fields_set
    if missing:
        raise ValueError(f"base must give the prior value of every changed field (missing: {', '.join(sorted(missing))})")
    if not changes.model_fields_set:
        raise ValueError("changes is empty")


class UpdateCoffee(_P):
    """Per-field compare-and-set: ``base`` holds the value the client last had for each field
    it changes. A field changed on the server meanwhile (to something else) is a conflict;
    any other server change (stock, other fields, child rows) merges."""

    coffee_id: Uuid
    base: CoffeeChanges
    changes: CoffeeChanges

    @model_validator(mode="after")
    def _based(self) -> "UpdateCoffee":
        _check_base(self.base, self.changes)
        return self


class BagChanges(_P):
    purchased_on: Optional[date] = None
    roast_date: Optional[date] = None
    opened_on: Optional[date] = None
    rest_days: Optional[int] = None
    notes: Optional[str] = None


class UpdateBag(_P):
    bag_id: Uuid
    base: BagChanges
    changes: BagChanges

    @model_validator(mode="after")
    def _based(self) -> "UpdateBag":
        _check_base(self.base, self.changes)
        return self


class ReviewBrew(_P):
    """Only the review fields sent change. With ``base`` (the value the client last had for
    every field it sends) the edit is a per-field compare-and-set, like coffee and bag edits:
    a field changed meanwhile on another device answers ``conflict``/``stale_revision`` with
    the current value and nothing is applied, so a note is never silently overwritten
    (owner decision, Phase 7D). Without ``base`` the fields are written as sent (7C clients)."""

    brew_id: Uuid
    review: QuickReviewIn
    base: Optional[QuickReviewIn] = None

    @model_validator(mode="after")
    def _based(self) -> "ReviewBrew":
        if self.base is not None:
            _check_base(self.base, self.review)
        return self


class SetFavorite(_P):
    template_id: Optional[str] = Field(default=None, min_length=1, max_length=64)
    recipe_id: Optional[Uuid] = None
    favorite: bool

    @model_validator(mode="after")
    def _one(self) -> "SetFavorite":
        if (self.template_id is None) == (self.recipe_id is None):
            raise ValueError("give exactly one of template_id or recipe_id")
        return self


class PreferredValue(_P):
    recipe_id: Optional[Uuid] = Field(default=None, description="null: no preference")
    recipe_version_id: Optional[Uuid] = None


class SetPreferred(_P):
    coffee_id: Uuid
    base: PreferredValue = Field(description="The preference the client last had.")
    recipe_id: Optional[Uuid] = Field(default=None, description="null clears the preference")
    recipe_version_id: Optional[Uuid] = None


class ResolveStock(ResolveIn):
    observation_id: Uuid


class Result(dict):
    """Handler result: outcome, entity (type, id), related [(type, id)], conflict."""


def _rev(db: Session, etype: str, public_id: str) -> Optional[int]:
    return db.scalar(select(SyncChange.rev).where(SyncChange.entity_type == etype, SyncChange.entity_public_id == public_id))


def _deleted(db: Session, etype: str, public_id: str) -> bool:
    return bool(db.scalar(select(SyncChange.deleted).where(
        SyncChange.entity_type == etype, SyncChange.entity_public_id == public_id)))


def _existing(db: Session, model: Any, etype: str, public_id: str, what: str) -> Any:
    try:
        return find(db, model, public_id, what)
    except Missing:
        if _deleted(db, etype, public_id):
            raise ConflictError("entity_deleted", f"The {what} was deleted on the server.") from None
        raise


def _norm(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return [_norm(v) for v in value]
    return value


def _stale(etype: str, public_id: str, current: dict, base: dict, new: dict) -> Optional[Result]:
    """Fields whose server value is neither the client's base nor its requested value: a
    concurrent change of the same field. Nothing is applied; the user decides."""
    fields = sorted(f for f in new if _norm(current[f]) not in (_norm(base[f]), _norm(new[f])))
    if not fields:
        return None
    return Result(outcome="conflict", entity=(etype, public_id), conflict={
        "type": "stale_revision", "fields": fields,
        "current": {f: _norm(current[f]) for f in fields}, "base": {f: base[f] for f in fields},
        "resolutions": ["reapply_with_current_as_base", "discard_local_change"],
    })


def _current(db: Session, etype: str, public_id: str) -> dict:
    return serialize.load(db, etype, [public_id])[public_id]


def _taken(db: Session, model: Any, public_id: str) -> None:
    if db.scalar(select(model.id).where(model.public_id == public_id)) is not None:
        raise ConflictError("already_exists", "An entity with this id already exists.")


def _bag(db: Session, coffee: Coffee, b: BagNew) -> CoffeeBag:
    _taken(db, CoffeeBag, b.id)
    data = BagCreate.model_validate(b.model_dump(mode="json", exclude={"id"}, exclude_none=True))
    result = inventory.create_bag_in_transaction(db, coffee.id, data, public_id=b.id)
    return db.get(CoffeeBag, result.bag.id)


def register_coffee(db: Session, p: RegisterCoffee) -> Result:
    _taken(db, Coffee, p.coffee_id)
    related = []
    roaster_id = None
    if p.roaster is not None and p.roaster.id is not None:
        roaster_id = _existing(db, Roaster, "roaster", p.roaster.id, "roaster").id
    elif p.roaster is not None:
        new = p.roaster.create
        _taken(db, Roaster, new.id)
        roaster, _ = library.create_roaster(db, RoasterCreate(name=new.name, country=new.country, city=new.city),
                                            public_id=new.id, commit_now=False)
        roaster_id = roaster.id
        related.append(("roaster", roaster.public_id))
    fields = {k: getattr(p, k) for k in _COFFEE_FIELDS if getattr(p, k) is not None}
    data = CoffeeCreate(name=p.name, roaster_id=roaster_id, is_favorite=p.is_favorite,
                        tasting_notes=p.tasting_notes or None, **fields)
    coffee, _ = library.create_coffee(db, data, public_id=p.coffee_id, commit_now=False)
    if p.bag is not None:
        related.append(("bag", _bag(db, coffee, p.bag).public_id))
    return Result(outcome="applied", entity=("coffee", coffee.public_id), related=related)


def register_bag(db: Session, p: RegisterBag) -> Result:
    coffee = _existing(db, Coffee, "coffee", p.coffee_id, "coffee")
    return Result(outcome="applied", entity=("bag", _bag(db, coffee, p.bag).public_id))


def update_coffee(db: Session, p: UpdateCoffee) -> Result:
    coffee = _existing(db, Coffee, "coffee", p.coffee_id, "coffee")
    current = _current(db, "coffee", coffee.public_id)
    current["archived"] = current["archived_at"] is not None
    stale = _stale("coffee", coffee.public_id, current, p.base.model_dump(mode="json"),
                   p.changes.model_dump(mode="json", exclude_unset=True))
    if stale:
        return stale
    changes = p.changes.model_dump(exclude_unset=True)
    archived = changes.pop("archived", None)
    if changes:
        library.update_coffee(db, coffee.id, CoffeeUpdate(**changes), commit_now=False)
    if archived is True:
        library.archive_coffee(db, coffee.id, commit_now=False)
    elif archived is False:
        library.restore_coffee(db, coffee.id, commit_now=False)
    return Result(outcome="applied", entity=("coffee", coffee.public_id))


def update_bag(db: Session, p: UpdateBag) -> Result:
    bag = _existing(db, CoffeeBag, "bag", p.bag_id, "bag")
    stale = _stale("bag", bag.public_id, _current(db, "bag", bag.public_id), p.base.model_dump(mode="json"),
                   p.changes.model_dump(mode="json", exclude_unset=True))
    if stale:
        return stale
    changes = p.changes.model_dump(exclude_unset=True)
    if changes:
        inventory.update_bag_in_transaction(db, bag.id, BagUpdate.model_validate(
            p.changes.model_dump(mode="json", exclude_unset=True)))
    return Result(outcome="applied", entity=("bag", bag.public_id))


def complete_brew(db: Session, p: BrewIn) -> Result:
    r = observations.record_brew(db, p)
    return Result(outcome=r["outcome"], entity=(r["entity_type"], r["entity"]), conflict=r["conflict"])


def _current_review(db: Session, etype: str, public_id: str) -> dict:
    """The review as the client sees it in the feed, in ``QuickReviewIn`` field names."""
    data = _current(db, etype, public_id)
    if etype == "brew":
        r = data["review"] or {}
        return {"enjoyment": r.get("enjoyment"), "rating_5": r.get("rating_5"),
                "observed_notes": r.get("observed_notes") or [], "notes": r.get("notes")}
    return {"enjoyment": data["enjoyment"], "rating_5": data["rating_5"], "observed_notes": data["tags"],
            "notes": data["note"]}


def _review_conflict(db: Session, etype: str, public_id: str, p: ReviewBrew) -> Optional[Result]:
    if p.base is None:
        return None
    return _stale(etype, public_id, _current_review(db, etype, public_id), p.base.model_dump(mode="json"),
                  p.review.model_dump(mode="json", exclude_unset=True))


def review_brew(db: Session, p: ReviewBrew) -> Result:
    session = db.scalar(select(BrewSession).where(BrewSession.public_id == p.brew_id))
    if session is not None:
        if session.status != "completed":
            raise ConflictError("review_requires_completed", "Only a completed brew can be reviewed.")
        stale = _review_conflict(db, "brew", session.public_id, p)
        if stale:
            return stale
        observations._review(db, session, p.review.model_dump(exclude_unset=True))
        return Result(outcome="applied", entity=("brew", session.public_id))
    obs = _existing(db, BrewObservation, "brew_observation", p.brew_id, "brew")
    if obs.origin == "mobile":
        stale = _review_conflict(db, "brew_observation", obs.public_id, p)
        if stale:
            return stale
    observations.review_observation(db, obs, p.review)
    return Result(outcome="applied", entity=("brew_observation", obs.public_id))


def set_recipe_favorite(db: Session, p: SetFavorite) -> Result:
    if p.template_id is not None:
        if not templates.known(p.template_id):
            raise DomainValidationError([{"in": "body", "field": "template_id", "code": "unknown_template",
                                          "message": "This recipe template is not in the registry."}])
        where = RecipeFavorite.template_id == p.template_id
        target: dict[str, Any] = {"template_id": p.template_id}
    else:
        recipe = _existing(db, Recipe, "recipe", p.recipe_id, "recipe")
        where = RecipeFavorite.recipe_id == recipe.id
        target = {"recipe_id": recipe.id}
    current = db.scalar(select(RecipeFavorite).where(where))
    if p.favorite and current is None:
        current = RecipeFavorite(**target, created_at=clock.utcnow())
        db.add(current)
        db.flush()
    elif not p.favorite and current is not None:
        db.delete(current)
        db.flush()
    if current is None:
        return Result(outcome="applied", entity=None)
    return Result(outcome="applied", entity=("recipe_favorite", current.public_id))


def set_preferred_recipe(db: Session, p: SetPreferred) -> Result:
    coffee = _existing(db, Coffee, "coffee", p.coffee_id, "coffee")
    pref = _current(db, "coffee", coffee.public_id)["preferred_recipe"] or {}
    now = {"preferred": [pref.get("recipe_id"), pref.get("recipe_version_id")]}
    stale = _stale("coffee", coffee.public_id, now, {"preferred": [p.base.recipe_id, p.base.recipe_version_id]},
                   {"preferred": [p.recipe_id, p.recipe_version_id]})
    if stale:
        return stale
    if p.recipe_id is None:
        brewing.clear_preferred(db, coffee.id, commit_now=False)
    else:
        recipe = _existing(db, Recipe, "recipe", p.recipe_id, "recipe")
        version = None if p.recipe_version_id is None else _existing(
            db, RecipeVersion, "recipe_version", p.recipe_version_id, "recipe_version")
        brewing.set_preferred(db, coffee.id, PreferredSet(recipe_id=recipe.id, recipe_version_id=None if version is None
                                                          else version.id), commit_now=False)
    return Result(outcome="applied", entity=("coffee", coffee.public_id))


def resolve_stock_conflict(db: Session, p: ResolveStock) -> Result:
    obs = _existing(db, BrewObservation, "brew_observation", p.observation_id, "brew")
    r = observations.resolve(db, obs, ResolveIn(**p.model_dump(exclude={"observation_id"})))
    return Result(outcome=r["outcome"], entity=(r["entity_type"], r["entity"]), conflict=r["conflict"],
                  related=r["related"])


HANDLERS: dict[str, tuple[type[BaseModel], Callable[[Session, Any], Result]]] = {
    "register_coffee": (RegisterCoffee, register_coffee),
    "register_bag": (RegisterBag, register_bag),
    "update_coffee": (UpdateCoffee, update_coffee),
    "update_bag": (UpdateBag, update_bag),
    "complete_brew": (BrewIn, complete_brew),
    "review_brew": (ReviewBrew, review_brew),
    "set_recipe_favorite": (SetFavorite, set_recipe_favorite),
    "set_preferred_recipe": (SetPreferred, set_preferred_recipe),
    "resolve_stock_conflict": (ResolveStock, resolve_stock_conflict),
}


# --- envelope ------------------------------------------------------------------------------


def request_hash(op_type: str, payload: dict) -> str:
    canonical = json.dumps({"type": op_type, "payload": payload}, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def canonical_op_id(value: str) -> Optional[str]:
    try:
        u = uuid.UUID(value)
    except (ValueError, AttributeError):
        return None
    text = str(u)
    return text if text == value.lower() and u.int not in (0, (1 << 128) - 1) else None


def _ref(db: Session, pair: Optional[tuple[str, str]]) -> Optional[dict]:
    if pair is None:
        return None
    etype, pid = pair
    return {"type": etype, "id": pid, "rev": _rev(db, etype, pid)}


def _fields(exc: ValidationError) -> list[dict]:
    out = []
    for e in exc.errors()[:20]:
        loc = ".".join(str(x) for x in e["loc"] if isinstance(x, (str, int)))[:120]
        out.append({"field": loc or "(payload)", "code": e["type"][:60], "message": str(e["msg"])[:200]})
    return out


def _error_result(op_id: str, op_type: str, exc: AppError) -> dict:
    if isinstance(exc, ConflictError):
        outcome = "conflict"
        if exc.code == "integrity_conflict":  # a client-chosen id that is already taken elsewhere
            outcome, exc = "rejected", ConflictError("id_unavailable", "This id cannot be used; generate a new one.")
    else:
        outcome = "rejected"
    return {"op_id": op_id, "type": op_type, "outcome": outcome,
            "error": {"code": exc.code, "detail": exc.detail, "fields": exc.errors}}


MAX_RESULT_JSON = MAX_JSON * 2  # ck_sync_operation_result_json_length


def _result_json(result: dict) -> str:
    """The stored result must fit its column; a conflict too large to keep drops its copy of
    the server's current values (the client refetches them from the feed)."""
    text = json.dumps(result, separators=(",", ":"), ensure_ascii=False, default=str)
    if len(text) > MAX_RESULT_JSON and isinstance(result.get("conflict"), dict):
        result["conflict"] = {**result["conflict"], "current": None, "current_omitted": True}
        text = json.dumps(result, separators=(",", ":"), ensure_ascii=False, default=str)
    return text


def _store(db: Session, op_id: str, op_type: str, digest: str, device_ref: int, result: dict) -> None:
    db.add(SyncOperation(op_id=op_id, device_ref=device_ref, op_type=op_type, request_hash=digest,
                         outcome=result["outcome"], result_json=_result_json(result), created_at=clock.utcnow()))
    db.flush()


def _replay(db: Session, op_id: str, op_type: str, digest: str) -> Optional[dict]:
    stored = db.get(SyncOperation, (bound_workspace(db), op_id))
    if stored is None:
        return None
    if stored.request_hash != digest:
        return {"op_id": op_id, "type": op_type, "outcome": "rejected",
                "error": {"code": "op_id_reused", "detail": "This operation id was already used for different content."}}
    return {**json.loads(stored.result_json), "replayed": True}


def _run_one(db: Session, device_ref: int, op_id: str, op_type: str, payload: dict) -> dict:
    digest = request_hash(op_type, payload)
    try:
        with write_transaction(db):
            replay = _replay(db, op_id, op_type, digest)
            if replay is not None:
                return replay
            spec = HANDLERS.get(op_type)
            if spec is None:
                result = {"op_id": op_id, "type": op_type, "outcome": "rejected",
                          "error": {"code": "unknown_operation", "detail": "This operation type is not supported."}}
            else:
                model, handler = spec
                try:
                    parsed = model.model_validate(payload)
                except ValidationError as exc:
                    result = {"op_id": op_id, "type": op_type, "outcome": "rejected",
                              "error": {"code": "validation_failed", "detail": "The operation payload is invalid.",
                                        "fields": _fields(exc)}}
                else:
                    with guarded(db):
                        r = handler(db, parsed)
                    result = {"op_id": op_id, "type": op_type, "outcome": r["outcome"],
                              "entity": _ref(db, r.get("entity")),
                              "related": [_ref(db, x) for x in r.get("related", [])],
                              "conflict": r.get("conflict")}
            _store(db, op_id, op_type, digest, device_ref, result)
            return result
    except Missing as exc:
        return {"op_id": op_id, "type": op_type, "outcome": "retry", "retry_after_s": 30,
                "error": {"code": "missing_dependency", "detail": str(exc)}}
    except NotFoundError as exc:
        return {"op_id": op_id, "type": op_type, "outcome": "retry", "retry_after_s": 30,
                "error": {"code": "missing_dependency", "detail": exc.detail}}
    except DatabaseBusyError:
        return {"op_id": op_id, "type": op_type, "outcome": "retry", "retry_after_s": 1,
                "error": {"code": "database_busy", "detail": "The database is busy; retry shortly."}}
    except ValidationError as exc:  # a domain schema refused a value the envelope let through
        failure: AppError = DomainValidationError(_fields(exc))
    except AppError as exc:
        failure = exc
    # The effect rolled back; record the refusal durably in a transaction of its own.
    result = _error_result(op_id, op_type, failure)
    try:
        with write_transaction(db):
            replay = _replay(db, op_id, op_type, digest)
            if replay is not None:  # a concurrent identical request stored first
                return replay
            _store(db, op_id, op_type, digest, device_ref, result)
    except DatabaseBusyError:
        return {"op_id": op_id, "type": op_type, "outcome": "retry", "retry_after_s": 1,
                "error": {"code": "database_busy", "detail": "The database is busy; retry shortly."}}
    return result


def process(db: Session, device_id: str, label: Optional[str], ops: list) -> dict:
    with write_transaction(db):
        device_ref = feed.touch_device(db, device_id, label)
    results: list[dict] = []
    seen: set[str] = set()
    for op in ops:
        op_id = canonical_op_id(op.op_id)
        if op_id is None:
            results.append({"op_id": op.op_id[:64], "type": op.type, "outcome": "rejected",
                            "error": {"code": "op_id_invalid", "detail": "op_id must be a lowercase canonical UUID."}})
            continue
        if op_id in seen:
            results.append({"op_id": op_id, "type": op.type, "outcome": "rejected",
                            "error": {"code": "duplicate_in_batch", "detail": "The same op_id appears twice in this batch."}})
            continue
        seen.add(op_id)
        results.append(_run_one(db, device_ref, op_id, op.type, op.payload))
    read_snapshot(db)
    last, _, _ = feed.state(db)
    db.rollback()
    return {"results": results, "server_rev": last}
