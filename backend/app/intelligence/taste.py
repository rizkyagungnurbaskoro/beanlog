"""Personal Taste DNA (6C): explainable, descriptive, never predictive.

Levels, kept apart on purpose:
- ASSESSMENT level: one brew review, tasting or cupping sample. Descriptors and sensory
  characteristics are summarised here.
- COFFEE level: each coffee counts ONCE per attribute. A coffee's score is the mean of its per-kind
  means (brew reviews, tastings, cupping samples), so ten brews of one coffee cannot outvote one
  tasting of another. Origin, variety, process, roast level and roaster summaries use this level.
Catalogue ratings (the rating on the coffee record) are shown beside, never merged into scores.
Missing values are unknown, never zero. Blind, unrevealed cupping samples have no coffee identity
and appear only in assessment-level summaries.
"""

import math
from collections import defaultdict
from typing import Optional

from app.intelligence.facts import HIGH_ENJOYMENT, INTENSITIES, AssessmentFact, Facts
from app.intelligence.period import Period
from app.intelligence.stats import first_label, group, mean, norm

MIN_COFFEES = 2  # fewer distinct coffees than this is shown as a single observation, not a pattern
MIN_ASSESSMENTS = 3  # minimum assessments on each side of a characteristic comparison
CAUTION = (
    "A description of what you recorded, not a prediction or a cause. Small samples are shown as such; "
    "assessments of different kinds (brew, tasting, cupping) are different situations."
)


def _scored(assessments: list[AssessmentFact]) -> list[AssessmentFact]:
    return [a for a in assessments if a.enjoyment is not None]


def coffee_scores(facts: Facts, period: Optional[Period] = None) -> dict[int, dict]:
    rows = [a for a in facts.assessments if a.coffee_id is not None and (period is None or period.contains_date(a.day))]
    out: dict[int, dict] = {}
    for cid, items in group(rows, lambda a: a.coffee_id).items():
        kinds = {k: [a.enjoyment for a in items if a.kind == k and a.enjoyment is not None] for k in ("brew", "tasting", "cupping")}
        kind_means = [mean(v) for v in kinds.values() if v]
        out[cid] = {
            "coffee_id": cid,
            "score": mean(kind_means) if kind_means else None,
            "assessments": len(items),
            "rated": sum(len(v) for v in kinds.values()),
            "brews": sum(1 for a in items if a.kind == "brew"),
            "tastings": sum(1 for a in items if a.kind == "tasting"),
            "cupping": sum(1 for a in items if a.kind == "cupping"),
            "last": max(a.day for a in items),
        }
    return out


def _dimension(facts: Facts, scores: dict[int, dict], key_fn) -> list[dict]:
    members: dict[str, list[int]] = defaultdict(list)
    for c in facts.coffees.values():
        k = norm(key_fn(c))
        if k is not None and (c.id in scores):
            members[k].append(c.id)
    rows = []
    for k, ids in members.items():
        scored = [scores[i]["score"] for i in ids if scores[i]["score"] is not None]
        if not scored:
            continue
        cat = [facts.coffees[i].catalogue_rating for i in ids if facts.coffees[i].catalogue_rating is not None]
        best = sorted((i for i in ids if scores[i]["score"] is not None), key=lambda i: (-scores[i]["score"], facts.coffees[i].name.casefold(), i))
        rows.append({
            "label": first_label(key_fn(facts.coffees[i]) for i in ids) or k,
            "coffees": len(scored), "assessments": sum(scores[i]["assessments"] for i in ids),
            "mean_score": mean(scored), "highly_enjoyed": sum(1 for s in scored if s >= HIGH_ENJOYMENT),
            "sparse": len(scored) < MIN_COFFEES,
            "catalogue_mean": mean(cat), "catalogue_n": len(cat),
            "evidence": [{"coffee_id": i, "name": facts.coffees[i].name, "score": scores[i]["score"]} for i in best[:4]],
        })  # fmt: skip
    return sorted(rows, key=lambda r: (-(r["mean_score"] or 0), -r["coffees"], r["label"].casefold()))


def descriptors(assessments: list[AssessmentFact]) -> dict:
    rated = _scored(assessments)
    baseline = mean(a.enjoyment for a in rated)
    stats: dict[str, dict] = {}
    spelling: dict[str, str] = {}
    for a in assessments:
        for n in set(x.strip() for x in a.notes):
            k = n.casefold()
            spelling.setdefault(k, n)
            s = stats.setdefault(k, {"mentions": 0, "coffees": set(), "rated": [], "kinds": defaultdict(int)})
            s["mentions"] += 1
            s["kinds"][a.kind] += 1
            if a.coffee_id is not None:
                s["coffees"].add(a.coffee_id)
            if a.enjoyment is not None:
                s["rated"].append(a.enjoyment)
    rows = []
    for k, s in stats.items():
        m = mean(s["rated"])
        rows.append({
            "label": spelling[k], "mentions": s["mentions"], "coffees": len(s["coffees"]), "rated": len(s["rated"]),
            "high": sum(1 for v in s["rated"] if v >= HIGH_ENJOYMENT), "mean_enjoyment": m,
            "vs_overall": None if m is None or baseline is None else round(m - baseline, 2),
            "kinds": dict(s["kinds"]),
        })  # fmt: skip
    frequent = sorted(rows, key=lambda r: (-r["mentions"], r["label"].casefold()))[:12]
    enjoyed = sorted(
        (r for r in rows if r["rated"] >= MIN_ASSESSMENTS and r["high"] >= 2),
        key=lambda r: (-(r["mean_enjoyment"] or 0), -r["rated"], r["label"].casefold()),
    )[:12]  # fmt: skip
    return {"baseline_enjoyment": baseline, "assessments_with_notes": sum(1 for a in assessments if a.notes),
            "frequent": frequent, "enjoyed": enjoyed, "min_rated": MIN_ASSESSMENTS}  # fmt: skip


