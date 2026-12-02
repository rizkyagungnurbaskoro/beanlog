"""Inventory intelligence (6G): read-only; never creates, finishes or adjusts anything.

Consumption means NET effective consumption: consumption events plus the corrections that target
them, attributed to the original event's local day. Discards, adjustments and cancellations are
different things and are reported separately; a voided brew nets to zero.

Depletion estimates are deliberately conservative and shown as a range:
- observation window: the last ``WINDOW_DAYS`` days (clipped to the first consumption of the coffee);
- no estimate unless the window has >= ``MIN_EVENTS`` consumption events over >= ``MIN_SPAN_DAYS`` days;
- the early end uses the faster of the 28-day and whole-window rates, the late end the slower, so
  the range widens when habits changed.  Resting coffee is never blocked or discounted.
"""

from collections import defaultdict
from datetime import date, timedelta
from typing import Optional

from app.intelligence.facts import BagFact, Facts
from app.intelligence.period import Period, month_key
from app.intelligence.stats import mean

LOW_STOCK_FRACTION = 0.25  # provisional product default (same value as the inventory overview)
UNUSED_DAYS = 21
WINDOW_DAYS = 56
RECENT_DAYS = 28
MIN_EVENTS = 3
MIN_SPAN_DAYS = 14


def _bag_row(facts: Facts, b: BagFact) -> dict:
    c = facts.coffees[b.coffee_id]
    f = b.freshness
    return {
        "bag_id": b.id, "coffee_id": c.id, "coffee": c.name, "roaster": c.roaster,
        "remaining_mg": b.remaining_mg, "purchased_mg": b.purchased_mg,
        "remaining_fraction": round(b.remaining_mg / b.purchased_mg, 3) if b.purchased_mg else None,
        "roast_date": b.roast_date, "days_since_roast": f.days_since_roast, "ready_from": f.ready_from,
        "rest_period_reached": f.rest_period_reached, "rest_source": f.rest_source,
    }  # fmt: skip


def _estimate(facts: Facts, coffee_id: int, remaining_mg: int, today: date) -> dict:
    events = sorted((c for c in facts.consumption if c.coffee_id == coffee_id and c.day <= today), key=lambda c: c.at)
    window_start = today - timedelta(days=WINDOW_DAYS)
    in_window = [c for c in events if c.day >= window_start]
    if len(in_window) < MIN_EVENTS or (in_window[-1].day - in_window[0].day).days < MIN_SPAN_DAYS:
        return {"status": "insufficient_data", "events": len(in_window),
                "note": f"Needs at least {MIN_EVENTS} consumption events spanning {MIN_SPAN_DAYS}+ days in the last {WINDOW_DAYS} days."}  # fmt: skip
    span = max(1, (today - in_window[0].day).days)
    rate_all = sum(c.mg for c in in_window) / span  # mg per day over the observed span
    recent = [c for c in in_window if c.day >= today - timedelta(days=RECENT_DAYS)]
    rate_recent = sum(c.mg for c in recent) / min(RECENT_DAYS, span)
    fast, slow = max(rate_all, rate_recent), min(rate_all, rate_recent)
    if slow <= 0:
        return {"status": "insufficient_data", "events": len(in_window), "note": "No recent consumption to extrapolate from."}
    return {
        "status": "estimated", "events": len(in_window), "observed_days": span,
        "days_early": int(remaining_mg / fast), "days_late": int(remaining_mg / slow),
        "from_date": in_window[0].day,
        "note": f"Based on {len(in_window)} consumption events since {in_window[0].day.isoformat()}; habits change, so treat it as a range.",
    }  # fmt: skip


