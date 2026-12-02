"""Personalised recommendations (6D): deterministic, explainable rules. No AI, no learning, no services.

Every recommendation carries ``kind``:
- ``evidence``    : grounded in your own recorded assessments of that coffee or of matching attributes;
- ``hypothesis``  : an experiment or an untested coffee. Nothing recorded supports it yet.

BREW NEXT scores each coffee you hold (active, non-cancelled bag with stock left), out of 100:
  enjoyment  0-40  40*(adjusted-1)/9. adjusted = (n*m + 1*g)/(n+1): m is the coffee-level mean of your
                   rated assessments (n of them), g your mean over all scored coffees (5.5 with none).
                   No assessments but a catalogue rating -> m = that rating, n = 1.  Nothing rated -> g
                   (neutral, flagged "untested"), never zero and never a guess.
  readiness  0-25  ready 25 | freshness unknown 15 | resting but ready within 3 days 10 | resting 0.
                   Resting coffee is never excluded: you may brew it; it just ranks lower.
  age        0-15  days since roast minus 14, capped at 15 (use older coffee first); 0 if roast date unknown.
  variety    0-20  days since you last brewed it x 20/14, capped at 20; never brewed -> 10.
Ties: higher total, then higher coffee-level mean, then longer since last brew, then lower coffee id.
The recipe offered is your preferred recipe for the coffee, else your best-reviewed version of it
(grinder settings are shown with their grinder, not compared across grinders).

WISHLIST MATCHES: a wishlist coffee scores 10 per attribute (origin, variety, process, roast level,
roaster) that belongs to a group you favour (>= 2 scored coffees, mean >= 7 and >= your overall mean),
and 5 per favoured descriptor found in its roaster notes. Ties: higher mean of the matched groups,
then name, then id. A coffee without any match is not recommended.

UNDEREXPLORED: attributes present in coffees you hold or wishlist that have no scored coffee, or only one.
EXPERIMENTS: for a reviewed recipe version (>= 2 reviews, mean < 8) with a clear profile signal
(bitterness or astringency >= 3.5, sweetness or clarity <= 2 on the 0-5 scale), the Brewing Lab's own
single-variable idea for that objective. A hypothesis to test, not an expected improvement.
"""

from collections import defaultdict
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brewing.models import BrewExperiment, RecipeVersion
from app.brewing.recommend import suggestions_for
from app.intelligence.facts import HIGH_ENJOYMENT, BagFact, Facts
from app.intelligence.period import Period
from app.intelligence.stats import first_label, group, mean, norm
from app.intelligence.taste import MIN_COFFEES, coffee_scores, favoured, taste_dna

ALL = Period()
TOP = 5


def _coffee_ref(facts: Facts, cid: int) -> dict:
    c = facts.coffees[cid]
    return {"coffee_id": cid, "name": c.name, "roaster": c.roaster}


def best_version(facts: Facts, coffee_id: int) -> Optional[dict]:
    """Preferred recipe if set, else the best-reviewed version (mean, then reviews, then lowest id)."""
    pref = facts.preferred.get(coffee_id)
    if pref and pref[1]:
        reviews = [b.enjoyment for b in facts.brews if b.coffee_id == coffee_id and b.version_id == pref[1] and b.enjoyment is not None]
        return {"version_id": pref[1], "label": facts.version_labels.get(pref[1], "Preferred recipe"), "source": "preferred",
                "reviewed": len(reviews), "mean": mean(reviews)}  # fmt: skip
    rows = []
    for vid, items in group([b for b in facts.brews if b.coffee_id == coffee_id and b.version_id], lambda b: b.version_id).items():
        e = [b.enjoyment for b in items if b.enjoyment is not None]
        if e:
            rows.append((-mean(e), -len(e), vid, len(e)))  # type: ignore[operator]
    if not rows:
        return None
    m, _, vid, n = sorted(rows)[0]
    return {"version_id": vid, "label": facts.version_labels.get(vid, "Recipe"), "source": "best_reviewed", "reviewed": n, "mean": -m}


def _stock_bag(bags: list[BagFact]) -> BagFact:
    def rank(b: BagFact):
        return ({True: 0, None: 1, False: 2}[b.freshness.rest_period_reached], b.roast_date or b.purchase_day, b.id)

    return sorted(bags, key=rank)[0]


