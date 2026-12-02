"""Transparent, rule-based starting recipes (no external service, no learning).

Every reason carries its basis so the UI can separate:
- ``general_guidance``   common brewing starting points (not coffee-specific facts),
- ``coffee_information`` what the coffee record says (roast level, process) and the
                         conservative, commonly suggested adjustment it motivates,
- ``your_preference``    the owner's preferred recipe for this coffee,
- ``personal_history``   the owner's own reviewed brews of this coffee,
- ``hypothesis``         suggested experiments toward an objective (never a promise).
Missing coffee information is reported, never invented. The starting recipe stays
conservative; objectives produce single-variable experiment suggestions instead.
"""

from dataclasses import dataclass, field
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brewing.models import BrewReview, BrewSession, CoffeePreferredRecipe, Equipment, Recipe, RecipeVersion
from app.brewing.schemas import (
    Recommendation,
    RecommendationReason,
    RecommendationRequest,
    RecommendedStep,
    Suggestion,
)
from app.brewing.service import current_version, ratio_text, step_reads
from app.core.errors import ConflictError, NotFoundError
from app.inventory.models import CoffeeBag
from app.inventory.service import read_bag
from app.library.models import Coffee, CoffeeTastingNote


@dataclass
class Template:
    dose_mg: int
    water_mg: int
    temp_c: Optional[int]
    time_s: Optional[int]
    grind: str
    steps: list[tuple[str, Optional[int], Optional[int], str]] = field(default_factory=list)
    note: str = ""


