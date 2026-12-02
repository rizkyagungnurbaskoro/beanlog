"""Intelligence overview (6B) and the per-coffee insight used by Coffee Detail.

Insights are generated from the other modules and each one carries the records that justify it
(evidence links) and one existing workflow to act in. They never change data.
"""

from collections import defaultdict
from datetime import timedelta
from fractions import Fraction

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brewing.models import BrewExperiment
from app.core.errors import NotFoundError
from app.intelligence import stock as stock_mod
from app.intelligence.facts import Facts
from app.intelligence.period import Period, month_key
from app.intelligence.stats import first_label, group, mean, money, norm, round_minor
from app.intelligence.suggest import ALL, best_version, recommendations
from app.intelligence.taste import coffee_scores


def _insight(id_: str, severity: str, title: str, text: str, evidence: list[dict], action: dict) -> dict:
    return {"id": id_, "severity": severity, "title": title, "text": text, "evidence": evidence[:5], "action": action}


def overview(db: Session, facts: Facts, period: Period) -> dict:
    coffees = facts.coffees
    brews = [b for b in facts.brews if period.contains_date(b.day)]
    ass = [a for a in facts.assessments if period.contains_date(a.day)]
    bags = [b for b in facts.bags if period.contains_date(b.purchase_day)]
    explored = {a.coffee_id for a in ass if a.coffee_id} | {b.coffee_id for b in brews} | {b.coffee_id for b in bags}
    cs = [coffees[i] for i in explored if i in coffees]

    def distinct(fn) -> int:
        return len({norm(fn(c)) for c in cs if norm(fn(c))})

    cons = [c for c in facts.consumption if period.contains_date(c.day)]
    monthly: dict[tuple[str, str], list[int]] = defaultdict(list)
    for a in ass:
        if a.enjoyment is not None:
            monthly[(month_key(a.day), a.kind)].append(a.enjoyment)
    trend = [{"month": m, "kind": k, "n": len(v), "mean": mean(v)} for (m, k), v in sorted(monthly.items())]

    # insights
    st = stock_mod.stock(facts, ALL)
    rec = recommendations(db, facts)
    insights: list[dict] = []
    if st["low_stock"]:
        low = st["low_stock"]
        insights.append(_insight(
            "low-stock", "attention", f"{len(low)} bag{'s' if len(low) != 1 else ''} running low",
            f"At or below {int(st['low_stock_fraction'] * 100)}% of the purchased weight.",
            [{"label": f"{r['coffee']} ({round(r['remaining_mg'] / 1000)} g left)", "href": f"/bags/{r['bag_id']}"} for r in low],
            {"label": "Open inventory", "href": "/inventory"},
        ))  # fmt: skip
    unreviewed = [b for b in brews if not b.reviewed]
    if unreviewed:
        insights.append(_insight(
            "unreviewed", "info", f"{len(unreviewed)} brew{'s' if len(unreviewed) != 1 else ''} without a review",
            "Reviews are what makes recipe and taste summaries meaningful.",
            [{"label": f"{coffees[b.coffee_id].name} · {b.day}", "href": f"/lab/brews/{b.id}"} for b in sorted(unreviewed, key=lambda b: (b.brewed_at, b.id), reverse=True)],
            {"label": "Review brews", "href": "/lab/brews"},
        ))  # fmt: skip
    top = rec["brew_next"]["items"]
    if top and top[0]["kind"] == "evidence":
        t = top[0]
        insights.append(_insight(
            "brew-next", "info", f"Next brew: {t['coffee']['name']}", t["reasons"][0]["text"] + " " + t["reasons"][1]["text"],
            [{"label": t["coffee"]["name"], "href": f"/coffees/{t['coffee']['coffee_id']}"}], t["action"],
        ))  # fmt: skip
    if st["unused"]:
        insights.append(_insight(
            "unused", "info", f"{len(st['unused'])} coffee{'s' if len(st['unused']) != 1 else ''} not used lately",
            f"In stock and ready, with no brew or consumption for {st['unused_days']}+ days.",
            [{"label": u["coffee"], "href": f"/coffees/{u['coffee_id']}"} for u in st["unused"]], {"label": "Open inventory", "href": "/inventory"},
        ))  # fmt: skip
    unpriced = [b for b in bags if b.price_minor is None or b.currency is None]
    if unpriced:
        insights.append(_insight(
            "unpriced", "info", f"{len(unpriced)} purchase{'s' if len(unpriced) != 1 else ''} without a price",
            "Spending and cost per brew leave these out; they are unknown, not free.",
            [{"label": coffees[b.coffee_id].name, "href": f"/bags/{b.id}"} for b in unpriced], {"label": "Open inventory", "href": "/inventory"},
        ))  # fmt: skip
    for e in db.scalars(select(BrewExperiment).where(BrewExperiment.status == "active")):
        n = sum(1 for b in facts.brews if b.experiment_id == e.id)
        if n >= 3:
            insights.append(_insight(
                f"experiment-{e.id}", "info", f"Experiment “{e.title}” has {n} brews", "Enough to compare the arms and decide whether to conclude it.",
                [{"label": e.title, "href": f"/lab/experiments/{e.id}"}], {"label": "Open experiment", "href": f"/lab/experiments/{e.id}"},
            ))  # fmt: skip
    if st["repurchase"]:
        r = st["repurchase"][0]
        insights.append(_insight(
            "repurchase", "info", f"Consider buying {r['coffee']} again", " ".join(r["reasons"]),
            [{"label": r["coffee"], "href": f"/coffees/{r['coffee_id']}"}], {"label": "Open coffee", "href": f"/coffees/{r['coffee_id']}"},
        ))  # fmt: skip
    scored = [s for s in coffee_scores(facts, period).values() if s["score"] is not None]
    if len(scored) < 3:
        insights.append(_insight(
            "sparse", "info", "Not enough rated coffees for patterns yet", f"{len(scored)} coffee{'s have' if len(scored) != 1 else ' has'} a recorded enjoyment in this range; Taste DNA needs about three.",
            [], {"label": "Open the Sensory Journal", "href": "/journal"},
        ))  # fmt: skip

    return {
        "period": period.describe(),
        "explored": {"coffees": len(cs), "countries": distinct(lambda c: c.country), "processes": distinct(lambda c: c.process),
                     "varieties": distinct(lambda c: c.variety), "roasters": distinct(lambda c: c.roaster),
                     "visits": sum(1 for v in facts.visits if period.contains_date(v.day))},  # fmt: skip
        "brewing": {"completed": len(brews), "reviewed": sum(1 for b in brews if b.reviewed), "voided_excluded": facts.voided_brews},
        "tasting": {"brew_reviews": sum(1 for a in ass if a.kind == "brew"), "tastings": sum(1 for a in ass if a.kind == "tasting"),
                    "cupping_samples": sum(1 for a in ass if a.kind == "cupping"), "rated": sum(1 for a in ass if a.enjoyment is not None)},  # fmt: skip
        "consumption": {"total_mg": sum(c.mg for c in cons), "events": len(cons),
                        "note": "Net effective consumption: corrections applied, voided brews net to zero, discards and adjustments excluded."},  # fmt: skip
        "enjoyment_trend": trend,
        "insights": insights,
        "data_notes": {"cancelled_purchases_excluded": facts.cancelled_bags, "hidden_blind_samples": facts.cupping_hidden_samples},
    }  # fmt: skip


