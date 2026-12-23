"""Equipment, recipes (identity + immutable versions) and preferred recipes.

Non-ledger writes commit through ``commit`` (guarded). Everything here may also be
called inside an open ``write_transaction`` by passing ``commit_now=False``.
"""

from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.ownership import exists_in
from app.brewing.models import (
    BrewExperiment,
    BrewReview,
    BrewSession,
    CoffeePreferredRecipe,
    Equipment,
    ExperimentVariant,
    Recipe,
    RecipeStep,
    RecipeVersion,
)
from app.brewing.schemas import (
    EquipmentCreate,
    EquipmentRead,
    EquipmentUpdate,
    Parameters,
    PreferredRead,
    PreferredSet,
    RecipeCreate,
    RecipeDuplicate,
    RecipeRead,
    RecipeRef,
    RecipeSummary,
    RecipeUpdate,
    StepIn,
    StepRead,
    VersionCreate,
    VersionRead,
)
from app.core import clock
from app.core.errors import ConflictError, DomainValidationError, NotFoundError, commit
from app.inventory.ledger import field_error
from app.library.models import Coffee
from app.library.service import _escape_like

EQUIPMENT_SLOTS = (("brewer_id", "brewer"), ("grinder_id", "grinder"), ("filter_id", "filter"))


def ratio_text(dose_mg: Optional[int], water_mg: Optional[int]) -> Optional[str]:
    """``1:16.3`` from integer milligrams, rounded half-up to one decimal, no floats."""
    if not dose_mg or not water_mg:
        return None
    tenths = (water_mg * 20 + dose_mg) // (2 * dose_mg)
    return f"1:{tenths // 10}.{tenths % 10}"


def _done(db: Session, commit_now: bool) -> None:
    if commit_now:
        commit(db)
    else:
        db.flush()


# --- equipment ---------------------------------------------------------------


def _equipment_usage(db: Session, equipment_id: int) -> int:
    total = 0
    for model in (RecipeVersion, BrewSession):
        total += db.scalar(
            select(func.count()).select_from(model).where(
                or_(
                    model.brewer_id == equipment_id,
                    model.grinder_id == equipment_id,
                    model.filter_id == equipment_id,
                )
            )
        ) or 0
    return total


def equipment_read(db: Session, item: Equipment) -> EquipmentRead:
    return EquipmentRead(
        id=item.id, category=item.category, name=item.name, brand=item.brand, model=item.model,
        setting_convention=item.setting_convention, calibration_notes=item.calibration_notes,
        notes=item.notes, is_archived=item.archived_at is not None, archived_at=item.archived_at,
        usage_count=_equipment_usage(db, item.id), created_at=item.created_at,
        updated_at=item.updated_at,
    )  # fmt: skip


def get_equipment(db: Session, equipment_id: int) -> Equipment:
    item = db.get(Equipment, equipment_id)
    if item is None:
        raise NotFoundError("Equipment")
    return item


def _grinder_only(category: str, values: dict[str, Any]) -> None:
    if category == "grinder":
        return
    errors = [
        field_error(name, "grinder_only", "Only grinders have setting conventions and calibration notes.")
        for name in ("setting_convention", "calibration_notes")
        if values.get(name) is not None
    ]
    if errors:
        raise DomainValidationError(errors)


def list_equipment(
    db: Session, category: Optional[str], status: str, q: Optional[str]
) -> list[EquipmentRead]:
    stmt = select(Equipment)
    if category:
        stmt = stmt.where(Equipment.category == category)
    if status == "active":
        stmt = stmt.where(Equipment.archived_at.is_(None))
    elif status == "archived":
        stmt = stmt.where(Equipment.archived_at.is_not(None))
    if q:
        for word in q.split()[:8]:
            like = _escape_like(word)
            stmt = stmt.where(
                or_(
                    Equipment.name.ilike(like, escape="\\"),
                    Equipment.brand.ilike(like, escape="\\"),
                    Equipment.model.ilike(like, escape="\\"),
                )
            )
    stmt = stmt.order_by(Equipment.category, func.lower(Equipment.name), Equipment.id)
    return [equipment_read(db, item) for item in db.scalars(stmt)]


