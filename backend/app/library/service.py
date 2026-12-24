"""Library business rules. Sync functions over a Session; one transaction per call.

Text matching note: SQLite's LIKE and lower() are case-insensitive for ASCII
only. Non-ASCII letters match exactly (e.g. 'É' does not match 'é'); both
sides of equality filters go through func.lower so they at least agree.
"""

from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import Session, contains_eager, joinedload, selectinload

from app.db.ownership import exists_in
from app.brewing.models import BrewExperiment, Recipe
from app.core.clock import utcnow
from app.core.errors import (
    ConflictError,
    DomainValidationError,
    NotFoundError,
    commit,
    guarded,
)
from app.core.validation import escape_like as _escape_like
from app.inventory.models import CoffeeBag, InventoryEvent
from app.library.models import Coffee, CoffeeTastingNote, Roaster
from app.photos.service import primary_photos, storage_keys_for_coffee
from app.photos.storage import remove_quietly
from app.library.schemas import (
    CoffeeCreate,
    CoffeeUpdate,
    RoasterCreate,
    RoasterUpdate,
    ResponseWarning,
)

MAX_Q_LENGTH = 100
MAX_Q_TERMS = 8
NOTE_POSITION_SHIFT = 1000
UNUSUAL_YEAR_FLOOR = 2000
UNUSUAL_ALTITUDE_M = 3000

# Coffee fields that are plain columns written straight from request data.
_NON_COLUMN_COFFEE_FIELDS = {"tasting_notes", "is_wishlisted"}


# --- helpers ---------------------------------------------------------------


def _error(field: str, code: str, message: str, source: str = "body") -> dict[str, str]:
    return {"in": source, "field": field, "code": code, "message": message}


def _apply_columns(obj: Any, fields: dict[str, Any]) -> bool:
    """Set changed columns on obj; return True if anything changed."""
    changed = False
    for key, value in fields.items():
        if getattr(obj, key) != value:
            setattr(obj, key, value)
            changed = True
    return changed


def _split_q(q: Optional[str]) -> list[str]:
    tokens = (q or "").split()
    if len(tokens) > MAX_Q_TERMS:
        raise DomainValidationError(
            [
                _error(
                    "q",
                    "too_many_terms",
                    f"Use at most {MAX_Q_TERMS} search terms.",
                    source="query",
                )
            ]
        )
    return tokens


def _token_filters(
    tokens: list[str], columns: list[Any], extra: Any = None
) -> list[ColumnElement[bool]]:
    """AND over tokens; each token must match at least one column (OR)."""
    conditions: list[ColumnElement[bool]] = []
    for token in tokens:
        pattern = _escape_like(token)
        options = [col.ilike(pattern, escape="\\") for col in columns]
        if extra is not None:
            options.append(extra(pattern))
        conditions.append(or_(*options))
    return conditions


def _status_filter(model: Any, status: str) -> list[ColumnElement[bool]]:
    if status == "active":
        return [model.archived_at.is_(None)]
    if status == "archived":
        return [model.archived_at.is_not(None)]
    return []


def _order(sort: str, columns: dict[str, Any], model: Any) -> list[Any]:
    descending = sort.startswith("-")
    key = sort.lstrip("-")
    column = columns[key]
    ordered = column.desc() if descending else column.asc()
    if key in ("enjoyment_rating", "harvest_year"):
        # NULLs always last, regardless of direction.
        return [column.is_(None), ordered, model.id.asc()]
    return [ordered, model.id.asc()]


# --- roasters --------------------------------------------------------------


@dataclass
class RoasterQuery:
    q: Optional[str] = None
    country: Optional[str] = None
    is_favorite: Optional[bool] = None
    status: str = "active"
    sort: str = "name"
    limit: int = 50
    offset: int = 0


def _get_roaster(db: Session, roaster_id: int) -> Roaster:
    roaster = db.get(Roaster, roaster_id)
    if roaster is None:
        raise NotFoundError("Roaster")
    return roaster


def get_roaster(db: Session, roaster_id: int) -> Roaster:
    return _get_roaster(db, roaster_id)