def coffee_insight(db: Session, facts: Facts, coffee_id: int) -> dict:
    c = facts.coffees.get(coffee_id)
    if c is None:
        raise NotFoundError("Coffee")
    s = coffee_scores(facts).get(coffee_id)
    brews = [b for b in facts.brews if b.coffee_id == coffee_id]
    bags = [b for b in facts.bags if b.coffee_id == coffee_id]
    held = [b for b in bags if b.active and b.remaining_mg > 0]
    cons = sum(x.mg for x in facts.consumption if x.coffee_id == coffee_id)
    cost: dict[str, Fraction] = defaultdict(Fraction)
    counted: dict[str, int] = defaultdict(int)
    bag_by = {b.id: b for b in bags}
    for br in brews:
        bag = bag_by.get(br.bag_id)
        if bag and bag.price_minor is not None and bag.currency and br.dose_mg:
            cost[bag.currency] += Fraction(bag.price_minor * br.dose_mg, bag.purchased_mg)
            counted[bag.currency] += 1
    est = stock_mod._estimate(facts, coffee_id, sum(b.remaining_mg for b in held), facts.today) if held else None
    rec = recommendations(db, facts)
    nxt = next((i for i in rec["brew_next"]["items"] if i["coffee"]["coffee_id"] == coffee_id), None)
    wish = next((i for i in rec["wishlist"]["items"] if i["coffee"]["coffee_id"] == coffee_id), None)
    return {
        "coffee_id": coffee_id,
        "assessments": s, "catalogue_rating": c.catalogue_rating,
        "brews": {"completed": len(brews), "reviewed": sum(1 for b in brews if b.reviewed),
                  "last": max((b.day for b in brews), default=None)},  # fmt: skip
        "recipe": best_version(facts, coffee_id),
        "stock": {"bags": len(held), "remaining_mg": sum(b.remaining_mg for b in held),
                  "ready": [b.freshness.rest_period_reached for b in held], "depletion": est},  # fmt: skip
        "consumed_mg": cons,
        "bean_cost_per_brew": [{"brews": counted[k], "average": money(round_minor(cost[k] / counted[k]), k)} for k in sorted(cost)],
        "brew_next": nxt, "wishlist_match": wish,
        "basis": "Your own records for this coffee only. Brew reviews, tastings and cupping samples are counted separately.",
    }  # fmt: skip
