"""Brewing intelligence (6E): what the owner's own reviewed brews show. Observational only.

Nothing here claims that a recipe, grinder setting or dose CAUSES a rating. Groups with fewer than
``MIN_REVIEWS`` reviews are flagged provisional. Grinder settings are compared only inside one
grinder (and one method): a "14" on one grinder says nothing about a "14" on another, and settings
are compared as the exact text recorded, never as numbers across contexts.
"""

from collections import defaultdict
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brewing.experiments import experiment_read
from app.brewing.models import BrewExperiment
from app.intelligence.facts import BrewFact, Facts
from app.intelligence.period import Period, month_key
from app.intelligence.stats import group, mean, sd

MIN_REVIEWS = 3
CAUTION = (
    "Observational summaries of your own brews. A higher average for a recipe or grinder setting does not "
    "show that it caused the rating: coffee, freshness, water and mood vary too."
)


def _spread(items: list[BrewFact]) -> dict:
    e = [b.enjoyment for b in items if b.enjoyment is not None]
    return {
        "brews": len(items), "reviewed": len(e), "mean": mean(e), "min": min(e) if e else None, "max": max(e) if e else None,
        "sd": sd(e), "range": (max(e) - min(e)) if e else None,
        "would_repeat": sum(1 for b in items if b.would_repeat is True),
        "provisional": len(e) < MIN_REVIEWS,
    }  # fmt: skip


def _ratio(b: BrewFact) -> Optional[float]:
    if b.dose_mg and b.water_mg:
        return b.water_mg / b.dose_mg
    return None


def brewing(db: Session, facts: Facts, period: Period) -> dict:
    brews = [b for b in facts.brews if period.contains_date(b.day)]
    coffees = facts.coffees

    by_coffee = []
    for cid, items in group(brews, lambda b: b.coffee_id).items():
        s = _spread(items)
        by_coffee.append({"coffee_id": cid, "name": coffees[cid].name, "last_brewed": max(b.day for b in items), **s})
    most_enjoyed = sorted((r for r in by_coffee if r["mean"] is not None), key=lambda r: (-r["mean"], -r["reviewed"], r["name"].casefold(), r["coffee_id"]))[:8]

    recipes = []
    for (cid, vid), items in group([b for b in brews if b.version_id], lambda b: (b.coffee_id, b.version_id)).items():
        recipes.append({"coffee_id": cid, "coffee": coffees[cid].name, "version_id": vid,
                        "recipe": facts.version_labels.get(vid, f"Version {vid}"),
                        "last_brewed": max(b.day for b in items), **_spread(items)})  # fmt: skip
    best = sorted((r for r in recipes if r["mean"] is not None), key=lambda r: (-r["mean"], -r["reviewed"], r["coffee"].casefold(), r["version_id"]))[:10]
    repeatability = sorted(
        (
            {**r, "label": "consistent" if r["range"] <= 1 else ("variable" if r["range"] >= 3 else "somewhat variable")}
            for r in recipes if r["reviewed"] >= MIN_REVIEWS
        ),
        key=lambda r: (-r["range"], r["coffee"].casefold(), r["version_id"]),
    )  # fmt: skip

    # frequency
    dates = [b.day for b in brews]
    start = period.date_from or (min(dates) if dates else None)
    end = period.date_to or facts.today
    days = (end - start).days + 1 if start and end >= start else 0
    by_month: dict[str, int] = defaultdict(int)
    by_method: dict[str, int] = defaultdict(int)
    for b in brews:
        by_month[month_key(b.day)] += 1
        by_method[b.method] += 1
    frequency = {
        "brews": len(brews), "days": days, "per_week": round(len(brews) / days * 7, 2) if days >= 7 else None,
        "reviewed": sum(1 for b in brews if b.reviewed), "voided_excluded": facts.voided_brews,
        "monthly": [{"month": m, "brews": n} for m, n in sorted(by_month.items())],
        "methods": [{"method": m, "brews": n} for m, n in sorted(by_method.items(), key=lambda kv: (-kv[1], kv[0]))],
    }  # fmt: skip

    # effective dose and ratio, monthly per method (methods differ too much to pool)
    trend = []
    for (m, method), items in sorted(group(brews, lambda b: (month_key(b.day), b.method)).items()):
        doses = [b.dose_mg / 1000 for b in items if b.dose_mg]
        ratios = [_ratio(b) for b in items]
        trend.append({"month": m, "method": method, "brews": len(items), "dose_n": len(doses), "mean_dose_g": mean(doses, 1),
                      "ratio_n": sum(1 for r in ratios if r), "mean_ratio": mean(ratios, 1)})  # fmt: skip

    # grinder settings, only within the same grinder and method
    grinders = []
    with_grinder = [b for b in brews if b.grinder_key and b.grind_setting]
    for (gkey, method), items in group(with_grinder, lambda b: (b.grinder_key, b.method)).items():
        settings = []
        for setting, sub in group(items, lambda b: b.grind_setting).items():
            settings.append({"setting": setting, **_spread(sub)})
        settings.sort(key=lambda r: (-(r["mean"] or 0), -r["reviewed"], r["setting"]))
        grinders.append({"grinder": items[0].grinder_label, "method": method, "comparable": sum(1 for s in settings if s["reviewed"] > 0) >= 2,
                         "settings": settings})  # fmt: skip
    grinders.sort(key=lambda g: (not g["comparable"], g["grinder"].casefold(), g["method"]))
    unassigned = sum(1 for b in brews if not b.grinder_key or not b.grind_setting)

    # experiments: reuse the Brewing Lab service for arms and outcomes
    exps = list(db.scalars(select(BrewExperiment).order_by(BrewExperiment.created_at.desc(), BrewExperiment.id.desc())))
    concluded = []
    for e in [x for x in exps if x.status == "concluded"][:10]:
        r = experiment_read(db, e, detail=True)
        concluded.append({
            "id": e.id, "title": e.title, "coffee_id": e.coffee_id, "coffee": r.coffee_name, "objective": e.objective,
            "concluded_at": e.concluded_at, "conclusion": e.conclusion,
            "preferred_version_id": e.preferred_version_id, "brews": r.brew_count,
            "arms": [{"label": a.label, "role": a.role, "changed": a.changed_variables, "brews": a.stats.brew_count,
                      "reviewed": a.stats.reviewed_count, "mean_enjoyment": a.stats.mean_enjoyment,
                      "preferred": a.version.id == e.preferred_version_id} for a in r.arms],
        })  # fmt: skip
    experiments = {"active": sum(1 for e in exps if e.status == "active"), "concluded_total": sum(1 for e in exps if e.status == "concluded"),
                   "concluded": concluded}  # fmt: skip
    return {
        "period": period.describe(), "caution": CAUTION, "min_reviews": MIN_REVIEWS,
        "most_enjoyed": most_enjoyed, "coffees": sorted(by_coffee, key=lambda r: (-r["brews"], r["name"].casefold()))[:20],
        "best_recipes": best, "repeatability": repeatability, "frequency": frequency, "dose_ratio": trend,
        "grinders": grinders, "grinder_unassigned": unassigned, "experiments": experiments,
    }  # fmt: skip