def list_roasters(db: Session, query: RoasterQuery) -> tuple[list[Roaster], int]:
    conditions = _status_filter(Roaster, query.status)
    conditions += _token_filters(
        _split_q(query.q),
        [Roaster.name, Roaster.country, Roaster.city, Roaster.notes, Roaster.website],
    )
    if query.country and query.country.strip():
        conditions.append(func.lower(Roaster.country) == func.lower(query.country.strip()))
    if query.is_favorite is not None:
        conditions.append(Roaster.is_favorite.is_(query.is_favorite))

    ids = select(Roaster.id).where(*conditions)
    total = db.scalar(select(func.count()).select_from(ids.subquery())) or 0
    sort_columns = {
        "name": func.lower(Roaster.name),
        "created_at": Roaster.created_at,
        "updated_at": Roaster.updated_at,
    }
    items = db.scalars(
        select(Roaster)
        .where(*conditions)
        .order_by(*_order(query.sort, sort_columns, Roaster))
        .limit(query.limit)
        .offset(query.offset)
    ).all()
    return list(items), total


def _roaster_warnings(db: Session, roaster: Roaster, touched: Optional[set[str]]) -> list[ResponseWarning]:
    if touched is not None and "name" not in touched:
        return []
    existing_id = db.scalar(
        select(Roaster.id)
        .where(func.lower(Roaster.name) == func.lower(roaster.name), Roaster.id != roaster.id)
        .order_by(Roaster.id)
        .limit(1)
    )
    if existing_id is None:
        return []
    return [ResponseWarning(code="possible_duplicate", detail="A roaster with this name already exists.", existing_id=existing_id)]


def _finish(db: Session, commit_now: bool) -> None:
    """Commit (ordinary routes) or only flush (a caller composing several domain writes
    in one transaction, e.g. a sync operation inside ``write_transaction``)."""
    if commit_now:
        commit(db)
    else:
        db.flush()


def create_roaster(
    db: Session, data: RoasterCreate, *, public_id: Optional[str] = None, commit_now: bool = True
) -> tuple[Roaster, list[ResponseWarning]]:
    now = utcnow()
    roaster = Roaster(**data.model_dump(), created_at=now, updated_at=now)
    if public_id is not None:
        roaster.public_id = public_id
    with guarded(db):
        db.add(roaster)
        _finish(db, commit_now)
        warnings = _roaster_warnings(db, roaster, None)
    return roaster, warnings


def update_roaster(
    db: Session, roaster_id: int, data: RoasterUpdate
) -> tuple[Roaster, list[ResponseWarning]]:
    roaster = _get_roaster(db, roaster_id)
    fields = data.model_dump(exclude_unset=True)
    with guarded(db):
        if _apply_columns(roaster, fields):
            roaster.updated_at = utcnow()
        commit(db)
        warnings = _roaster_warnings(db, roaster, set(fields))
    return roaster, warnings


def _set_roaster_archived(db: Session, roaster_id: int, archived: bool) -> Roaster:
    roaster = _get_roaster(db, roaster_id)
    if archived and roaster.archived_at is None:
        roaster.archived_at = roaster.updated_at = utcnow()
    elif not archived and roaster.archived_at is not None:
        roaster.archived_at = None
        roaster.updated_at = utcnow()
    commit(db)
    return roaster


def archive_roaster(db: Session, roaster_id: int) -> Roaster:
    return _set_roaster_archived(db, roaster_id, True)


def restore_roaster(db: Session, roaster_id: int) -> Roaster:
    return _set_roaster_archived(db, roaster_id, False)


def delete_roaster(db: Session, roaster_id: int) -> None:
    roaster = _get_roaster(db, roaster_id)
    if db.scalar(select(exists_in(Coffee,Coffee.roaster_id == roaster_id))):
        raise ConflictError(
            "roaster_has_coffees", "This roaster still has coffees; archive it instead."
        )
    db.delete(roaster)
    commit(db)


# --- coffees ---------------------------------------------------------------


