"""Side-by-side comparisons and overview aggregates. Values are shown as recorded;
``differs`` only flags inequality, it never ranks or implies cause."""

from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.brewing.experiments import changed_variables, experiment_read, mean_text
from app.brewing.models import (
    BrewExperiment,
    BrewReview,
    BrewSession,
    CoffeePreferredRecipe,
    Equipment,
    Recipe,
)
from app.brewing.schemas import CoffeeBrewing, Comparison, CompareRow, LabOverview, SessionRead
from app.brewing.service import (
    RecipeQuery,
    get_preferred,
    get_version,
    list_recipes,
    preferred_read,
    version_read,
)
from app.brewing.sessions import SessionQuery, get_session, list_sessions, session_read
from app.core.errors import DomainValidationError, NotFoundError
from app.inventory.ledger import field_error
from app.library.models import Coffee

SAMPLE_CAUTION = (
    "{n} brews compared. Home brews vary with technique, water, palate and the day; "
    "a difference here is an observation, not proof that one parameter caused it."
)
GRINDER_CAUTION = (
    " Grind settings come from different grinders and are not comparable."
)
_SENSORY = ("aroma", "sweetness", "acidity", "body", "clarity", "bitterness", "astringency")


def _row(key: str, label: str, unit: Optional[str], values: list[Any]) -> CompareRow:
    present = [v for v in values if v is not None]
    differs = len({repr(v) for v in values}) > 1 and bool(present)
    return CompareRow(key=key, label=label, unit=unit, values=values, differs=differs)


def _ids(ids: list[int], field: str) -> list[int]:
    unique = list(dict.fromkeys(ids))
    if not 2 <= len(unique) <= 6:
        raise DomainValidationError([field_error(field, "compare_count", "Compare between 2 and 6 items.")])
    return unique


def compare_sessions(db: Session, ids: list[int]) -> Comparison:
    sessions: list[SessionRead] = []
    for i in _ids(ids, "ids"):
        s = get_session(db, i)
        if s.status == "draft":
            raise DomainValidationError([field_error("ids", "draft_not_comparable", "Only completed brews can be compared.")])
        sessions.append(session_read(db, s))
    reviews = [s.review for s in sessions]

    def rv(attr: str) -> list[Any]:
        return [getattr(r, attr) if r else None for r in reviews]

    rows = [
        _row("coffee", "Coffee", None, [s.coffee_name for s in sessions]),
        _row("bag", "Bag", None, [f"#{s.bag.id}" for s in sessions]),
        _row("roast_age_days", "Roast age at brew", "days", [s.roast_age_days for s in sessions]),
        _row("recipe", "Recipe", None, [f"{s.recipe_name} v{s.recipe_version_number}" if s.recipe_name else "Manual" for s in sessions]),
        _row("arm", "Experiment arm", None, [s.arm_label for s in sessions]),
        _row("method", "Method", None, [s.method for s in sessions]),
        _row("dose_mg", "Dose", "mg", [s.dose_mg for s in sessions]),
        _row("water_mg", "Water", "mg", [s.water_mg for s in sessions]),
        _row("ratio", "Ratio", None, [s.ratio for s in sessions]),
        _row("water_temp_c", "Temperature", "°C", [s.water_temp_c for s in sessions]),
        _row("grinder", "Grinder", None, [s.grinder_name for s in sessions]),
        _row("grind_setting", "Grind setting", None, [s.grind_setting for s in sessions]),
        _row("brew_time_s", "Brew time", "s", [s.brew_time_s for s in sessions]),
        _row("brewer", "Brewer", None, [s.brewer_name for s in sessions]),
        _row("filter", "Filter", None, [s.filter_name for s in sessions]),
        _row("objective", "Objective", None, [s.objective_text or s.objective for s in sessions]),
        *[_row(a, a.capitalize(), "0–5", rv(a)) for a in _SENSORY],
        _row("enjoyment", "Enjoyment", "1–10", rv("enjoyment")),
        _row("observed_notes", "Observed notes", None, [", ".join(r.observed_notes) if r and r.observed_notes else None for r in reviews]),
        _row("objective_met", "Objective met", None, rv("objective_met")),
        _row("would_repeat", "Would repeat", None, rv("would_repeat")),
    ]
    caution = SAMPLE_CAUTION.format(n=len(sessions))
    grinders = {s.grinder_id for s in sessions if s.grind_setting}
    if len(grinders) > 1:
        caution += GRINDER_CAUTION
    return Comparison(
        kind="sessions", ids=[s.id for s in sessions],
        columns=[f"#{s.id} · {s.brewed_at.date().isoformat()}" for s in sessions],
        rows=rows, caution=caution,
    )  # fmt: skip