def create_equipment(db: Session, data: EquipmentCreate) -> EquipmentRead:
    values = data.model_dump()
    _grinder_only(data.category, values)
    now = clock.utcnow()
    item = Equipment(**values, created_at=now, updated_at=now)
    db.add(item)
    commit(db)
    return equipment_read(db, item)


def update_equipment(db: Session, equipment_id: int, data: EquipmentUpdate) -> EquipmentRead:
    item = get_equipment(db, equipment_id)
    changes = data.model_dump(exclude_unset=True)
    _grinder_only(item.category, changes)
    for name, value in changes.items():
        setattr(item, name, value)
    item.updated_at = clock.utcnow()
    commit(db)
    return equipment_read(db, item)


def set_equipment_archived(db: Session, equipment_id: int, archived: bool) -> EquipmentRead:
    item = get_equipment(db, equipment_id)
    if archived != (item.archived_at is not None):
        now = clock.utcnow()
        item.archived_at = now if archived else None
        item.updated_at = now
        commit(db)
    return equipment_read(db, item)


def delete_equipment(db: Session, equipment_id: int) -> None:
    item = get_equipment(db, equipment_id)
    if _equipment_usage(db, equipment_id):
        raise ConflictError(
            "equipment_in_use",
            "This equipment is referenced by recipes or brews; archive it instead.",
        )
    db.delete(item)
    commit(db)


def resolve_equipment(
    db: Session, values: dict[str, Any], *, inherited: Optional[dict[str, Any]] = None
) -> dict[str, Optional[str]]:
    """Validate brewer/grinder/filter ids and return their name snapshots.

    An archived item is accepted only when it is inherited unchanged (reproducing a
    previous version or brew); a newly chosen item must be active.
    """
    names: dict[str, Optional[str]] = {}
    for slot, category in EQUIPMENT_SLOTS:
        equipment_id = values.get(slot)
        snapshot = slot.replace("_id", "_name")
        if equipment_id is None:
            names[snapshot] = None
            continue
        item = db.get(Equipment, equipment_id)
        if item is None:
            raise DomainValidationError(
                [field_error(slot, "equipment_not_found", "Equipment not found.")]
            )
        if item.category != category:
            raise DomainValidationError(
                [field_error(slot, "equipment_category", f"Choose equipment of category '{category}'.")]
            )
        kept = inherited is not None and inherited.get(slot) == equipment_id
        if item.archived_at is not None and not kept:
            raise ConflictError("equipment_archived", "Archived equipment cannot be selected.")
        names[snapshot] = (
            inherited[snapshot] if kept and inherited and inherited.get(snapshot) else item.name
        )
    return names


# --- recipe versions ---------------------------------------------------------


def _steps(db: Session, version_id: int) -> list[RecipeStep]:
    return list(
        db.scalars(
            select(RecipeStep)
            .where(RecipeStep.recipe_version_id == version_id)
            .order_by(RecipeStep.position)
        )
    )


def step_reads(db: Session, version_id: Optional[int]) -> list[StepRead]:
    if version_id is None:
        return []
    return [StepRead.model_validate(s, from_attributes=True) for s in _steps(db, version_id)]


def step_reads_by_version(db: Session, version_ids: list[int]) -> dict[int, list[StepRead]]:
    """``step_reads`` for many versions in one query; a version without steps is absent."""
    found: dict[int, list[StepRead]] = {}
    if version_ids:
        for s in db.scalars(
            select(RecipeStep)
            .where(RecipeStep.recipe_version_id.in_(version_ids))
            .order_by(RecipeStep.recipe_version_id, RecipeStep.position)
        ):
            found.setdefault(s.recipe_version_id, []).append(StepRead.model_validate(s, from_attributes=True))
    return found