@dataclass
class CoffeeQuery:
    q: Optional[str] = None
    roaster_id: Optional[int] = None
    country: Optional[str] = None
    process: Optional[str] = None
    variety: Optional[str] = None
    roast_level: Optional[str] = None
    is_favorite: Optional[bool] = None
    wishlisted: Optional[bool] = None
    repurchase: Optional[str] = None
    min_rating: Optional[int] = None
    in_stock: Optional[bool] = None
    status: str = "active"
    sort: str = "name"
    limit: int = 50
    offset: int = 0


def _coffee_select() -> Any:
    return select(Coffee).options(joinedload(Coffee.roaster), selectinload(Coffee.tasting_notes))


def _attach_inventory(db: Session, coffees: list[Coffee]) -> None:
    """Set the bag count and purchased/remaining weights on each coffee with ONE query.

    Only lifecycle-active bags count (finished_at and cancelled_at both NULL).
    """
    ids = [c.id for c in coffees]
    totals: dict[int, tuple[int, int, int]] = {}
    if ids:
        # One row per bag first: the event join repeats a bag once per event, which
        # would multiply its purchased weight if summed directly.
        per_bag = (
            select(
                CoffeeBag.coffee_id,
                CoffeeBag.purchased_weight_mg.label("purchased"),
                func.coalesce(func.sum(InventoryEvent.delta_mg), 0).label("remaining"),
            )
            .outerjoin(InventoryEvent, InventoryEvent.bag_id == CoffeeBag.id)
            .where(
                CoffeeBag.coffee_id.in_(ids),
                CoffeeBag.finished_at.is_(None),
                CoffeeBag.cancelled_at.is_(None),
            )
            .group_by(CoffeeBag.id)
            .subquery()
        )
        rows = db.execute(
            select(
                per_bag.c.coffee_id,
                func.count(),
                func.sum(per_bag.c.remaining),
                func.sum(per_bag.c.purchased),
            ).group_by(per_bag.c.coffee_id)
        ).all()
        totals = {cid: (int(n), int(left), int(bought)) for cid, n, left, bought in rows}
    for coffee in coffees:
        (
            coffee.active_bag_count,
            coffee.remaining_weight_mg,
            coffee.purchased_weight_mg,
        ) = totals.get(coffee.id, (0, 0, 0))
    photos = primary_photos(db, ids)
    for coffee in coffees:
        coffee.primary_photo_id, coffee.photo_count = photos.get(coffee.id, (None, 0))


def get_coffee(db: Session, coffee_id: int) -> Coffee:
    coffee = db.scalars(_coffee_select().where(Coffee.id == coffee_id)).first()
    if coffee is None:
        raise NotFoundError("Coffee")
    _attach_inventory(db, [coffee])
    return coffee


def _coffee_conditions(query: CoffeeQuery) -> list[ColumnElement[bool]]:
    conditions = _status_filter(Coffee, query.status)
    note_match = lambda pattern: exists_in(  # noqa: E731
        CoffeeTastingNote,
        CoffeeTastingNote.coffee_id == Coffee.id,
        CoffeeTastingNote.note.ilike(pattern, escape="\\"),
    )
    conditions += _token_filters(
        _split_q(query.q),
        [
            Coffee.name, Roaster.name, Coffee.country, Coffee.region, Coffee.farm,
            Coffee.producer, Coffee.cooperative, Coffee.lot, Coffee.variety,
            Coffee.process, Coffee.process_detail, Coffee.harvest_note,
            Coffee.roaster_description, Coffee.personal_notes,
            Coffee.blend_description, Coffee.roast_level,
        ],  # fmt: skip
        extra=note_match,
    )
    if query.roaster_id is not None:
        conditions.append(Coffee.roaster_id == query.roaster_id)
    for column, value in (
        (Coffee.country, query.country),
        (Coffee.process, query.process),
        (Coffee.roast_level, query.roast_level),
    ):
        if value and value.strip():  # blank filters are treated as absent
            conditions.append(func.lower(column) == func.lower(value.strip()))
    if query.variety and query.variety.strip():
        conditions.append(Coffee.variety.ilike(_escape_like(query.variety.strip()), escape="\\"))
    if query.is_favorite is not None:
        conditions.append(Coffee.is_favorite.is_(query.is_favorite))
    if query.wishlisted is not None:
        conditions.append(
            Coffee.wishlisted_at.is_not(None) if query.wishlisted else Coffee.wishlisted_at.is_(None)
        )
    if query.repurchase:
        conditions.append(Coffee.repurchase == query.repurchase)
    if query.min_rating is not None:
        conditions.append(Coffee.enjoyment_rating >= query.min_rating)
    if query.in_stock is not None:
        stock = (
            select(func.coalesce(func.sum(InventoryEvent.delta_mg), 0))
            .select_from(CoffeeBag)
            .join(InventoryEvent, InventoryEvent.bag_id == CoffeeBag.id)
            .where(
                CoffeeBag.coffee_id == Coffee.id,
                CoffeeBag.finished_at.is_(None),
                CoffeeBag.cancelled_at.is_(None),
            )
            .correlate(Coffee)
            .scalar_subquery()
        )
        conditions.append(stock > 0 if query.in_stock else stock <= 0)
    return conditions