def compare_versions(db: Session, ids: list[int]) -> Comparison:
    versions = [get_version(db, i) for i in _ids(ids, "ids")]
    reads = [version_read(db, v) for v in versions]
    names = [db.get(Recipe, v.recipe_id).name for v in versions]
    enjoyment = []
    for v in versions:
        values = list(
            db.scalars(
                select(BrewReview.enjoyment)
                .join(BrewSession, BrewSession.id == BrewReview.session_id)
                .where(BrewSession.recipe_version_id == v.id, BrewSession.status == "completed", BrewReview.enjoyment.is_not(None))
            )
        )
        enjoyment.append(f"{mean_text(values)} (n={len(values)})" if values else None)
    base = versions[0]
    rows = [
        _row("recipe", "Recipe", None, [f"{n} v{r.version_number}" for n, r in zip(names, reads)]),
        _row("changed", "Changed vs first", None, [", ".join(changed_variables(db, base, v)) or "—" for v in versions]),
        _row("dose_mg", "Dose", "mg", [r.dose_mg for r in reads]),
        _row("water_mg", "Water", "mg", [r.water_mg for r in reads]),
        _row("ratio", "Ratio", None, [r.ratio for r in reads]),
        _row("water_temp_c", "Temperature", "°C", [r.water_temp_c for r in reads]),
        _row("grinder", "Grinder", None, [r.grinder_name for r in reads]),
        _row("grind_setting", "Grind setting", None, [r.grind_setting for r in reads]),
        _row("target_time_s", "Target time", "s", [r.target_time_s for r in reads]),
        _row("brewer", "Brewer", None, [r.brewer_name for r in reads]),
        _row("filter", "Filter", None, [r.filter_name for r in reads]),
        _row("steps", "Steps", None, [len(r.steps) for r in reads]),
        _row("brews", "Completed brews", None, [r.session_count for r in reads]),
        _row("enjoyment", "Mean enjoyment", "1–10", enjoyment),
    ]
    return Comparison(
        kind="versions", ids=[v.id for v in versions],
        columns=[f"{n} v{v.version_number}" for n, v in zip(names, versions)],
        rows=rows, caution=SAMPLE_CAUTION.format(n=sum(r.session_count for r in reads)).replace(" brews compared", " brews behind these versions"),
    )  # fmt: skip


def coffee_brewing(db: Session, coffee_id: int) -> CoffeeBrewing:
    if db.get(Coffee, coffee_id) is None:
        raise NotFoundError("Coffee")
    recipes, _ = list_recipes(db, RecipeQuery(coffee_id=coffee_id, include_general=False, status="all", limit=50))
    recent, total = list_sessions(db, SessionQuery(coffee_id=coffee_id, limit=5))
    best, _ = list_sessions(db, SessionQuery(coffee_id=coffee_id, reviewed=True, sort="-enjoyment", limit=3))
    exps = db.scalars(
        select(BrewExperiment).where(BrewExperiment.coffee_id == coffee_id).order_by(BrewExperiment.updated_at.desc())
    )
    return CoffeeBrewing(
        coffee_id=coffee_id, preferred=get_preferred(db, coffee_id), recipes=recipes,
        recent_sessions=recent, best_sessions=[s for s in best if s.review and s.review.enjoyment],
        experiments=[experiment_read(db, e) for e in exps], session_count=total,
    )  # fmt: skip


def lab_overview(db: Session) -> LabOverview:
    recent, total = list_sessions(db, SessionQuery(limit=6))
    drafts, _ = list_sessions(db, SessionQuery(status="draft", limit=5))
    recipes, _ = list_recipes(db, RecipeQuery(limit=6))
    active = db.scalars(
        select(BrewExperiment).where(BrewExperiment.status == "active").order_by(BrewExperiment.updated_at.desc()).limit(6)
    )
    prefs = db.scalars(select(CoffeePreferredRecipe).order_by(CoffeePreferredRecipe.set_at.desc()).limit(8))
    reviewed = db.scalar(
        select(func.count()).select_from(BrewReview).join(BrewSession, BrewSession.id == BrewReview.session_id).where(BrewSession.status == "completed")
    )
    equipment = db.scalar(select(func.count()).select_from(Equipment).where(Equipment.archived_at.is_(None)))
    return LabOverview(
        recent_sessions=recent, drafts=drafts, recipes=recipes,
        active_experiments=[experiment_read(db, e) for e in active],
        preferred=[preferred_read(db, p) for p in prefs], equipment_count=equipment or 0,
        session_count=total, reviewed_count=reviewed or 0,
    )  # fmt: skip