def _brew_href(coffee_id: int, bag_id: Optional[int], version_id: Optional[int]) -> str:
    q = f"coffee={coffee_id}" + (f"&bag={bag_id}" if bag_id else "") + (f"&version={version_id}" if version_id else "")
    return f"/lab/brew?{q}"


def brew_next(facts: Facts, scores: dict[int, dict], overall: Optional[float]) -> dict:
    g = overall if overall is not None else 5.5
    stocked: dict[int, list[BagFact]] = defaultdict(list)
    for b in facts.bags:
        if b.active and b.remaining_mg > 0 and not facts.coffees[b.coffee_id].archived:
            stocked[b.coffee_id].append(b)
    last_brew = {cid: max(b.day for b in facts.brews if b.coffee_id == cid) for cid in {b.coffee_id for b in facts.brews}}
    cands = []
    for cid, bags in stocked.items():
        c = facts.coffees[cid]
        bag = _stock_bag(bags)
        s = scores.get(cid)
        reasons = []
        if s and s["score"] is not None:
            m, n, basis = s["score"], s["rated"], "assessments"
            what = f"Your {n} rated assessment{'s' if n != 1 else ''} average {m} / 10 (coffee-level)."
        elif c.catalogue_rating is not None:
            m, n, basis = float(c.catalogue_rating), 1, "catalogue"
            what = f"Only your catalogue rating ({c.catalogue_rating} / 10); no brew or tasting assessments yet."
        else:
            m, n, basis = g, 0, "none"
            what = "Not rated yet: scored as neutral, so it is untested rather than disliked."
        adjusted = (n * m + g) / (n + 1)
        p_enjoy = round(40 * (adjusted - 1) / 9, 1)
        reasons.append({"component": "enjoyment", "points": p_enjoy, "max": 40, "text": what, "basis": basis})
        f = bag.freshness
        if f.rest_period_reached is True:
            p_ready, why = 25, "Past its rest period: ready to brew."
        elif f.rest_period_reached is None:
            p_ready, why = 15, "No roast date or rest period recorded, so readiness is unknown."
        else:
            days = (f.ready_from - facts.today).days  # type: ignore[operator]
            p_ready, why = (10, f"Still resting, ready in {days} day{'s' if days != 1 else ''}.") if days <= 3 else (0, f"Still resting until {f.ready_from}; you can brew it, but it may be better later.")
        reasons.append({"component": "readiness", "points": p_ready, "max": 25, "text": why, "basis": "inventory"})
        if f.days_since_roast is not None:
            p_age = float(min(15, max(0, f.days_since_roast - 14)))
            why = f"Roasted {f.days_since_roast} days ago."
        else:
            p_age, why = 0.0, "Roast date unknown."
        reasons.append({"component": "age", "points": p_age, "max": 15, "text": why, "basis": "inventory"})
        lb = last_brew.get(cid)
        if lb is None:
            p_var, why = 10.0, "You have not brewed it yet."
        else:
            idle = (facts.today - lb).days
            p_var, why = round(min(20, idle * 20 / 14), 1), f"Last brewed {idle} day{'s' if idle != 1 else ''} ago."
        reasons.append({"component": "variety", "points": p_var, "max": 20, "text": why, "basis": "history"})
        total = round(p_enjoy + p_ready + p_age + p_var, 1)
        rec = best_version(facts, cid)
        cands.append({
            "kind": "evidence" if basis != "none" else "hypothesis", "score": total, "coffee": _coffee_ref(facts, cid),
            "bag_id": bag.id, "remaining_mg": sum(b.remaining_mg for b in bags), "resting": f.rest_period_reached is False,
            "recipe": rec, "reasons": reasons, "mean": m if basis != "none" else None,
            "action": {"label": "Start a brew", "href": _brew_href(cid, bag.id, rec["version_id"] if rec else None)},
            "_key": (-total, -(m if basis != "none" else -1), -(((facts.today - lb).days) if lb else 10**6), cid),
        })  # fmt: skip
    cands.sort(key=lambda r: r["_key"])
    for r in cands:
        r.pop("_key")
    return {"items": cands[:TOP], "candidates": len(cands), "overall_mean": overall}