FACET_LIMIT = 200


def coffee_facets(db: Session) -> dict[str, list[str]]:
    """Distinct filter values for filter menus: grouped by ASCII-lowercase, showing the
    alphabetically lowest spelling of each group (SQLite lower() folds ASCII only)."""

    def distinct(column: Any) -> list[str]:
        rows = db.execute(
            select(func.min(column))
            .where(column.is_not(None))
            .group_by(func.lower(column))
            .order_by(func.lower(column))
            .limit(FACET_LIMIT)
        ).all()
        return [value for (value,) in rows]

    return {
        "countries": distinct(Coffee.country),
        "processes": distinct(Coffee.process),
        "roast_levels": distinct(Coffee.roast_level),
        "varieties": distinct(Coffee.variety),
    }


def list_coffees(db: Session, query: CoffeeQuery) -> tuple[list[Coffee], int]:
    conditions = _coffee_conditions(query)
    ids = select(Coffee.id).outerjoin(Coffee.roaster).where(*conditions)
    total = db.scalar(select(func.count()).select_from(ids.subquery())) or 0
    sort_columns = {
        "name": func.lower(Coffee.name),
        "created_at": Coffee.created_at,
        "updated_at": Coffee.updated_at,
        "enjoyment_rating": Coffee.enjoyment_rating,
        "harvest_year": Coffee.harvest_year,
    }
    stmt = (
        select(Coffee)
        .outerjoin(Coffee.roaster)
        .options(contains_eager(Coffee.roaster), selectinload(Coffee.tasting_notes))
        .where(*conditions)
        .order_by(*_order(query.sort, sort_columns, Coffee))
        .limit(query.limit)
        .offset(query.offset)
    )
    items = list(db.scalars(stmt).all())
    _attach_inventory(db, items)
    return items, total


def _validate_coffee(db: Session, coffee: Coffee, fields: dict[str, Any]) -> None:
    """Validate the merged resulting state; collect all domain errors."""

    def merged(key: str) -> Any:
        return fields[key] if key in fields else getattr(coffee, key)

    errors: list[dict[str, str]] = []
    low, high = merged("altitude_min_m"), merged("altitude_max_m")
    if low is not None and high is not None and low > high:
        field = "altitude_max_m" if "altitude_max_m" in fields else "altitude_min_m"
        errors.append(
            _error(field, "altitude_range", "Minimum altitude must not exceed maximum altitude.")
        )

    is_wishlisted = fields.get("is_wishlisted", coffee.is_wishlisted)
    if fields.get("wishlist_note") is not None and not is_wishlisted:
        errors.append(
            _error(
                "wishlist_note",
                "wishlist_note_requires_wishlist",
                "A wishlist note requires the coffee to be wishlisted.",
            )
        )

    roaster_id = fields.get("roaster_id")
    archived_roaster = False
    if "roaster_id" in fields and roaster_id is not None:
        roaster = db.get(Roaster, roaster_id)
        if roaster is None:
            errors.append(_error("roaster_id", "roaster_not_found", "Roaster does not exist."))
        elif roaster.archived_at is not None and roaster_id != coffee.roaster_id:
            archived_roaster = True

    if errors:
        raise DomainValidationError(errors)
    if archived_roaster:
        raise ConflictError("roaster_archived", "The roaster is archived.")