def _pour_over_steps(water: int, dose: int) -> list[tuple[str, Optional[int], Optional[int], str]]:
    bloom = dose * 2
    first = (water * 3 // 5) // 1000 * 1000
    return [
        ("bloom", 0, bloom, "Pour about twice the dose of water, swirl gently, wait."),
        ("pour", 45, first, "Pour steadily in slow circles to about 60% of the water."),
        ("pour", 90, water, "Pour the rest, keeping the water level steady."),
        ("drawdown", None, None, "Let it drain; note when the bed is dry."),
    ]


TEMPLATES: dict[str, Template] = {
    "pour_over": Template(15_000, 250_000, 93, 180, "medium-fine (around table-salt texture)",
                          note="A common pour-over starting point: 1:16.7, 93 °C, about 3 minutes."),
    "immersion": Template(15_000, 225_000, 94, 240, "medium-coarse",
                          [("pour", 0, 225_000, "Add all the water and make sure all grounds are wet."),
                           ("wait", 30, None, "Steep."), ("stir", 210, None, "Stir gently or break the crust."),
                           ("press", 240, None, "Press or drain.")],
                          "A common full-immersion starting point: 1:15, 4 minutes."),
    "aeropress": Template(15_000, 220_000, 90, 120, "medium-fine",
                          [("pour", 0, 220_000, "Add the water."), ("stir", 10, None, "Stir a few times."),
                           ("press", 90, None, "Press gently for about 30 seconds.")],
                          "A common AeroPress starting point: 1:14.7, 90 °C, 2 minutes."),
    "espresso": Template(18_000, 36_000, 93, 28, "fine (espresso)",
                         [("other", 0, 36_000, "Pull until the cup weighs the target.")],
                         "A common espresso starting point: 18 g in, 36 g out (water = beverage yield), about 28 s."),
    "cold_brew": Template(100_000, 800_000, None, 57_600, "coarse",
                          [("pour", 0, 800_000, "Combine with cold or room-temperature water."),
                           ("wait", 60, None, "Steep in the fridge."), ("other", 57_600, None, "Filter.")],
                          "A common cold-brew concentrate starting point: 1:8, about 16 hours."),
    "other": Template(15_000, 250_000, 93, None, "medium", note="A generic 1:16.7 starting point."),
}


def _roast_class(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    t = text.casefold()
    if "dark" in t or "espresso roast" in t or "french" in t or "italian" in t:
        return "dark"
    if "light" in t or "nordic" in t or "filter" in t or "cinnamon" in t:
        return "light"
    if "medium" in t or "omni" in t or "city" in t:
        return "medium"
    return None


def _process_class(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    t = text.casefold()
    if any(w in t for w in ("anaerobic", "carbonic", "natural", "dry", "honey", "ferment", "infused")):
        return "fruit_forward"
    if "washed" in t or "wet" in t:
        return "washed"
    return None


def _clip(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


# Objective -> ordered single-variable experiment ideas: (variable, direction, delta, rationale).
# "grind" deltas are descriptive because settings are grinder-specific.
OBJECTIVE_IDEAS: dict[str, list[tuple[str, str, Any, str]]] = {
    "sweetness": [
        ("grind", "finer", "1–2 steps finer on your grinder",
         "A thin or sour cup is often under-extracted; a little more extraction often reads as sweeter — up to the point where bitterness appears."),
        ("water_temp_c", "hotter", 2, "Hotter water extracts more; worth trying if the cup tastes sharp or hollow."),
    ],
    "clarity": [
        ("grind", "coarser", "1–2 steps coarser on your grinder",
         "Coarser grounds usually drain faster with fewer fines, which many brewers associate with a cleaner, more separated cup."),
        ("ratio", "longer", 17, "A slightly longer ratio dilutes body, which can make flavours easier to tell apart."),
    ],
    "floral": [
        ("water_temp_c", "cooler", -2,
         "Some brewers find delicate aromatics easier to notice with slightly cooler water and gentle pours. Florals depend mostly on the coffee itself."),
        ("grind", "coarser", "1 step coarser on your grinder", "Less extraction can let lighter aromatics show instead of heavier notes."),
    ],
    "acidity": [
        ("grind", "coarser", "1–2 steps coarser on your grinder",
         "Acids extract early; a slightly lower extraction tends to keep acidity more prominent relative to sweetness and bitterness."),
        ("water_temp_c", "cooler", -2, "Cooler water lowers extraction a little."),
    ],
    "body": [
        ("ratio", "shorter", 15, "A shorter ratio (more coffee per water) gives a heavier, more concentrated cup."),
        ("grind", "finer", "1 step finer on your grinder", "More extraction and fines usually add perceived body."),
    ],
    "less_bitterness": [
        ("grind", "coarser", "1–2 steps coarser on your grinder", "Bitterness often rises with over-extraction; coarser grounds reduce it."),
        ("water_temp_c", "cooler", -3, "Cooler water extracts bitter compounds more slowly."),
    ],
    "less_astringency": [
        ("grind", "coarser", "1–2 steps coarser on your grinder",
         "Drying astringency is often linked to fines and slow, stalled drawdowns; coarser grounds help."),
        ("agitation", "gentler", "pour more gently and skip the final stir/swirl", "Less agitation moves fewer fines into the filter bed."),
    ],
}
NOTE_IDEA_INTRO = (
    "No brewing parameter reliably produces a specific descriptor. These ideas target "
    "sweetness and clarity, which often help a coffee's own character come through."
)


def suggestions_for(objective: Optional[str], dose: int, water: int, temp: Optional[int]) -> list[Suggestion]:
    if objective is None:
        return []
    ideas = OBJECTIVE_IDEAS.get(objective)
    if ideas is None:  # tasting_note / custom
        ideas = OBJECTIVE_IDEAS["sweetness"][:1] + OBJECTIVE_IDEAS["clarity"][:1]
    out: list[Suggestion] = []
    for variable, direction, delta, rationale in ideas:
        change: dict[str, Any]
        if variable == "water_temp_c":
            if temp is None:
                continue
            change = {"water_temp_c": _clip(temp + delta, 80, 100)}
        elif variable == "ratio":
            change = {"water_mg": dose * delta}
        else:
            change = {variable: delta}
        out.append(Suggestion(variable=variable, direction=direction, change=change, rationale=rationale, basis="hypothesis"))
    return out


def _best_personal(db: Session, coffee_id: int, method: str) -> Optional[tuple[BrewSession, BrewReview]]:
    row = db.execute(
        select(BrewSession, BrewReview)
        .join(BrewReview, BrewReview.session_id == BrewSession.id)
        .where(
            BrewSession.coffee_id == coffee_id,
            BrewSession.method == method,
            BrewSession.status == "completed",
            BrewReview.enjoyment.is_not(None),
        )
        .order_by(BrewReview.enjoyment.desc(), BrewSession.brewed_at.desc())
        .limit(1)
    ).first()
    return (row[0], row[1]) if row else None


def _pick(db: Session, category: str, requested: Optional[int]) -> Optional[Equipment]:
    if requested is not None:
        item = db.get(Equipment, requested)
        if item is None or item.category != category:
            raise NotFoundError("Equipment")
        return item
    return db.scalar(
        select(Equipment)
        .where(Equipment.category == category, Equipment.archived_at.is_(None))
        .order_by(Equipment.id)
        .limit(1)
    )


def recommend(db: Session, req: RecommendationRequest) -> Recommendation:
    coffee = db.get(Coffee, req.coffee_id)
    if coffee is None:
        raise NotFoundError("Coffee")
    notes = list(
        db.scalars(
            select(CoffeeTastingNote.note).where(CoffeeTastingNote.coffee_id == coffee.id).order_by(CoffeeTastingNote.position)
        )
    )
    tpl = TEMPLATES[req.method]
    reasons: list[RecommendationReason] = []
    cautions: list[str] = []
    missing: list[str] = []
    dose, water, temp, time_s = tpl.dose_mg, tpl.water_mg, tpl.temp_c, tpl.time_s
    grind_guidance = tpl.grind
    grind_setting: Optional[str] = None
    steps = [RecommendedStep(kind=k, start_s=s, water_target_mg=w, instruction=i) for k, s, w, i in tpl.steps]
    is_generic = True
    name = f"{coffee.name} — starting recipe"

    def reason(parameter: str, basis: str, text: str) -> None:
        reasons.append(RecommendationReason(parameter=parameter, basis=basis, text=text))

    # 1. Personal sources win over general guidance.
    pref = db.get(CoffeePreferredRecipe, coffee.id)
    pref_version: Optional[RecipeVersion] = None
    if pref is not None:
        recipe = db.get(Recipe, pref.recipe_id)
        if recipe.method == req.method:
            pref_version = db.get(RecipeVersion, pref.recipe_version_id) if pref.recipe_version_id else current_version(db, recipe.id)
            name = f"{recipe.name} (your preferred recipe)"
    best = _best_personal(db, coffee.id, req.method)
    if pref_version is not None:
        v = pref_version
        dose, water, temp, time_s, grind_setting = v.dose_mg, v.water_mg, v.water_temp_c, v.target_time_s, v.grind_setting
        steps = [RecommendedStep(**s.model_dump(exclude={"position"})) for s in step_reads(db, v.id)]
        is_generic = False
        reason("recipe", "your_preference", f"You marked this recipe (v{v.version_number}) as preferred for this coffee.")
    elif best is not None:
        s, r = best
        dose = s.dose_mg or dose
        water = s.water_mg or s.planned_water_mg or water
        temp = s.water_temp_c if s.water_temp_c is not None else temp
        time_s = s.brew_time_s or time_s
        grind_setting = s.grind_setting
        is_generic = False
        name = f"{coffee.name} — from your best brew"
        reason("recipe", "personal_history",
               f"Based on your highest-rated brew of this coffee ({r.enjoyment}/10). One good brew is a "
               "useful starting point, not proof that these values are optimal.")
    else:
        reason("recipe", "general_guidance", tpl.note)

    # 2. Coffee information (only what is recorded), applied conservatively to general guidance.
    roast = _roast_class(coffee.roast_level)
    process = _process_class(coffee.process)
    if coffee.roast_level is None:
        missing.append("roast level")
    if coffee.process is None:
        missing.append("process")
    if is_generic and temp is not None and req.method != "cold_brew":
        if roast == "light":
            temp = _clip(temp + 2, 80, 100)
            reason("water_temp_c", "coffee_information",
                   f"Roast level is recorded as “{coffee.roast_level}”. Lighter roasts are commonly brewed a little hotter because they extract less readily.")
        elif roast == "dark":
            temp = _clip(temp - 4, 80, 100)
            grind_guidance = f"{grind_guidance}; a touch coarser for darker roasts"
            reason("water_temp_c", "coffee_information",
                   f"Roast level is recorded as “{coffee.roast_level}”. Darker roasts extract readily and turn bitter sooner, so cooler water is a common starting point.")
        elif roast is None and coffee.roast_level:
            reason("water_temp_c", "general_guidance",
                   f"The roast description “{coffee.roast_level}” isn't a recognised light/medium/dark label, so the general temperature is kept.")
        if process == "fruit_forward":
            temp = _clip(temp - 1, 80, 100)
            reason("water_temp_c", "coffee_information",
                   f"Process is recorded as “{coffee.process}”. Fruit-forward, fermentation-heavy lots can taste heavy at high extraction; "
                   "starting slightly cooler is a cautious choice. Process alone does not determine the right recipe.")
    if is_generic and roast is None and process is None:
        reason("recipe", "general_guidance",
               "Roast level and process are unknown or unrecognised, so this is a generic starting recipe.")

    # 3. Equipment the owner actually has.
    brewer = _pick(db, "brewer", req.brewer_id)
    grinder = _pick(db, "grinder", req.grinder_id)
    filt = _pick(db, "filter", req.filter_id)
    if grinder is not None:
        convention = f" Its scale: {grinder.setting_convention}." if grinder.setting_convention else ""
        reason("grind_setting", "general_guidance",
               f"Grind settings are specific to each grinder; aim for {grind_guidance} on your {grinder.name}.{convention} "
               "Settings from other grinders or recipes are not comparable.")
    else:
        reason("grind_setting", "general_guidance", f"Aim for {grind_guidance}. Register a grinder to keep settings with your recipes.")

    # 4. Quantity and resting (never blocking).
    bags: list[Any] = []
    if req.bag_id is not None:
        bag = db.get(CoffeeBag, req.bag_id)
        if bag is None or bag.coffee_id != coffee.id:
            raise ConflictError("bag_other_coffee", "Choose a bag of this coffee.")
        bags = [read_bag(db, req.bag_id)]
    else:
        ids = db.scalars(
            select(CoffeeBag.id).where(CoffeeBag.coffee_id == coffee.id, CoffeeBag.finished_at.is_(None), CoffeeBag.cancelled_at.is_(None))
        )
        bags = [read_bag(db, i) for i in ids]
    available = sum(b.remaining_weight_mg for b in bags)
    if not bags or available == 0:
        cautions.append("No coffee from this coffee is in stock; register a bag before brewing.")
    elif available < dose:
        water = water * available // dose
        dose = available
        cautions.append(f"Only {available / 1000:g} g left, so the recipe was scaled down to use it (same ratio).")
    elif available < dose * 2 and req.objective:
        cautions.append("There is enough for one brew; comparing a baseline with a variation needs at least two.")
    for b in bags:
        f = b.freshness
        if f.rest_period_reached is False and f.ready_from is not None:
            cautions.append(
                f"Bag #{b.id} is still within your resting preference (ready from {f.ready_from.isoformat()}). You can brew it anyway."
            )
    if is_generic and req.method == "pour_over":
        steps = [RecommendedStep(kind=k, start_s=t, water_target_mg=w, instruction=i)
                 for k, t, w, i in _pour_over_steps(water, dose)]
    elif is_generic and water != tpl.water_mg:
        for step in steps:
            if step.water_target_mg is not None:
                step.water_target_mg = step.water_target_mg * water // tpl.water_mg

    # 5. Objective -> experiment ideas, never applied silently.
    suggestions = suggestions_for(req.objective, dose, water, temp)
    if req.objective in ("tasting_note", "custom"):
        source = "the roaster's tasting note" if req.objective == "tasting_note" else "your objective"
        reason("objective", "hypothesis", f"Target “{req.objective_text}” ({source}). {NOTE_IDEA_INTRO}")
    elif req.objective:
        reason("objective", "hypothesis",
               "Brew this starting recipe first as your baseline, then change one variable at a time using the suggestions. "
               "Results can't be guaranteed; your reviews will show what works for you.")

    return Recommendation(
        coffee_id=coffee.id, method=req.method, name=name, is_generic=is_generic,
        dose_mg=dose, water_mg=water, ratio=ratio_text(dose, water) or "", water_temp_c=temp,
        grind_guidance=grind_guidance, grind_setting=grind_setting, target_time_s=time_s,
        brewer_id=brewer.id if brewer else None, grinder_id=grinder.id if grinder else None,
        filter_id=filt.id if filt else None, steps=steps, reasons=reasons, suggestions=suggestions,
        known={
            "roast_level": coffee.roast_level, "process": coffee.process, "country": coffee.country,
            "variety": coffee.variety, "tasting_notes": ", ".join(notes) or None,
        },
        missing=missing, cautions=cautions,
    )  # fmt: skip