def stock(facts: Facts, period: Period) -> dict:
    today = facts.today
    active = [b for b in facts.bags if b.active and b.remaining_mg > 0]
    low = sorted(
        (b for b in active if b.remaining_mg <= b.purchased_mg * LOW_STOCK_FRACTION),
        key=lambda b: (b.remaining_mg / b.purchased_mg, b.id),
    )  # fmt: skip
    resting = sorted((b for b in active if b.freshness.rest_period_reached is False), key=lambda b: (b.freshness.ready_from, b.id))  # type: ignore[arg-type,return-value]
    ready = [b for b in active if b.freshness.rest_period_reached is True]
    unknown = [b for b in active if b.freshness.rest_period_reached is None]

    # consumption trend in range: monthly net effective consumption, with ledger context
    cons = [c for c in facts.consumption if period.contains_date(c.day)]
    monthly: dict[str, int] = defaultdict(int)
    for c in cons:
        monthly[month_key(c.day)] += c.mg
    other: dict[str, int] = defaultdict(int)
    corrected = 0
    for b in facts.bags:
        for e in b.events:
            if not period.contains_date(e.day):
                continue
            if e.type == "discard":
                other["discard_mg"] -= e.delta_mg
            elif e.type == "adjustment":
                other["adjustment_mg"] += e.delta_mg
            elif e.type == "correction":
                corrected += 1
    other["corrections"] = corrected

    # depletion for active bags, per coffee (rates are per coffee, remaining is per coffee's active stock)
    per_coffee_remaining: dict[int, int] = defaultdict(int)
    for b in active:
        per_coffee_remaining[b.coffee_id] += b.remaining_mg
    depletion = []
    for cid in sorted(per_coffee_remaining):
        est = _estimate(facts, cid, per_coffee_remaining[cid], today)
        depletion.append({"coffee_id": cid, "coffee": facts.coffees[cid].name, "remaining_mg": per_coffee_remaining[cid], **est})
    depletion.sort(key=lambda r: (r["status"] != "estimated", r.get("days_early", 10**6), r["coffee"].casefold()))

    # recently unused: stocked, ready or unknown freshness, nothing brewed or consumed lately
    last_use: dict[int, date] = {}
    for c in facts.consumption:
        last_use[c.coffee_id] = max(last_use.get(c.coffee_id, c.day), c.day)
    for br in facts.brews:
        last_use[br.coffee_id] = max(last_use.get(br.coffee_id, br.day), br.day)
    unused = []
    for cid, remaining in per_coffee_remaining.items():
        bags = [b for b in active if b.coffee_id == cid]
        if all(b.freshness.rest_period_reached is False for b in bags):
            continue  # still resting: not "unused"
        last = last_use.get(cid)
        idle = (today - last).days if last else None
        if last is None or idle >= UNUSED_DAYS:  # type: ignore[operator]
            unused.append({"coffee_id": cid, "coffee": facts.coffees[cid].name, "remaining_mg": remaining,
                           "last_used": last, "days_idle": idle})  # fmt: skip
    unused.sort(key=lambda r: (-(r["days_idle"] if r["days_idle"] is not None else 10**6), r["coffee"].casefold()))

    # repurchase suggestions: liked coffees with no stock left. Suggestions only.
    stocked = set(per_coffee_remaining)
    from app.intelligence.taste import coffee_scores  # local import: taste depends on facts only

    scores = coffee_scores(facts)
    last_bag: dict[int, BagFact] = {}
    for b in facts.bags:
        last_bag[b.coffee_id] = b
    repurchase = []
    for cid, bag in last_bag.items():
        c = facts.coffees[cid]
        if cid in stocked or c.archived:
            continue
        s = scores.get(cid)
        liked = c.repurchase == "yes" or (s is not None and s["score"] is not None and s["score"] >= 8)
        if not liked or c.repurchase == "no":
            continue
        reasons = []
        if c.repurchase == "yes":
            reasons.append("You marked it 'would buy again'.")
        if s and s["score"] is not None and s["score"] >= 8:
            reasons.append(f"Your assessments average {s['score']} / 10 across {s['assessments']} (coffee-level).")
        repurchase.append({"coffee_id": cid, "coffee": c.name, "roaster": c.roaster, "last_purchased": bag.purchase_day,
                           "reasons": reasons, "score": s["score"] if s else None})  # fmt: skip
    repurchase.sort(key=lambda r: (-(r["score"] or 0), r["coffee"].casefold(), r["coffee_id"]))

    return {
        "period": period.describe(),
        "method": "Counts use active, non-cancelled bags. Consumption is net of corrections; discard, adjustment, "
                  "correction and cancellation are never counted as consumption.",
        "low_stock_fraction": LOW_STOCK_FRACTION,
        "totals": {"active_bags": len(active), "remaining_mg": sum(b.remaining_mg for b in active),
                   "low": len(low), "resting": len(resting), "ready": len(ready), "unknown_freshness": len(unknown)},
        "low_stock": [_bag_row(facts, b) for b in low],
        "resting": [_bag_row(facts, b) for b in resting],
        "ready": [_bag_row(facts, b) for b in ready],
        "unknown_freshness": [_bag_row(facts, b) for b in unknown],
        "consumption": {
            "total_mg": sum(c.mg for c in cons), "events": len(cons),
            "monthly": [{"month": m, "mg": v} for m, v in sorted(monthly.items())],
            "discard_mg": other["discard_mg"], "adjustment_mg": other["adjustment_mg"], "corrections": other["corrections"],
        },
        "depletion": depletion,
        "depletion_method": f"Conservative range from the last {WINDOW_DAYS} days of net consumption; no estimate without "
                            f"{MIN_EVENTS}+ events over {MIN_SPAN_DAYS}+ days.",
        "unused": unused, "unused_days": UNUSED_DAYS, "repurchase": repurchase,
    }  # fmt: skip


def weekly_mean_g(facts: Facts, days: int = 28) -> Optional[float]:
    cutoff = facts.today - timedelta(days=days)
    total = sum(c.mg for c in facts.consumption if c.day > cutoff)
    return mean([total / 1000 / (days / 7)]) if total else None