def _apply_wishlist(coffee: Coffee, fields: dict[str, Any]) -> bool:
    if "is_wishlisted" not in fields:
        return False
    if fields["is_wishlisted"]:
        if coffee.wishlisted_at is None:
            coffee.wishlisted_at = utcnow()
            return True
        return False
    changed = coffee.wishlisted_at is not None or coffee.wishlist_note is not None
    coffee.wishlisted_at = None
    coffee.wishlist_note = None
    return changed


def _reconcile_notes(db: Session, coffee: Coffee, incoming: list[str]) -> bool:
    """Make the coffee's notes equal `incoming`, keeping row ids where possible."""
    existing = list(coffee.tasting_notes)
    if [n.note for n in existing] == incoming:
        return False

    wanted = {note.casefold() for note in incoming}
    kept: dict[str, CoffeeTastingNote] = {}
    removed: list[CoffeeTastingNote] = []
    for row in existing:
        key = row.note.casefold()
        if key in wanted and key not in kept:
            kept[key] = row
        else:
            removed.append(row)

    # Avoid UNIQUE(coffee_id, position) violations mid-write.
    for row in removed:
        coffee.tasting_notes.remove(row)
    db.flush()
    for row in kept.values():
        row.position += NOTE_POSITION_SHIFT
    db.flush()
    for position, note in enumerate(incoming):
        row = kept.get(note.casefold())
        if row is None:
            coffee.tasting_notes.append(CoffeeTastingNote(note=note, position=position))
        else:
            row.note = note
            row.position = position
    db.flush()
    return True


def _coffee_warnings(db: Session, coffee: Coffee, touched: Optional[set[str]]) -> list[ResponseWarning]:
    def touches(*keys: str) -> bool:
        return touched is None or any(k in touched for k in keys)

    warnings: list[ResponseWarning] = []
    if touches("name", "roaster_id", "harvest_year"):
        same_roaster = (
            Coffee.roaster_id.is_(None)
            if coffee.roaster_id is None
            else Coffee.roaster_id == coffee.roaster_id
        )
        same_year = (
            Coffee.harvest_year.is_(None)
            if coffee.harvest_year is None
            else Coffee.harvest_year == coffee.harvest_year
        )
        existing_id = db.scalar(
            select(Coffee.id)
            .where(
                func.lower(Coffee.name) == func.lower(coffee.name),
                same_roaster,
                same_year,
                Coffee.id != coffee.id,
            )
            .order_by(Coffee.id)
            .limit(1)
        )
        if existing_id is not None:
            warnings.append(
                ResponseWarning(
                    code="possible_duplicate",
                    detail="A coffee with the same name, roaster and harvest year exists.",
                    existing_id=existing_id,
                )
            )
    year = coffee.harvest_year
    if touches("harvest_year") and year is not None:
        if year < UNUSUAL_YEAR_FLOOR or year > utcnow().year + 1:
            warnings.append(ResponseWarning(code="harvest_year_unusual", detail="Harvest year looks unusual."))
    high = coffee.altitude_max_m
    if touches("altitude_max_m") and high is not None and high > UNUSUAL_ALTITUDE_M:
        warnings.append(ResponseWarning(code="altitude_unusual", detail="Altitude looks unusually high."))
    return warnings