def version_read(db: Session, v: RecipeVersion) -> VersionRead:
    sessions = db.scalar(
        select(func.count()).select_from(BrewSession).where(
            BrewSession.recipe_version_id == v.id, BrewSession.status == "completed"
        )
    )
    return VersionRead(
        id=v.id, recipe_id=v.recipe_id, version_number=v.version_number, dose_mg=v.dose_mg,
        water_mg=v.water_mg, ratio=ratio_text(v.dose_mg, v.water_mg),
        water_temp_c=v.water_temp_c, grind_setting=v.grind_setting,
        target_time_s=v.target_time_s, brewer_id=v.brewer_id, grinder_id=v.grinder_id,
        filter_id=v.filter_id, brewer_name=v.brewer_name, grinder_name=v.grinder_name,
        filter_name=v.filter_name, water_note=v.water_note, notes=v.notes,
        change_note=v.change_note, steps=step_reads(db, v.id), session_count=sessions or 0,
        created_at=v.created_at,
    )  # fmt: skip


def get_version(db: Session, version_id: int) -> RecipeVersion:
    v = db.get(RecipeVersion, version_id)
    if v is None:
        raise NotFoundError("Recipe version")
    return v


def current_version(db: Session, recipe_id: int) -> RecipeVersion:
    v = db.scalar(
        select(RecipeVersion)
        .where(RecipeVersion.recipe_id == recipe_id)
        .order_by(RecipeVersion.version_number.desc())
        .limit(1)
    )
    assert v is not None, "a recipe always has at least one version"
    return v


def _validate_steps(steps: list[StepIn], water_mg: int) -> None:
    errors = []
    last_start = -1
    last_target = 0
    for i, step in enumerate(steps):
        if step.start_s is not None:
            if step.start_s < last_start:
                errors.append(field_error(f"steps[{i}].start_s", "steps_out_of_order", "Step times must not go backwards."))
            last_start = step.start_s
        if step.water_target_mg is not None:
            if step.water_target_mg < last_target:
                errors.append(field_error(f"steps[{i}].water_target_mg", "steps_out_of_order", "Cumulative water targets must not decrease."))
            if step.water_target_mg > water_mg:
                errors.append(field_error(f"steps[{i}].water_target_mg", "exceeds_water", "A step target exceeds the recipe's total water."))
            last_target = step.water_target_mg
        if step.instruction is None and step.water_target_mg is None and step.start_s is None and step.kind == "other":
            errors.append(field_error(f"steps[{i}]", "empty_step", "Describe the step."))
    if errors:
        raise DomainValidationError(errors)


def add_version(
    db: Session,
    recipe: Recipe,
    params: dict[str, Any],
    steps: list[StepIn],
    change_note: Optional[str],
    *,
    inherited: Optional[dict[str, Any]] = None,
) -> RecipeVersion:
    _validate_steps(steps, params["water_mg"])
    names = resolve_equipment(db, params, inherited=inherited)
    number = (
        db.scalar(
            select(func.max(RecipeVersion.version_number)).where(
                RecipeVersion.recipe_id == recipe.id
            )
        )
        or 0
    ) + 1
    version = RecipeVersion(
        recipe_id=recipe.id,
        version_number=number,
        change_note=change_note,
        created_at=clock.utcnow(),
        **{k: params.get(k) for k in PARAM_FIELDS},
        **names,
    )
    db.add(version)
    db.flush()
    for position, step in enumerate(steps):
        db.add(RecipeStep(recipe_version_id=version.id, position=position, **step.model_dump()))
    recipe.updated_at = clock.utcnow()
    db.flush()
    return version


PARAM_FIELDS = (
    "dose_mg", "water_mg", "water_temp_c", "grind_setting", "target_time_s",
    "brewer_id", "grinder_id", "filter_id", "water_note", "notes",
)  # fmt: skip


def version_params(v: RecipeVersion) -> dict[str, Any]:
    params = {k: getattr(v, k) for k in PARAM_FIELDS}
    params.update(brewer_name=v.brewer_name, grinder_name=v.grinder_name, filter_name=v.filter_name)
    return params


def version_steps_in(db: Session, version_id: int) -> list[StepIn]:
    return [
        StepIn(kind=s.kind, start_s=s.start_s, water_target_mg=s.water_target_mg, instruction=s.instruction)
        for s in _steps(db, version_id)
    ]


# --- recipes -----------------------------------------------------------------


def get_recipe(db: Session, recipe_id: int) -> Recipe:
    recipe = db.get(Recipe, recipe_id)
    if recipe is None:
        raise NotFoundError("Recipe")
    return recipe