def repeat_enjoyed(facts: Facts, scores: dict[int, dict]) -> list[dict]:
    held = {b.coffee_id for b in facts.bags if b.active and b.remaining_mg > 0}
    rows = []
    for cid, s in scores.items():
        c = facts.coffees[cid]
        if s["score"] is None or s["score"] < HIGH_ENJOYMENT or c.archived:
            continue
        rec = best_version(facts, cid)
        in_stock = cid in held
        bag = _stock_bag([b for b in facts.bags if b.active and b.remaining_mg > 0 and b.coffee_id == cid]) if in_stock else None
        rows.append({
            "kind": "evidence", "coffee": _coffee_ref(facts, cid), "score": s["score"], "assessments": s["assessments"],
            "in_stock": in_stock, "recipe": rec, "repurchase": c.repurchase,
            "text": f"Averaged {s['score']} / 10 over {s['assessments']} assessment{'s' if s['assessments'] != 1 else ''}"
                    + (f"; your {rec['label']} ({rec['source'].replace('_', ' ')})." if rec else "; no recipe recorded for it yet."),
            "action": {"label": "Brew it again", "href": _brew_href(cid, bag.id if bag else None, rec["version_id"] if rec else None)} if in_stock
            else {"label": "Open coffee", "href": f"/coffees/{cid}"},
        })  # fmt: skip
    rows.sort(key=lambda r: (-r["score"], -r["assessments"], r["coffee"]["name"].casefold(), r["coffee"]["coffee_id"]))
    return rows[:6]


def wishlist_matches(facts: Facts, dna: dict) -> dict:
    overall = mean(s["score"] for s in coffee_scores(facts).values())
    dims = {
        "origin": (favoured(dna["origins"], overall), lambda c: c.country),
        "variety": (favoured(dna["varieties"], overall), lambda c: c.variety),
        "process": (favoured(dna["processes"], overall), lambda c: c.process),
        "roast level": (favoured(dna["roast_levels"], overall), lambda c: c.roast_level),
        "roaster": (favoured(dna["roasters"], overall), lambda c: c.roaster),
    }
    liked_notes = {norm(d["label"]): d for d in dna["descriptors"]["enjoyed"]}
    wish = [c for c in facts.coffees.values() if c.wishlisted and not c.archived]
    items = []
    for c in wish:
        matches, total_mean = [], []
        for dim, (fav, fn) in dims.items():
            row = fav.get(norm(fn(c)))
            if row:
                matches.append({"attribute": dim, "label": row["label"], "coffees": row["coffees"], "mean_score": row["mean_score"], "points": 10})
                total_mean.append(row["mean_score"])
        for n in c.roaster_notes:
            d = liked_notes.get(norm(n))
            if d:
                matches.append({"attribute": "roaster note", "label": d["label"], "coffees": d["coffees"], "mean_score": d["mean_enjoyment"], "points": 5})
                total_mean.append(d["mean_enjoyment"])
        if matches:
            items.append({
                "kind": "evidence", "coffee": _coffee_ref(facts, c.id), "score": sum(m["points"] for m in matches), "matches": matches,
                "text": "Matches " + ", ".join(f"{m['attribute']} {m['label']}" for m in matches) + ".",
                "action": {"label": "Open coffee", "href": f"/coffees/{c.id}"},
                "_key": (-sum(m["points"] for m in matches), -(mean(total_mean) or 0), c.name.casefold(), c.id),
            })  # fmt: skip
    items.sort(key=lambda r: r["_key"])
    for r in items:
        r.pop("_key")
    return {"items": items[:TOP], "wishlisted": len(wish), "without_match": len(wish) - len(items)}


def underexplored(facts: Facts, dna: dict) -> list[dict]:
    live = [c for c in facts.coffees.values() if not c.archived and (c.wishlisted or any(b.coffee_id == c.id and b.active and b.remaining_mg > 0 for b in facts.bags))]
    out = []
    for dim, rows, fn in (
        ("origin", dna["origins"], lambda c: c.country), ("process", dna["processes"], lambda c: c.process),
        ("variety", dna["varieties"], lambda c: c.variety), ("roast level", dna["roast_levels"], lambda c: c.roast_level),
    ):
        seen = {norm(r["label"]): r["coffees"] for r in rows}
        buckets: dict[str, list] = defaultdict(list)
        for c in live:
            k = norm(fn(c))
            if k and seen.get(k, 0) < MIN_COFFEES:
                buckets[k].append(c)
        for k, cs in buckets.items():
            n = seen.get(k, 0)
            cs.sort(key=lambda c: (c.name.casefold(), c.id))
            out.append({
                "kind": "hypothesis", "dimension": dim, "label": first_label(fn(c) for c in cs), "assessed_coffees": n,
                "text": (f"No assessed coffee from this {dim} yet." if n == 0 else f"Only one assessed coffee from this {dim}, too little to call a preference."),
                "examples": [_coffee_ref(facts, c.id) for c in cs[:3]],
                "action": {"label": "Open coffee", "href": f"/coffees/{cs[0].id}"},
                "_key": (n, -len(cs), dim, k),
            })  # fmt: skip
    out.sort(key=lambda r: r["_key"])
    for r in out:
        r.pop("_key")
    return out[:8]