def _write_coffee(
    db: Session, coffee: Coffee, fields: dict[str, Any], *, is_new: bool, commit_now: bool = True
) -> tuple[Coffee, list[ResponseWarning]]:
    _validate_coffee(db, coffee, fields)
    now = utcnow()
    with guarded(db):
        columns = {k: v for k, v in fields.items() if k not in _NON_COLUMN_COFFEE_FIELDS}
        changed = _apply_columns(coffee, columns)
        changed = _apply_wishlist(coffee, fields) or changed
        if is_new:
            coffee.created_at = coffee.updated_at = now
            db.add(coffee)
            db.flush()
        notes = fields.get("tasting_notes")
        if notes is not None:
            changed = _reconcile_notes(db, coffee, notes) or changed
        if changed and not is_new:
            coffee.updated_at = now
        _finish(db, commit_now)
        result = get_coffee(db, coffee.id)
        warnings = _coffee_warnings(db, result, None if is_new else set(fields))
    return result, warnings


def create_coffee(
    db: Session, data: CoffeeCreate, *, public_id: Optional[str] = None, commit_now: bool = True
) -> tuple[Coffee, list[ResponseWarning]]:
    coffee = Coffee() if public_id is None else Coffee(public_id=public_id)
    return _write_coffee(db, coffee, data.model_dump(exclude_unset=True), is_new=True, commit_now=commit_now)


def update_coffee(
    db: Session, coffee_id: int, data: CoffeeUpdate, *, commit_now: bool = True
) -> tuple[Coffee, list[ResponseWarning]]:
    coffee = get_coffee(db, coffee_id)
    return _write_coffee(db, coffee, data.model_dump(exclude_unset=True), is_new=False, commit_now=commit_now)


def _set_coffee_archived(db: Session, coffee_id: int, archived: bool, *, commit_now: bool = True) -> Coffee:
    coffee = get_coffee(db, coffee_id)
    if archived and coffee.archived_at is None:
        coffee.archived_at = coffee.updated_at = utcnow()
    elif not archived and coffee.archived_at is not None:
        coffee.archived_at = None
        coffee.updated_at = utcnow()
    _finish(db, commit_now)
    return get_coffee(db, coffee_id)


def archive_coffee(db: Session, coffee_id: int, *, commit_now: bool = True) -> Coffee:
    return _set_coffee_archived(db, coffee_id, True, commit_now=commit_now)


def restore_coffee(db: Session, coffee_id: int, *, commit_now: bool = True) -> Coffee:
    return _set_coffee_archived(db, coffee_id, False, commit_now=commit_now)


def delete_coffee(db: Session, coffee_id: int) -> None:
    coffee = get_coffee(db, coffee_id)
    if db.scalar(select(exists_in(CoffeeBag,CoffeeBag.coffee_id == coffee_id))):
        raise ConflictError(
            "coffee_has_bags",
            "This coffee has registered bags and cannot be deleted. Archive it instead.",
        )
    if db.scalar(
        select(
            exists_in(Recipe,Recipe.coffee_id == coffee_id)
            | exists_in(BrewExperiment,BrewExperiment.coffee_id == coffee_id)
        )
    ):
        raise ConflictError(
            "coffee_has_brewing_records",
            "This coffee has recipes or experiments and cannot be deleted. Archive it instead.",
        )
    from app.sensory.models import Tasting  # local: sensory depends on library, not the reverse
    from app.sync.models import BrewObservation  # local: sync depends on library, not the reverse

    if db.scalar(select(exists_in(BrewObservation, BrewObservation.coffee_id == coffee_id))):
        raise ConflictError(
            "coffee_has_brewing_records",
            "This coffee has recorded brews and cannot be deleted. Archive it instead.",
        )

    if db.scalar(select(exists_in(Tasting,Tasting.coffee_id == coffee_id))):
        # Deliberately generic: it must not hint that a blind cupping sample is this coffee.
        raise ConflictError(
            "coffee_has_tastings",
            "This coffee has journal tastings and cannot be deleted. Archive it instead.",
        )
    photo_keys = storage_keys_for_coffee(db, coffee_id)
    db.delete(coffee)  # photo rows go with it (ON DELETE CASCADE)
    commit(db)
    remove_quietly(photo_keys)  # after commit; failures leave reportable orphans