def _coffee_for_recipe(db: Session, coffee_id: Optional[int]) -> Optional[Coffee]:
    if coffee_id is None:
        return None
    coffee = db.get(Coffee, coffee_id)
    if coffee is None:
        raise DomainValidationError([field_error("coffee_id", "coffee_not_found", "Coffee not found.")])
    return coffee


def _is_preferred(db: Session, recipe: Recipe) -> bool:
    return bool(
        db.scalar(select(exists_in(CoffeePreferredRecipe,CoffeePreferredRecipe.recipe_id == recipe.id)))
    )


def _recipe_session_count(db: Session, recipe_id: int) -> int:
    return db.scalar(
        select(func.count())
        .select_from(BrewSession)
        .join(RecipeVersion, RecipeVersion.id == BrewSession.recipe_version_id)
        .where(RecipeVersion.recipe_id == recipe_id, BrewSession.status == "completed")
    ) or 0


def _parent_ref(db: Session, recipe: Recipe) -> Optional[RecipeRef]:
    if recipe.parent_recipe_id is None:
        return None
    parent = db.get(Recipe, recipe.parent_recipe_id)
    return RecipeRef(id=parent.id, name=parent.name) if parent else None


def recipe_read(db: Session, recipe: Recipe) -> RecipeRead:
    coffee = db.get(Coffee, recipe.coffee_id) if recipe.coffee_id else None
    count = db.scalar(
        select(func.count()).select_from(RecipeVersion).where(RecipeVersion.recipe_id == recipe.id)
    )
    return RecipeRead(
        id=recipe.id, name=recipe.name, method=recipe.method, coffee_id=recipe.coffee_id,
        coffee_name=coffee.name if coffee else None, origin=recipe.origin,
        parent=_parent_ref(db, recipe), description=recipe.description,
        is_archived=recipe.archived_at is not None, is_preferred=_is_preferred(db, recipe),
        version_count=count or 0, session_count=_recipe_session_count(db, recipe.id),
        current_version=version_read(db, current_version(db, recipe.id)),
        created_at=recipe.created_at, updated_at=recipe.updated_at,
    )  # fmt: skip


def recipe_summary(db: Session, recipe: Recipe) -> RecipeSummary:
    coffee = db.get(Coffee, recipe.coffee_id) if recipe.coffee_id else None
    v = current_version(db, recipe.id)
    count = db.scalar(
        select(func.count()).select_from(RecipeVersion).where(RecipeVersion.recipe_id == recipe.id)
    )
    best = db.scalar(
        select(func.max(BrewReview.enjoyment))
        .join(BrewSession, BrewSession.id == BrewReview.session_id)
        .join(RecipeVersion, RecipeVersion.id == BrewSession.recipe_version_id)
        .where(RecipeVersion.recipe_id == recipe.id, BrewSession.status == "completed")
    )
    return RecipeSummary(
        id=recipe.id, name=recipe.name, method=recipe.method, coffee_id=recipe.coffee_id,
        coffee_name=coffee.name if coffee else None, origin=recipe.origin,
        parent=_parent_ref(db, recipe), is_archived=recipe.archived_at is not None,
        is_preferred=_is_preferred(db, recipe), version_count=count or 0,
        session_count=_recipe_session_count(db, recipe.id), current_version_id=v.id,
        current_version_number=v.version_number, dose_mg=v.dose_mg, water_mg=v.water_mg,
        ratio=ratio_text(v.dose_mg, v.water_mg), best_enjoyment=best, updated_at=recipe.updated_at,
    )  # fmt: skip


@dataclass
class RecipeQuery:
    coffee_id: Optional[int] = None
    include_general: bool = True
    method: Optional[str] = None
    status: str = "active"
    q: Optional[str] = None
    sort: str = "-updated_at"
    limit: int = 50
    offset: int = 0


