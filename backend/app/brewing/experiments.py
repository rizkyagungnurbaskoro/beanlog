"""Flavour-targeted experiments: a baseline recipe version plus variations.

A variation is a new recipe (origin ``variation``, parent = baseline recipe) whose
v1 is the baseline with explicit overrides. Changed variables are derived from the
immutable versions, so they can never drift from what was actually brewed.
"""

from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.brewing.models import BrewExperiment, BrewReview, BrewSession, ExperimentVariant, Recipe, RecipeVersion
from app.brewing.schemas import (
    ArmRead,
    ArmStats,
    ExperimentConclude,
    ExperimentCreate,
    ExperimentRead,
    ExperimentUpdate,
    PreferredSet,
    StepIn,
    VariantCreate,
    VariantResult,
)
from app.brewing.service import (
    PARAM_FIELDS,
    derive_recipe,
    get_version,
    set_preferred,
    version_params,
    version_read,
    version_steps_in,
)
from app.brewing.sessions import session_read
from app.core import clock
from app.core.errors import ConflictError, DomainValidationError, NotFoundError, commit
from app.inventory.ledger import field_error
from app.library.models import Coffee
from app.library.schemas import ResponseWarning

VARIABLE_LABELS = {
    "dose_mg": "dose",
    "water_mg": "water",
    "water_temp_c": "temperature",
    "grind_setting": "grind setting",
    "target_time_s": "target time",
    "brewer_id": "brewer",
    "grinder_id": "grinder",
    "filter_id": "filter",
    "water_note": "water",
    "steps": "pouring steps",
}
_COMPARED = tuple(k for k in PARAM_FIELDS if k != "notes")
CAUTION = (
    "Each arm has only a few brews made by hand at home. Differences can come from "
    "technique, water, palate and day-to-day variation as well as the changed variable; "
    "treat them as personal observations, not proof of cause."
)


def _step_key(steps: list[StepIn]) -> list[tuple]:
    return [(s.kind, s.start_s, s.water_target_mg, s.instruction) for s in steps]


def changed_variables(db: Session, base: RecipeVersion, other: RecipeVersion) -> list[str]:
    if base.id == other.id:
        return []
    changed = [k for k in _COMPARED if getattr(base, k) != getattr(other, k)]
    if _step_key(version_steps_in(db, base.id)) != _step_key(version_steps_in(db, other.id)):
        changed.append("steps")
    labels: list[str] = []
    for key in changed:
        label = VARIABLE_LABELS[key]
        if label not in labels:
            labels.append(label)
    return labels


def mean_text(values: list[int]) -> Optional[str]:
    """Mean to one decimal with integer arithmetic (half-up)."""
    if not values:
        return None
    tenths = (sum(values) * 20 + len(values)) // (2 * len(values))
    return f"{tenths // 10}.{tenths % 10}"


def get_experiment(db: Session, experiment_id: int) -> BrewExperiment:
    exp = db.get(BrewExperiment, experiment_id)
    if exp is None:
        raise NotFoundError("Experiment")
    return exp


def _arm(db: Session, exp: BrewExperiment, base: RecipeVersion, version: RecipeVersion,
         role: str, variant: Optional[ExperimentVariant]) -> ArmRead:  # fmt: skip
    recipe = db.get(Recipe, version.recipe_id)
    sessions = list(
        db.scalars(
            select(BrewSession)
            .where(
                BrewSession.experiment_id == exp.id,
                BrewSession.recipe_version_id == version.id,
                BrewSession.status == "completed",
            )
            .order_by(BrewSession.brewed_at, BrewSession.id)
        )
    )
    reviews = [r for r in (db.get(BrewReview, s.id) for s in sessions) if r is not None]
    met: dict[str, int] = {"yes": 0, "partly": 0, "no": 0}
    for r in reviews:
        if r.objective_met:
            met[r.objective_met] += 1
    return ArmRead(
        role=role, variant_id=variant.id if variant else None,
        label=variant.label if variant else "Baseline",
        hypothesis=variant.hypothesis if variant else exp.hypothesis,
        recipe_id=recipe.id, recipe_name=recipe.name, version=version_read(db, version),
        changed_variables=changed_variables(db, base, version),
        stats=ArmStats(
            brew_count=len(sessions), reviewed_count=len(reviews),
            mean_enjoyment=mean_text([r.enjoyment for r in reviews if r.enjoyment is not None]),
            objective_met=met,
        ),
        sessions=[session_read(db, s) for s in sessions],
    )  # fmt: skip


