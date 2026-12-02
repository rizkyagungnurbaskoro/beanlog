"""Exploration intelligence (6H): recorded places and discoveries only; no map or directory services.

Locations are exactly what was typed on visit records (a city or country is a text label). Blind,
unrevealed cupping samples contribute only to the session count: never a coffee, roaster or label.
"""

from collections import defaultdict
from datetime import date

from app.intelligence.facts import Facts
from app.intelligence.period import Period
from app.intelligence.stats import first_label, group, mean, norm


def exploration(facts: Facts, period: Period) -> dict:
    visits = [v for v in facts.visits if period.contains_date(v.day)]
    countries, cities = [], []
    for k, items in group(visits, lambda v: norm(v.country)).items():
        countries.append({"label": first_label(v.country for v in items), "visits": len(items), "venues": len({norm(v.venue) for v in items}),
                          "mean_enjoyment": mean(v.enjoyment for v in items), "rated": sum(1 for v in items if v.enjoyment is not None)})  # fmt: skip
    for k, items in group(visits, lambda v: (norm(v.city), norm(v.country))).items():
        cities.append({"label": first_label(v.city for v in items), "country": first_label(v.country for v in items), "visits": len(items),
                       "venues": len({norm(v.venue) for v in items})})  # fmt: skip
    venues = []
    for k, items in group(visits, lambda v: norm(v.venue)).items():
        last = max(items, key=lambda v: (v.day, v.id))
        rated = [v.enjoyment for v in items]
        venues.append({
            "label": last.venue, "visit_id": last.id, "kind": last.kind, "city": last.city, "country": last.country,
            "visits": len(items), "last_visited": last.day, "mean_enjoyment": mean(rated), "rated": sum(1 for r in rated if r is not None),
            "would_return": last.would_return,
        })  # fmt: skip
    ret = {"yes": sum(1 for v in visits if v.would_return is True), "no": sum(1 for v in visits if v.would_return is False),
           "unanswered": sum(1 for v in visits if v.would_return is None)}  # fmt: skip

    # tasting discoveries: coffees whose first recorded assessment of any kind falls in the range
    first: dict[int, date] = {}
    for a in sorted(facts.assessments, key=lambda a: (a.at, a.id)):
        if a.coffee_id is not None:
            first.setdefault(a.coffee_id, a.day)
    discoveries = sorted(
        ({"coffee_id": cid, "name": facts.coffees[cid].name, "roaster": facts.coffees[cid].roaster, "country": facts.coffees[cid].country, "first_assessed": d}
         for cid, d in first.items() if period.contains_date(d)),
        key=lambda r: (r["first_assessed"], r["coffee_id"]), reverse=True,
    )  # fmt: skip
    tastings = [a for a in facts.assessments if a.source == "tasting" and period.contains_date(a.day)]
    contexts: dict[str, int] = defaultdict(int)
    for a in tastings:
        contexts[a.kind] += 1
    return {
        "period": period.describe(),
        "note": "Built only from your visit, tasting and cupping records. Places are the text you typed; nothing is looked up.",
        "totals": {"visits": len(visits), "venues": len(venues), "cities": len(cities), "countries": len(countries),
                   "tastings": len(tastings), "cupping_sessions": facts.cupping_sessions, "discoveries": len(discoveries)},  # fmt: skip
        "would_return": ret,
        "countries": sorted(countries, key=lambda r: (-r["visits"], (r["label"] or "").casefold())),
        "cities": sorted(cities, key=lambda r: (-r["visits"], (r["label"] or "").casefold())),
        "venues": sorted(venues, key=lambda r: (-r["visits"], r["label"].casefold()))[:30],
        "discoveries": discoveries[:20],
    }  # fmt: skip