def list_recipes(db: Session, query: RecipeQuery) -> tuple[list[RecipeSummary], int]:
    stmt = select(Recipe)
    if query.coffee_id is not None:
        cond = Recipe.coffee_id == query.coffee_id
        stmt = stmt.where(or_(cond, Recipe.coffee_id.is_(None)) if query.include_general else cond)
    if query.method:
        stmt = stmt.where(Recipe.method == query.method)
    if query.status == "active":
        stmt = stmt.where(Recipe.archived_at.is_(None))
    elif query.status == "archived":
        stmt = stmt.where(Recipe.archived_at.is_not(None))
    if query.q:
        for word in query.q.split()[:8]:
            stmt = stmt.where(Recipe.name.ilike(_escape_like(word), escape="\\"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    column = {"name": func.lower(Recipe.name), "updated_at": Recipe.updated_at, "created_at": Recipe.created_at}[
        query.sort.lstrip("-")
    ]
    order = column.desc() if query.sort.startswith("-") else column.asc()
    rows = db.scalars(stmt.order_by(order, Recipe.id.desc()).limit(query.limit).offset(query.offset))
    return [recipe_summary(db, r) for r in rows], total


def _params_of(data: Parameters) -> dict[str, Any]:
    return {k: getattr(data, k) for k in PARAM_FIELDS}


def create_recipe(db: Session, data: RecipeCreate, *, commit_now: bool = True) -> Recipe:
    coffee = _coffee_for_recipe(db, data.coffee_id)
    if coffee is not None and coffee.archived_at is not None:
        raise ConflictError("coffee_archived", "Restore the coffee before adding recipes to it.")
    now = clock.utcnow()
    recipe = Recipe(
        name=data.name, method=data.method, coffee_id=data.coffee_id,
        origin="recommendation" if data.from_recommendation else "original",
        description=data.description, created_at=now, updated_at=now,
    )  # fmt: skip
    db.add(recipe)
    db.flush()
    add_version(db, recipe, _params_of(data), data.steps, None)
    _done(db, commit_now)
    return recipe


def _assert_active(recipe: Recipe) -> None:
    if recipe.archived_at is not None:
        raise ConflictError("recipe_archived", "Restore the recipe before changing it.")


def create_version(db: Session, recipe_id: int, data: VersionCreate) -> RecipeVersion:
    recipe = get_recipe(db, recipe_id)
    _assert_active(recipe)
    previous = current_version(db, recipe_id)
    version = add_version(
        db, recipe, _params_of(data), data.steps, data.change_note,
        inherited=version_params(previous),
    )  # fmt: skip
    commit(db)
    return version


def update_recipe(db: Session, recipe_id: int, data: RecipeUpdate) -> Recipe:
    recipe = get_recipe(db, recipe_id)
    for name, value in data.model_dump(exclude_unset=True).items():
        setattr(recipe, name, value)
    recipe.updated_at = clock.utcnow()
    commit(db)
    return recipe


def derive_recipe(
    db: Session,
    source: Recipe,
    source_version: RecipeVersion,
    *,
    name: str,
    origin: str,
    coffee_id: Optional[int],
    params: dict[str, Any],
    steps: list[StepIn],
    change_note: str,
) -> Recipe:
    """A new recipe (duplicate or experimental variation) whose v1 derives from
    ``source_version``; the parent link records where it came from."""
    _coffee_for_recipe(db, coffee_id)
    now = clock.utcnow()
    recipe = Recipe(
        name=name, method=source.method, coffee_id=coffee_id, origin=origin,
        parent_recipe_id=source.id, description=source.description, created_at=now, updated_at=now,
    )  # fmt: skip
    db.add(recipe)
    db.flush()
    add_version(db, recipe, params, steps, change_note, inherited=version_params(source_version))
    return recipe


def duplicate_recipe(db: Session, recipe_id: int, data: RecipeDuplicate) -> Recipe:
    source = get_recipe(db, recipe_id)
    version = get_version(db, data.version_id) if data.version_id else current_version(db, recipe_id)
    if version.recipe_id != source.id:
        raise DomainValidationError(
            [field_error("version_id", "version_not_in_recipe", "That version belongs to another recipe.")]
        )
    coffee_id = data.coffee_id if "coffee_id" in data.model_fields_set else source.coffee_id
    recipe = derive_recipe(
        db, source, version, name=data.name, origin="duplicate", coffee_id=coffee_id,
        params=version_params(version), steps=version_steps_in(db, version.id),
        change_note=f"Duplicated from {source.name} v{version.version_number}",
    )  # fmt: skip
    commit(db)
    return recipe


def set_recipe_archived(db: Session, recipe_id: int, archived: bool) -> Recipe:
    recipe = get_recipe(db, recipe_id)
    if archived != (recipe.archived_at is not None):
        now = clock.utcnow()
        recipe.archived_at = now if archived else None
        recipe.updated_at = now
        commit(db)
    return recipe


def delete_recipe(db: Session, recipe_id: int) -> None:
    """Only a recipe nothing refers to: no brews (drafts included), experiments or
    derived recipes. Anything used in history is archived instead."""
    recipe = get_recipe(db, recipe_id)
    versions = select(RecipeVersion.id).where(RecipeVersion.recipe_id == recipe_id)
    in_use = db.scalar(
        select(
            exists_in(BrewSession,BrewSession.recipe_version_id.in_(versions))
            | exists_in(BrewExperiment,BrewExperiment.baseline_version_id.in_(versions))
            | exists_in(BrewExperiment,BrewExperiment.preferred_version_id.in_(versions))
            | exists_in(ExperimentVariant,ExperimentVariant.recipe_version_id.in_(versions))
            | exists_in(Recipe,Recipe.parent_recipe_id == recipe_id)
        )
    )
    if in_use:
        raise ConflictError(
            "recipe_in_use",
            "This recipe is part of your brewing history or experiments; archive it instead.",
        )
    db.delete(recipe)
    commit(db)


def list_versions(db: Session, recipe_id: int) -> list[VersionRead]:
    get_recipe(db, recipe_id)
    rows = db.scalars(
        select(RecipeVersion)
        .where(RecipeVersion.recipe_id == recipe_id)
        .order_by(RecipeVersion.version_number.desc())
    )
    return [version_read(db, v) for v in rows]


# --- preferred recipe --------------------------------------------------------


def preferred_read(db: Session, pref: CoffeePreferredRecipe) -> PreferredRead:
    recipe = db.get(Recipe, pref.recipe_id)
    v = get_version(db, pref.recipe_version_id) if pref.recipe_version_id else current_version(db, pref.recipe_id)
    return PreferredRead(
        coffee_id=pref.coffee_id, recipe_id=pref.recipe_id, recipe_name=recipe.name,
        recipe_version_id=pref.recipe_version_id, version=version_read(db, v), set_at=pref.set_at,
    )  # fmt: skip


def get_preferred(db: Session, coffee_id: int) -> Optional[PreferredRead]:
    pref = db.get(CoffeePreferredRecipe, coffee_id)
    return preferred_read(db, pref) if pref else None


def set_preferred(db: Session, coffee_id: int, data: PreferredSet, *, commit_now: bool = True) -> PreferredRead:
    if db.get(Coffee, coffee_id) is None:
        raise NotFoundError("Coffee")
    recipe = get_recipe(db, data.recipe_id)
    if recipe.coffee_id is not None and recipe.coffee_id != coffee_id:
        raise ConflictError("recipe_other_coffee", "That recipe belongs to a different coffee.")
    if data.recipe_version_id is not None and get_version(db, data.recipe_version_id).recipe_id != recipe.id:
        raise DomainValidationError(
            [field_error("recipe_version_id", "version_not_in_recipe", "That version belongs to another recipe.")]
        )
    pref = db.get(CoffeePreferredRecipe, coffee_id)
    if pref is None:
        pref = CoffeePreferredRecipe(coffee_id=coffee_id, recipe_id=recipe.id)
        db.add(pref)
    pref.recipe_id = recipe.id
    pref.recipe_version_id = data.recipe_version_id
    pref.set_at = clock.utcnow()
    _done(db, commit_now)
    return preferred_read(db, pref)


def clear_preferred(db: Session, coffee_id: int, *, commit_now: bool = True) -> None:
    # 404 for a coffee outside this workspace (or missing), like every other route;
    # clearing an unset preference on an existing coffee stays an idempotent 204.
    if db.get(Coffee, coffee_id) is None:
        raise NotFoundError("Coffee")
    pref = db.get(CoffeePreferredRecipe, coffee_id)
    if pref is not None:
        db.delete(pref)
        _done(db, commit_now)