def experiments(db: Session, facts: Facts) -> list[dict]:
    active = set(db.scalars(select(BrewExperiment.coffee_id).where(BrewExperiment.status == "active")))
    out = []
    for (cid, vid), items in group([b for b in facts.brews if b.version_id and b.enjoyment is not None], lambda b: (b.coffee_id, b.version_id)).items():
        if len(items) < 2 or cid in active or facts.coffees[cid].archived:
            continue
        m = mean(b.enjoyment for b in items)
        if m is None or m >= HIGH_ENJOYMENT:
            continue
        prof = {d: mean(b.profile.get(d) for b in items) for d in ("bitterness", "astringency", "sweetness", "clarity")}
        if prof["bitterness"] is not None and prof["bitterness"] >= 3.5:
            objective, signal = "less_bitterness", f"bitterness averaged {prof['bitterness']} / 5"
        elif prof["astringency"] is not None and prof["astringency"] >= 3.5:
            objective, signal = "less_astringency", f"astringency averaged {prof['astringency']} / 5"
        elif prof["sweetness"] is not None and prof["sweetness"] <= 2:
            objective, signal = "sweetness", f"sweetness averaged {prof['sweetness']} / 5"
        elif prof["clarity"] is not None and prof["clarity"] <= 2:
            objective, signal = "clarity", f"clarity averaged {prof['clarity']} / 5"
        else:
            continue
        v = db.get(RecipeVersion, vid)
        if v is None:
            continue
        ideas = suggestions_for(objective, v.dose_mg, v.water_mg, v.water_temp_c)
        if not ideas:
            continue
        idea = ideas[0]
        out.append({
            "kind": "hypothesis", "coffee": _coffee_ref(facts, cid), "recipe": facts.version_labels.get(vid), "version_id": vid,
            "objective": objective, "variable": idea.variable, "direction": idea.direction, "change": idea.change,
            "text": f"Over {len(items)} reviewed brews of {facts.version_labels.get(vid)}, mean enjoyment {m} / 10 and {signal}. "
                    f"Idea to test: {idea.variable.replace('_', ' ')} {idea.direction}. {idea.rationale}",
            "evidence": {"reviewed": len(items), "mean": m},
            "action": {"label": "Plan the experiment", "href": f"/lab/experiments/new?coffee={cid}&baseline={vid}"},
            "_key": (m, -len(items), cid, vid),
        })  # fmt: skip
    out.sort(key=lambda r: r["_key"])
    for r in out:
        r.pop("_key")
    return out[:5]


def recommendations(db: Session, facts: Facts) -> dict:
    scores = coffee_scores(facts)
    overall = mean(s["score"] for s in scores.values())
    dna = taste_dna(facts, ALL)
    return {
        "method": "Deterministic rules over your own records; see the scoring notes. Evidence-based items rest on your recorded "
                  "assessments; hypotheses are things to try, not predictions.",
        "scored_coffees": sum(1 for s in scores.values() if s["score"] is not None),
        "brew_next": brew_next(facts, scores, overall), "repeat": repeat_enjoyed(facts, scores),
        "wishlist": wishlist_matches(facts, dna), "underexplored": underexplored(facts, dna), "experiments": experiments(db, facts),
        "scoring": {
            "brew_next": ["enjoyment 0-40", "readiness 0-25", "age 0-15", "variety 0-20"],
            "tie_break": "total, then coffee-level mean, then longest since last brew, then lowest coffee id",
            "missing_data": "Unrated coffees score neutral and are labelled untested; unknown freshness scores 15/25; unknown roast date adds no age points.",
        },
    }