def experiment_read(db: Session, exp: BrewExperiment, detail: bool = False) -> ExperimentRead:
    coffee = db.get(Coffee, exp.coffee_id)
    variants = list(
        db.scalars(
            select(ExperimentVariant)
            .where(ExperimentVariant.experiment_id == exp.id)
            .order_by(ExperimentVariant.id)
        )
    )
    brews = db.scalar(
        select(func.count()).select_from(BrewSession).where(
            BrewSession.experiment_id == exp.id, BrewSession.status == "completed"
        )
    )
    arms: list[ArmRead] = []
    if detail:
        base = get_version(db, exp.baseline_version_id)
        arms.append(_arm(db, exp, base, base, "baseline", None))
        for v in variants:
            arms.append(_arm(db, exp, base, get_version(db, v.recipe_version_id), "variant", v))
    return ExperimentRead(
        id=exp.id, coffee_id=exp.coffee_id, coffee_name=coffee.name, title=exp.title,
        objective=exp.objective, objective_text=exp.objective_text, hypothesis=exp.hypothesis,
        status=exp.status, conclusion=exp.conclusion, preferred_version_id=exp.preferred_version_id,
        baseline_version_id=exp.baseline_version_id, concluded_at=exp.concluded_at,
        created_at=exp.created_at, updated_at=exp.updated_at, arm_count=1 + len(variants),
        brew_count=brews or 0, arms=arms, caution=CAUTION if detail else None,
    )  # fmt: skip


def list_experiments(
    db: Session, coffee_id: Optional[int], status: Optional[str], limit: int, offset: int
) -> tuple[list[ExperimentRead], int]:
    stmt = select(BrewExperiment)
    if coffee_id is not None:
        stmt = stmt.where(BrewExperiment.coffee_id == coffee_id)
    if status and status != "all":
        stmt = stmt.where(BrewExperiment.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(BrewExperiment.updated_at.desc(), BrewExperiment.id.desc()).limit(limit).offset(offset)
    )
    return [experiment_read(db, e) for e in rows], total


def create_experiment(db: Session, data: ExperimentCreate) -> BrewExperiment:
    coffee = db.get(Coffee, data.coffee_id)
    if coffee is None:
        raise DomainValidationError([field_error("coffee_id", "coffee_not_found", "Coffee not found.")])
    base = db.get(RecipeVersion, data.baseline_version_id)
    if base is None:
        raise DomainValidationError(
            [field_error("baseline_version_id", "version_not_found", "Recipe version not found.")]
        )
    recipe = db.get(Recipe, base.recipe_id)
    if recipe.coffee_id is not None and recipe.coffee_id != coffee.id:
        raise ConflictError("recipe_other_coffee", "The baseline recipe belongs to a different coffee.")
    now = clock.utcnow()
    exp = BrewExperiment(
        coffee_id=coffee.id, title=data.title, objective=data.objective,
        objective_text=data.objective_text, hypothesis=data.hypothesis,
        baseline_version_id=base.id, status="active", created_at=now, updated_at=now,
    )  # fmt: skip
    db.add(exp)
    commit(db)
    return exp


def update_experiment(db: Session, experiment_id: int, data: ExperimentUpdate) -> BrewExperiment:
    exp = get_experiment(db, experiment_id)
    for name, value in data.model_dump(exclude_unset=True).items():
        setattr(exp, name, value)
    exp.updated_at = clock.utcnow()
    commit(db)
    return exp


