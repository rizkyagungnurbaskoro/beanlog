"""Context the engine may read: minted opaque references and the fixed-shape facts behind them.

Everything a user typed (tasting notes, observations) is UNTRUSTED DATA. It only ever appears as a
JSON *value* under a fixed key inside a tool result. It is never concatenated into a request field,
a reference, a tool name or any other part that could steer the engine's control flow.
"""

import re
import secrets
import time
import unicodedata
from dataclasses import dataclass
from typing import Any, Optional

from app.intelligence.facts import HIGH_ENJOYMENT, INTENSITIES, AssessmentFact, BrewFact, Facts
from app.intelligence.stats import mean
from app.intelligence.taste import coffee_scores

KIND_TASTE_PROFILE = "taste_profile"
KIND_BREW_OBSERVATIONS = "brew_observations"
REF_TTL_S = 120.0
MIN_RATED_COFFEES = 3  # Taste DNA needs about three rated coffees before it says anything
MAX_TEXT_CHARS = 200
MAX_NOTES = 12
MAX_ITEMS = 10

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u2064\ufeff]")


def clean_text(value: Any, limit: int = MAX_TEXT_CHARS) -> Optional[str]:
    """Plain, bounded display text: control, format and bidi characters removed. The result stays
    untrusted; this only keeps it small and inert in JSON."""
    if not isinstance(value, str):
        return None
    text = " ".join(_CONTROL.sub(" ", unicodedata.normalize("NFKC", value)).split())
    return text[:limit] or None


def clean_notes(values: list[str]) -> list[str]:
    out = [t for t in (clean_text(v) for v in values) if t]
    return out[:MAX_NOTES]


class ContextRefError(Exception):
    """A reference or tool request outside what this turn was allowed to read."""


@dataclass(frozen=True)
class _Minted:
    kind: str
    coffee_id: int
    expires_at: float


class ContextRegistry:
    """Short-lived, per-request references. The reference string is random and carries nothing:
    no identifier, email or name. Scope (kind, coffee) lives only here, server-side."""

    def __init__(self, coffee_id: int, ttl_s: float = REF_TTL_S, clock=time.monotonic) -> None:
        self.coffee_id = coffee_id
        self._ttl = ttl_s
        self._clock = clock
        self._refs: dict[str, _Minted] = {}

    def mint(self, kind: str) -> str:
        ref = "ctx_" + secrets.token_urlsafe(12)
        self._refs[ref] = _Minted(kind, self.coffee_id, self._clock() + self._ttl)
        return ref

    def context_refs(self) -> list[dict[str, str]]:
        return [{"kind": m.kind, "ref": r} for r, m in self._refs.items()]

    def resolve(self, ref: Any) -> str:
        """Kind of a live reference of this turn; anything else fails closed."""
        minted = self._refs.get(ref) if isinstance(ref, str) else None
        if minted is None or minted.coffee_id != self.coffee_id or self._clock() > minted.expires_at:
            raise ContextRefError("context reference is not valid for this turn")
        return minted.kind

    def knows(self, kind: Any, ref: Any) -> bool:
        minted = self._refs.get(ref) if isinstance(ref, str) else None
        return minted is not None and minted.kind == kind


def _fact(key: str, value: Any) -> dict[str, Any]:
    return {"key": key, "value": value}


def _facts(rows: list[tuple[str, Any]]) -> dict[str, Any]:
    return {"facts": [_fact(k, v) for k, v in rows if v is not None and v != [] and v != {}]}


def _grams(mg: Optional[int]) -> Optional[float]:
    return None if mg is None else round(mg / 1000, 1)


def _profile(profile: dict[str, Optional[int]]) -> dict[str, int]:
    return {k: v for k, v in profile.items() if v is not None}


def rated_coffee_count(facts: Facts) -> int:
    return sum(1 for s in coffee_scores(facts).values() if s["score"] is not None)


def evidence(facts: Facts, coffee_id: int) -> dict[str, int]:
    return {
        "rated_coffees": rated_coffee_count(facts),
        "coffee_brews": sum(1 for b in facts.brews if b.coffee_id == coffee_id),
        "coffee_assessments": sum(1 for a in facts.assessments if a.coffee_id == coffee_id),
    }


def coffee_facts(facts: Facts, coffee_id: int) -> dict[str, Any]:
    """Metadata of the coffee. Names are omitted: the engine does not need them."""
    c = facts.coffees[coffee_id]
    return _facts([
        ("country", clean_text(c.country)), ("region", clean_text(c.region)), ("variety", clean_text(c.variety)),
        ("process", clean_text(c.process)), ("roast_level", clean_text(c.roast_level)),
        ("catalogue_rating", c.catalogue_rating), ("repurchase", c.repurchase),
        ("roaster_tasting_notes", clean_notes(c.roaster_notes)),  # untrusted free text
    ])


def taste_profile_facts(facts: Facts) -> dict[str, Any]:
    """The caller's overall taste: what the coffees and assessments they enjoyed most have in common."""
    scores = coffee_scores(facts)
    liked = [facts.coffees[cid] for cid, s in scores.items() if s["score"] is not None and s["score"] >= HIGH_ENJOYMENT]
    high = [a for a in facts.assessments if a.enjoyment is not None and a.enjoyment >= HIGH_ENJOYMENT]

    def labels(attr: str) -> list[str]:
        return sorted({t for t in (clean_text(getattr(c, attr)) for c in liked) if t})[:MAX_ITEMS]

    intensities = {}
    for key in INTENSITIES:
        m = mean([a.profile[key] for a in high if a.profile.get(key) is not None])
        if m is not None:
            intensities[key] = round(m, 1)
    return _facts([
        ("rated_coffees", rated_coffee_count(facts)), ("highly_enjoyed_coffees", len(liked)),
        ("enjoyed_origins", labels("country")), ("enjoyed_processes", labels("process")),
        ("enjoyed_roast_levels", labels("roast_level")), ("enjoyed_intensity_average", intensities),
        ("enjoyed_descriptors", clean_notes([n for a in high for n in a.notes])),  # untrusted free text
    ])


def _brew_item(b: BrewFact) -> dict[str, Any]:
    item: dict[str, Any] = {
        "kind": "brew", "method": clean_text(b.method, 40), "dose_g": _grams(b.dose_mg), "water_g": _grams(b.water_mg),
        "grind_setting": clean_text(b.grind_setting, 40), "enjoyment": b.enjoyment, "would_repeat": b.would_repeat,
        "intensity": _profile(b.profile), "observed_notes": clean_notes(b.notes),  # untrusted free text
    }
    return {k: v for k, v in item.items() if v is not None and v != [] and v != {}}


def _assessment_item(a: AssessmentFact) -> dict[str, Any]:
    item = {"kind": a.kind, "enjoyment": a.enjoyment, "intensity": _profile(a.profile), "observed_notes": clean_notes(a.notes)}
    return {k: v for k, v in item.items() if v is not None and v != [] and v != {}}


def brew_observation_facts(facts: Facts, coffee_id: int) -> dict[str, Any]:
    """The caller's own history with this one coffee: reviewed brews and their own tastings."""
    own = [b for b in facts.brews if b.coffee_id == coffee_id]
    recent = sorted(own, key=lambda b: b.brewed_at)[-MAX_ITEMS:]
    others = sorted((a for a in facts.assessments if a.coffee_id == coffee_id and a.source != "brew"), key=lambda a: a.at)[-MAX_ITEMS:]
    return _facts([
        ("brew_count", len(own)), ("recent_brews", [_brew_item(b) for b in recent]),
        ("recent_tastings", [_assessment_item(a) for a in others]),
    ])
