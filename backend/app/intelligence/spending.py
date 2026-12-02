"""Spending intelligence (6F). Integer minor units per original currency; currencies are never summed.

- A purchase is a non-cancelled bag, dated by ``purchased_on`` (the record's creation day if unset).
- A bag without price or currency has an UNKNOWN price: it is counted, never treated as free.
- Bean cost per brew = dose x the bag's own price per gram (exact fractions, rounded once per total).
  It is bean cost only: no water, energy, filters, equipment or exchange rates.
- Brews use their effective (corrected) dose; voided brews are not in the facts at all.
"""

from collections import defaultdict
from fractions import Fraction

from app.intelligence.facts import BagFact, Facts
from app.intelligence.period import Period, month_key
from app.intelligence.stats import money, per_gram_display, round_minor

METHOD = (
    "Spending is grouped by each purchase's own currency and never converted or combined. A bag with no "
    "recorded price is counted as 'unknown', not as free. Cancelled purchases are excluded."
)
BREW_METHOD = (
    "Bean cost per brew = effective dose × the price per gram of the bag it was brewed from (bean cost only; "
    "no water, energy, filters or equipment). Voided brews are excluded; corrected doses are used."
)


def _priced(b: BagFact) -> bool:
    return b.price_minor is not None and b.currency is not None


def _roll(bags: list[BagFact]) -> list[dict]:
    """Per currency: purchases, total, purchased weight and cost per gram (priced bags only)."""
    by_cur: dict[str, list[BagFact]] = defaultdict(list)
    for b in bags:
        if _priced(b):
            by_cur[b.currency].append(b)  # type: ignore[index]
    out = []
    for cur in sorted(by_cur):
        items = by_cur[cur]
        total = sum(b.price_minor for b in items)  # type: ignore[misc]
        weight = sum(b.purchased_mg for b in items)
        out.append({
            "currency": cur, "purchases": len(items), "total": money(total, cur), "weight_mg": weight,
            "cost_per_gram": per_gram_display(total, weight, cur),
        })  # fmt: skip
    return out


def spending(facts: Facts, period: Period) -> dict:
    bags = [b for b in facts.bags if period.contains_date(b.purchase_day)]
    priced = [b for b in bags if _priced(b)]
    unpriced = [b for b in bags if not _priced(b)]

    # monthly, per currency (only months with purchases: no invented zero months)
    months: dict[tuple[str, str], list[BagFact]] = defaultdict(list)
    for b in priced:
        months[(month_key(b.purchase_day), b.currency)].append(b)  # type: ignore[arg-type]
    monthly = [
        {"month": m, "currency": cur, "purchases": len(items), "total": money(sum(b.price_minor for b in items), cur)}  # type: ignore[misc]
        for (m, cur), items in sorted(months.items())
    ]  # fmt: skip

    def breakdown(key_fn, label_fn) -> list[dict]:
        groups: dict[tuple, list[BagFact]] = defaultdict(list)
        for b in priced:
            groups[(key_fn(b), b.currency)].append(b)
        rows = []
        for (k, cur), items in groups.items():
            total = sum(b.price_minor for b in items)  # type: ignore[misc]
            weight = sum(b.purchased_mg for b in items)
            rows.append({
                "id": k, "label": label_fn(k), "currency": cur, "purchases": len(items), "total": money(total, cur),
                "weight_mg": weight, "cost_per_gram": per_gram_display(total, weight, cur),
            })  # fmt: skip
        return sorted(rows, key=lambda r: (r["currency"], -r["total"]["minor"], r["label"].casefold(), r["id"] or 0))

    coffees = facts.coffees
    by_coffee = breakdown(lambda b: b.coffee_id, lambda k: coffees[k].name)
    by_roaster = breakdown(
        lambda b: coffees[b.coffee_id].roaster_id, lambda k: next((c.roaster for c in coffees.values() if c.roaster_id == k), None) or "No roaster"
    )

    # bean cost per brew
    bag_by_id = {b.id: b for b in facts.bags}
    brews = [b for b in facts.brews if period.contains_date(b.day)]
    cost: dict[str, Fraction] = defaultdict(Fraction)
    counted: dict[str, int] = defaultdict(int)
    per_coffee: dict[tuple[int, str], list] = defaultdict(list)
    unknown_cost = 0
    for br in brews:
        bag = bag_by_id.get(br.bag_id)
        if bag is None or not _priced(bag) or br.dose_mg is None:
            unknown_cost += 1
            continue
        c = Fraction(bag.price_minor * br.dose_mg, bag.purchased_mg)  # type: ignore[operator]
        cost[bag.currency] += c  # type: ignore[index]
        counted[bag.currency] += 1  # type: ignore[index]
        per_coffee[(br.coffee_id, bag.currency)].append(c)  # type: ignore[arg-type]
    brew_cost = [
        {"currency": cur, "brews": counted[cur], "total": money(round_minor(cost[cur]), cur),
         "average": money(round_minor(cost[cur] / counted[cur]), cur)}
        for cur in sorted(cost)
    ]  # fmt: skip
    brew_cost_by_coffee = sorted(
        (
            {"coffee_id": cid, "label": coffees[cid].name, "currency": cur, "brews": len(v),
             "average": money(round_minor(sum(v, Fraction(0)) / len(v)), cur)}
            for (cid, cur), v in per_coffee.items()
        ),
        key=lambda r: (r["currency"], -r["average"]["minor"], r["label"].casefold()),
    )  # fmt: skip
    total_weight = sum(b.purchased_mg for b in bags)
    priced_weight = sum(b.purchased_mg for b in priced)
    return {
        "period": period.describe(),
        "method": METHOD, "brew_cost_method": BREW_METHOD,
        "purchases": {"valid": len(bags), "priced": len(priced), "unknown_price": len(unpriced),
                      "cancelled_excluded": facts.cancelled_bags,
                      "weight_mg": total_weight, "priced_weight_mg": priced_weight},
        "coverage": {"price_share": None if not bags else round(len(priced) / len(bags), 3),
                     "weight_share": None if not total_weight else round(priced_weight / total_weight, 3)},
        "unknown_price_bags": [{"bag_id": b.id, "coffee_id": b.coffee_id, "coffee": coffees[b.coffee_id].name,
                                "purchased_on": b.purchased_on} for b in sorted(unpriced, key=lambda b: b.id)][:20],
        "by_currency": _roll(bags), "monthly": monthly, "by_coffee": by_coffee[:20], "by_roaster": by_roaster[:20],
        "brew_cost": {"by_currency": brew_cost, "by_coffee": brew_cost_by_coffee[:20],
                      "brews_in_range": len(brews), "brews_without_cost": unknown_cost},
    }  # fmt: skip