def add_variant(db: Session, experiment_id: int, data: VariantCreate) -> VariantResult:
    exp = get_experiment(db, experiment_id)
    if exp.status != "active":
        raise ConflictError("experiment_concluded", "Reopen the experiment to add variations.")
    base = get_version(db, exp.baseline_version_id)
    base_recipe = db.get(Recipe, base.recipe_id)
    overrides = data.changes.model_dump(exclude_unset=True)
    steps = data.changes.steps if "steps" in overrides else version_steps_in(db, base.id)
    overrides.pop("steps", None)
    params: dict[str, Any] = version_params(base)
    params.update(overrides)
    for slot in ("brewer_id", "grinder_id", "filter_id"):
        if slot in overrides:
            params.pop(slot.replace("_id", "_name"), None)
    changed = [k for k in _COMPARED if params.get(k) != getattr(base, k)]
    if _step_key(steps) != _step_key(version_steps_in(db, base.id)):
        changed.append("steps")
    if not changed:
        raise DomainValidationError(
            [field_error("changes", "no_change", "Change at least one variable from the baseline.")]
        )
    labels = list(dict.fromkeys(VARIABLE_LABELS[k] for k in changed))
    recipe = derive_recipe(
        db, base_recipe, base, name=f"{base_recipe.name} · {data.label}", origin="variation",
        coffee_id=exp.coffee_id, params=params, steps=steps,
        change_note=f"Experiment “{exp.title}”: changed {', '.join(labels)}",
    )  # fmt: skip
    version = db.scalar(select(RecipeVersion).where(RecipeVersion.recipe_id == recipe.id))
    variant = ExperimentVariant(
        experiment_id=exp.id, recipe_version_id=version.id, label=data.label,
        hypothesis=data.hypothesis, created_at=clock.utcnow(),
    )  # fmt: skip
    db.add(variant)
    exp.updated_at = clock.utcnow()
    commit(db)
    warnings = []
    if len(labels) > 1:
        warnings.append(
            ResponseWarning(
                code="multiple_variables",
                detail="More than one variable changed; it will be harder to tell which change mattered.",
            )
        )
    return VariantResult(
        experiment=experiment_read(db, exp, detail=True), variant_id=variant.id,
        recipe_id=recipe.id, warnings=warnings,
    )  # fmt: skip


def _arm_versions(db: Session, exp: BrewExperiment) -> set[int]:
    return {exp.baseline_version_id} | set(
        db.scalars(select(ExperimentVariant.recipe_version_id).where(ExperimentVariant.experiment_id == exp.id))
    )


def conclude(db: Session, experiment_id: int, data: ExperimentConclude) -> BrewExperiment:
    exp = get_experiment(db, experiment_id)
    if data.preferred_version_id is not None and data.preferred_version_id not in _arm_versions(db, exp):
        raise DomainValidationError(
            [field_error("preferred_version_id", "not_an_experiment_arm", "Choose the baseline or one of the variations.")]
        )
    now = clock.utcnow()
    exp.status = "concluded"
    exp.conclusion = data.conclusion.strip()
    exp.preferred_version_id = data.preferred_version_id
    exp.concluded_at = now
    exp.updated_at = now
    if data.preferred_version_id is not None:
        # The winning arm becomes the coffee's preferred recipe, pinned to the tested version,
        # in the same transaction as the conclusion.
        version = get_version(db, data.preferred_version_id)
        set_preferred(db, exp.coffee_id, PreferredSet(recipe_id=version.recipe_id, recipe_version_id=version.id), commit_now=False)
    commit(db)
    return exp


def reopen(db: Session, experiment_id: int) -> BrewExperiment:
    exp = get_experiment(db, experiment_id)
    if exp.status == "concluded":
        exp.status = "active"
        exp.concluded_at = None
        exp.updated_at = clock.utcnow()
        commit(db)
    return exp


def delete_experiment(db: Session, experiment_id: int) -> None:
    exp = get_experiment(db, experiment_id)
    if db.scalar(select(func.count()).select_from(BrewSession).where(BrewSession.experiment_id == exp.id)):
        raise ConflictError("experiment_has_brews", "This experiment has brews; conclude it instead.")
    db.delete(exp)
    commit(db)