def characteristics(assessments: list[AssessmentFact]) -> list[dict]:
    rated = _scored(assessments)
    high = [a for a in rated if a.enjoyment >= HIGH_ENJOYMENT]  # type: ignore[operator]
    rest = [a for a in rated if a.enjoyment < HIGH_ENJOYMENT]  # type: ignore[operator]
    out = []
    for dim in INTENSITIES:
        h = [a.profile[dim] for a in high if a.profile.get(dim) is not None]
        r = [a.profile[dim] for a in rest if a.profile.get(dim) is not None]
        ok = len(h) >= MIN_ASSESSMENTS and len(r) >= MIN_ASSESSMENTS
        out.append({
            "dimension": dim, "high_mean": mean(h), "high_n": len(h), "other_mean": mean(r), "other_n": len(r),
            "difference": round(mean(h) - mean(r), 2) if ok else None, "comparable": ok,
        })  # fmt: skip
    return out


def diversity(facts: Facts, scores: dict[int, dict], period: Period) -> dict:
    explored = set(scores)
    for b in facts.bags:
        if period.contains_date(b.purchase_day):
            explored.add(b.coffee_id)
    cs = [facts.coffees[i] for i in explored if i in facts.coffees]

    def spread(fn) -> dict:
        counts: dict[str, int] = defaultdict(int)
        for c in cs:
            k = norm(fn(c))
            if k:
                counts[k] += 1
        n = sum(counts.values())
        if len(counts) < 2:
            evenness = None
        else:
            evenness = round(-sum((v / n) * math.log(v / n) for v in counts.values()) / math.log(len(counts)), 2)
        return {"distinct": len(counts), "known": n, "unknown": len(cs) - n, "evenness": evenness}

    return {"coffees": len(cs), "countries": spread(lambda c: c.country), "processes": spread(lambda c: c.process),
            "varieties": spread(lambda c: c.variety), "roast_levels": spread(lambda c: c.roast_level),
            "roasters": spread(lambda c: c.roaster),
            "evenness_note": "Evenness runs from 0 (everything in one group) to 1 (spread equally); it needs two or more groups."}  # fmt: skip


def taste_dna(facts: Facts, period: Period) -> dict:
    in_range = [a for a in facts.assessments if period.contains_date(a.day)]
    scores = coffee_scores(facts, period)
    scored_coffees = [s for s in scores.values() if s["score"] is not None]
    by_kind = {k: sum(1 for a in in_range if a.kind == k) for k in ("brew", "tasting", "cupping", "history")}
    return {
        "period": period.describe(), "caution": CAUTION,
        "sample": {"assessments": len(in_range), "rated": len(_scored(in_range)), "by_kind": by_kind,
                   "coffees": len(scores), "coffees_scored": len(scored_coffees),
                   "highly_enjoyed_coffees": sum(1 for s in scored_coffees if s["score"] >= HIGH_ENJOYMENT),
                   "hidden_blind_samples": sum(1 for a in in_range if a.hidden)},  # fmt: skip
        "sparse": len(scored_coffees) < 3,
        "sparse_note": None if len(scored_coffees) >= 3 else
            "Fewer than three coffees have a recorded enjoyment in this range, so patterns would be coincidences. Keep logging.",
        "method": {
            "coffee_score": "Mean of the coffee's per-kind means (brew reviews, tastings, cupping samples), each kind counted once.",
            "highly_enjoyed": f"Enjoyment of {HIGH_ENJOYMENT} or more out of 10.",
            "min_sample": f"A group with fewer than {MIN_COFFEES} coffees is flagged sparse; characteristic comparisons need "
                          f"{MIN_ASSESSMENTS}+ assessments on each side.",
        },
        "origins": _dimension(facts, scores, lambda c: c.country),
        "varieties": _dimension(facts, scores, lambda c: c.variety),
        "processes": _dimension(facts, scores, lambda c: c.process),
        "roast_levels": _dimension(facts, scores, lambda c: c.roast_level),
        "roasters": _dimension(facts, scores, lambda c: c.roaster),
        "descriptors": descriptors(in_range), "characteristics": characteristics(in_range),
        "diversity": diversity(facts, scores, period),
        "top_coffees": [
            {"coffee_id": s["coffee_id"], "name": facts.coffees[s["coffee_id"]].name, "score": s["score"],
             "assessments": s["assessments"], "brews": s["brews"], "tastings": s["tastings"], "cupping": s["cupping"],
             "catalogue_rating": facts.coffees[s["coffee_id"]].catalogue_rating}
            for s in sorted(scored_coffees, key=lambda s: (-s["score"], -s["assessments"], facts.coffees[s["coffee_id"]].name.casefold()))[:8]
        ],
    }  # fmt: skip


def favoured(rows: list[dict], overall: Optional[float]) -> dict[str, dict]:
    """Attribute groups with >= MIN_COFFEES coffees whose mean is at least 7 and at/above the overall mean."""
    return {
        norm(r["label"]): r
        for r in rows
        if r["coffees"] >= MIN_COFFEES and r["mean_score"] is not None and r["mean_score"] >= 7 and (overall is None or r["mean_score"] >= overall)
    }  # type: ignore[misc]
