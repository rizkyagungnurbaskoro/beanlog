"""The unified Sensory Journal: a read model, never a copy (ADR-8).

``journal_rows()`` is one SQL ``UNION ALL`` over completed brew reviews and tastings,
with the same columns on both sides, so filtering, ordering and pagination happen in
the database. A brew review is read in place from ``brew_review`` (its authoritative
source); a tasting is one ``tasting`` row whether it was a home tasting, a visit
tasting or a cupping sample. Each experience therefore appears exactly once.

Blind cupping samples whose session is not revealed contribute no identity: their
coffee/roaster columns are NULL inside the union, so coffee filters and searches
cannot reveal them.
"""

import json
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Optional

from sqlalchemy import and_, case, exists, func, literal, null, or_, select, union_all
from sqlalchemy.orm import Session

from app.brewing.models import BrewReview, BrewSession, Recipe, RecipeVersion
from app.db.types import json_array_values
from app.core.errors import DomainValidationError, NotFoundError
from app.inventory.ledger import field_error
from app.library.models import Coffee, CoffeeTastingNote, Roaster
from app.library.service import _escape_like
from app.sensory.models import CuppingSession, Tasting, Visit
from app.sensory.schemas import (
    CoffeeSensory,
    Comparison,
    CompareColumn,
    Count,
    Descriptor,
    Evidence,
    Highlight,
    JournalEntry,
    ProfileStat,
    Ref,
    Summary,
)
from app.sensory.service import local_bounds
from app.sync.models import BrewObservation

INTENSITIES = ("aroma", "sweetness", "acidity", "body", "clarity", "bitterness", "astringency", "aftertaste")
PROFILE = (*INTENSITIES, "balance")
# A modest, non-proprietary starter list of everyday descriptors (suggestions only).
COMMON_DESCRIPTORS = (
    "jasmine", "bergamot", "black tea", "lemon", "lime", "orange", "grapefruit", "peach", "apricot", "apple",
    "pear", "red apple", "cherry", "strawberry", "raspberry", "blueberry", "blackcurrant", "grape", "pineapple",
    "mango", "passion fruit", "tropical fruit", "dried fruit", "raisin", "plum", "honey", "caramel",
    "brown sugar", "molasses", "maple", "vanilla", "milk chocolate", "dark chocolate", "cocoa", "hazelnut",
    "almond", "walnut", "cinnamon", "clove", "cardamom", "black pepper", "cedar", "tobacco", "earthy",
    "herbal", "floral", "rose", "hibiscus", "winey", "juicy", "creamy", "silky", "clean", "sweet", "bright",
)  # fmt: skip
CAUTION = (
    "Personal assessments, not quality scores. Brews, tastings and cupping samples are kept apart because "
    "they are different situations; a mean over a few entries is a description, not evidence of what causes "
    "enjoyment. Missing values are unknown, not zero."
)


def _hidden_session():
    return and_(CuppingSession.blind == 1, CuppingSession.revealed_at.is_(None))


def _brew_side():
    roaster = Coffee.roaster_id
    return (
        select(
            literal("brew").label("source"), BrewSession.id.label("id"), literal("brew").label("origin"),
            BrewSession.brewed_at.label("tasted_at"), literal(1).label("time_known"), literal("brew").label("context"),
            BrewSession.coffee_id.label("coffee_id"), roaster.label("roaster_id"),
            Coffee.name.label("coffee_label"), Roaster.name.label("roaster_label"), literal(0).label("identity_hidden"),
            null().label("visit_id"), null().label("cupping_id"), null().label("sample_label"),
            BrewReview.aroma, BrewReview.sweetness, BrewReview.acidity, BrewReview.body, BrewReview.clarity,
            BrewReview.bitterness, BrewReview.astringency, null().label("aftertaste"), null().label("balance"),
            BrewReview.enjoyment, BrewReview.observed_notes, BrewReview.notes.label("notes"),
            literal(0).label("is_archived"),
        )
        .select_from(BrewReview)
        .join(BrewSession, BrewSession.id == BrewReview.session_id)
        .join(Coffee, Coffee.id == BrewSession.coffee_id)
        .outerjoin(Roaster, Roaster.id == Coffee.roaster_id)
        .where(BrewSession.status == "completed")
    )  # fmt: skip


def _tasting_side():
    masked = _hidden_session()
    hide = lambda col: case((masked, null()), else_=col)  # noqa: E731
    return (
        select(
            literal("tasting").label("source"), Tasting.id.label("id"),
            case((Tasting.cupping_session_id.is_not(None), "cupping"), (Tasting.visit_id.is_not(None), "visit"), else_="tasting").label("origin"),
            Tasting.tasted_at, Tasting.time_known, Tasting.context,
            hide(Tasting.coffee_id).label("coffee_id"), hide(Tasting.roaster_id).label("roaster_id"),
            hide(Tasting.coffee_label).label("coffee_label"), hide(Tasting.roaster_label).label("roaster_label"),
            case((masked, 1), else_=0).label("identity_hidden"),
            Tasting.visit_id, Tasting.cupping_session_id.label("cupping_id"), Tasting.sample_label,
            *(getattr(Tasting, f) for f in INTENSITIES), Tasting.balance,
            Tasting.enjoyment, Tasting.observed_notes, Tasting.notes,
            # A sample of an archived cupping session is archived with it.
            case((and_(Tasting.archived_at.is_(None), CuppingSession.archived_at.is_(None)), 0), else_=1).label("is_archived"),
        )
        .select_from(Tasting)
        .outerjoin(CuppingSession, CuppingSession.id == Tasting.cupping_session_id)
    )  # fmt: skip


def _observation_side():
    """Brews recorded outside the ledger (Phase 7C): Brew Bench history and mobile brews that
    did not deduct. Origin ``history`` keeps them apart from brew reviews. A Brew Bench 1-5
    rating is not converted to the 1-10 enjoyment scale (it stays on the observation), so
    imported entries carry notes and descriptors but no enjoyment. An observation that was
    later deducted became a real brew; it is skipped here so it is never counted twice."""
    return (
        select(
            literal("observation").label("source"), BrewObservation.id.label("id"), literal("history").label("origin"),
            BrewObservation.brewed_at.label("tasted_at"), literal(1).label("time_known"), literal("brew").label("context"),
            BrewObservation.coffee_id.label("coffee_id"), Coffee.roaster_id.label("roaster_id"),
            func.coalesce(Coffee.name, BrewObservation.coffee_name).label("coffee_label"), Roaster.name.label("roaster_label"),
            literal(0).label("identity_hidden"),
            null().label("visit_id"), null().label("cupping_id"), null().label("sample_label"),
            *(null().label(f) for f in INTENSITIES), null().label("balance"),
            BrewObservation.enjoyment, BrewObservation.tags.label("observed_notes"), BrewObservation.note.label("notes"),
            literal(0).label("is_archived"),
        )
        .select_from(BrewObservation)
        .outerjoin(Coffee, Coffee.id == BrewObservation.coffee_id)
        .outerjoin(Roaster, Roaster.id == Coffee.roaster_id)
        .where(BrewObservation.stock_status != "resolved_deducted")
    )  # fmt: skip


@dataclass
class JournalQuery:
    q: Optional[str] = None
    coffee_id: Optional[int] = None
    roaster_id: Optional[int] = None
    context: Optional[str] = None  # brew | home | cafe | roastery | cupping | event | other
    origin: Optional[str] = None  # brew | tasting | cupping | visit
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    min_enjoyment: Optional[int] = None
    note: Optional[str] = None
    include_archived: bool = False
    limit: int = 25
    offset: int = 0


def journal_rows(query: JournalQuery):
    """The filtered union as a subquery (no ordering, no paging)."""
    u = union_all(_brew_side(), _tasting_side(), _observation_side()).subquery("journal")
    stmt = select(u)
    if not query.include_archived:
        stmt = stmt.where(u.c.is_archived == 0)
    if query.coffee_id:
        stmt = stmt.where(u.c.coffee_id == query.coffee_id)
    if query.roaster_id:
        stmt = stmt.where(u.c.roaster_id == query.roaster_id)
    if query.context:
        stmt = stmt.where(u.c.context == query.context)
    if query.origin:
        stmt = stmt.where(u.c.origin == query.origin)
    lo, hi = local_bounds(query.date_from, query.date_to)
    if lo:
        stmt = stmt.where(u.c.tasted_at >= lo)
    if hi:
        stmt = stmt.where(u.c.tasted_at < hi)
    if query.min_enjoyment:
        stmt = stmt.where(u.c.enjoyment >= query.min_enjoyment)
    if query.note:
        je = json_array_values(u.c.observed_notes).table_valued("value")
        stmt = stmt.where(exists(select(1).select_from(je).where(func.lower(je.c.value) == query.note.strip().lower())))
    for token in (query.q or "").split():
        like = _escape_like(token)
        venue = select(Visit.venue_name).where(Visit.id == u.c.visit_id).scalar_subquery()
        stmt = stmt.where(or_(*(c.ilike(like, escape="\\") for c in (
            u.c.coffee_label, u.c.roaster_label, u.c.notes, u.c.observed_notes, u.c.sample_label, venue,
        ))))  # fmt: skip
    return stmt.subquery("filtered")


def _entries(db: Session, rows: list[Any]) -> list[JournalEntry]:
    coffee_ids = {r.coffee_id for r in rows if r.coffee_id}
    coffees = dict(db.execute(select(Coffee.id, Coffee.name).where(Coffee.id.in_(coffee_ids))).all()) if coffee_ids else {}
    roaster_ids = {r.roaster_id for r in rows if r.roaster_id}
    roasters = dict(db.execute(select(Roaster.id, Roaster.name).where(Roaster.id.in_(roaster_ids))).all()) if roaster_ids else {}
    visit_ids = {r.visit_id for r in rows if r.visit_id}
    visits = dict(db.execute(select(Visit.id, Visit.venue_name).where(Visit.id.in_(visit_ids))).all()) if visit_ids else {}
    cup_ids = {r.cupping_id for r in rows if r.cupping_id}
    cups = dict(db.execute(select(CuppingSession.id, CuppingSession.title).where(CuppingSession.id.in_(cup_ids))).all()) if cup_ids else {}
    brew_ids = [r.id for r in rows if r.source == "brew"]
    recipes = {
        sid: f"{name} v{num}"
        for sid, name, num in db.execute(
            select(BrewSession.id, Recipe.name, RecipeVersion.version_number)
            .join(RecipeVersion, RecipeVersion.id == BrewSession.recipe_version_id)
            .join(Recipe, Recipe.id == RecipeVersion.recipe_id)
            .where(BrewSession.id.in_(brew_ids))
        )
    } if brew_ids else {}  # fmt: skip
    obs_ids = [r.id for r in rows if r.source == "observation"]
    history = {
        oid: f"{name or 'Brew'} · {'Brew Bench history' if origin == 'import' else 'mobile, stock not deducted'}"
        for oid, name, origin in db.execute(
            select(BrewObservation.id, BrewObservation.template_name, BrewObservation.origin).where(BrewObservation.id.in_(obs_ids))
        )
    } if obs_ids else {}  # fmt: skip
    out = []
    for r in rows:
        if r.source == "brew":
            detail = recipes.get(r.id, "Manual brew")
        elif r.source == "observation":
            detail = history.get(r.id)
        elif r.cupping_id:
            detail = f"Sample {r.sample_label} · {cups.get(r.cupping_id, '')}"
        elif r.visit_id:
            detail = visits.get(r.visit_id)
        else:
            detail = None
        out.append(JournalEntry(
            source=r.source, id=r.id, origin=r.origin, tasted_at=r.tasted_at, time_known=bool(r.time_known),
            context=r.context,
            coffee=Ref(id=r.coffee_id, name=coffees[r.coffee_id]) if r.coffee_id in coffees else None,
            roaster=Ref(id=r.roaster_id, name=roasters[r.roaster_id]) if r.roaster_id in roasters else None,
            coffee_label=r.coffee_label, roaster_label=r.roaster_label, identity_hidden=bool(r.identity_hidden),
            detail=detail,
            visit=Ref(id=r.visit_id, name=visits[r.visit_id]) if r.visit_id in visits else None,
            cupping=Ref(id=r.cupping_id, name=cups[r.cupping_id]) if r.cupping_id in cups else None,
            **{f: getattr(r, f) for f in PROFILE}, enjoyment=r.enjoyment,
            observed_notes=json.loads(r.observed_notes or "[]"), notes=r.notes, is_archived=bool(r.is_archived),
        ))  # fmt: skip
    return out


def list_journal(db: Session, query: JournalQuery) -> tuple[list[JournalEntry], int]:
    f = journal_rows(query)
    total = db.scalar(select(func.count()).select_from(f)) or 0
    rows = db.execute(
        select(f).order_by(f.c.tasted_at.desc(), f.c.source, f.c.id.desc()).limit(query.limit).offset(query.offset)
    ).all()
    return _entries(db, rows), total


def get_entry(db: Session, source: str, entry_id: int) -> JournalEntry:
    f = journal_rows(JournalQuery(include_archived=True))
    row = db.execute(select(f).where(f.c.source == source, f.c.id == entry_id)).first()
    if row is None:
        raise NotFoundError("Journal entry")
    return _entries(db, [row])[0]


# --- descriptors ---------------------------------------------------------------


def _note_counts(db: Session, f) -> Counter:
    """How many entries mention each observed note (case-insensitive, first spelling kept)."""
    je = json_array_values(f.c.observed_notes).table_valued("value")
    counts: Counter = Counter()
    spelling: dict[str, str] = {}
    for (value,) in db.execute(select(je.c.value).select_from(f).join(je, literal(True))):
        key = str(value).casefold()
        spelling.setdefault(key, str(value))
        counts[spelling[key]] += 1
    return counts


def descriptors(db: Session, q: Optional[str], coffee_id: Optional[int], limit: int = 20) -> list[Descriptor]:
    needle = (q or "").strip().casefold()
    mine = _note_counts(db, journal_rows(JournalQuery(include_archived=True)))
    out: list[Descriptor] = []
    seen: set[str] = set()

    def add(text: str, source: str, count: int) -> None:
        key = text.casefold()
        if key in seen or (needle and needle not in key):
            return
        seen.add(key)
        out.append(Descriptor(text=text, source=source, count=count))  # type: ignore[arg-type]

    for text, count in sorted(mine.items(), key=lambda kv: (-kv[1], kv[0].casefold())):
        add(text, "yours", count)
    stmt = select(CoffeeTastingNote.note).order_by(CoffeeTastingNote.coffee_id, CoffeeTastingNote.position)
    if coffee_id:
        stmt = stmt.where(CoffeeTastingNote.coffee_id == coffee_id)
    for (note,) in db.execute(stmt.limit(500)):
        add(note, "roaster", 0)
    for text in COMMON_DESCRIPTORS:
        add(text, "common", 0)
    return out[:limit]


# --- statistics helpers ----------------------------------------------------------


def mean_text(values: list[int]) -> Optional[str]:
    if not values:
        return None
    return str((Decimal(sum(values)) / Decimal(len(values))).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _highlight(e: JournalEntry) -> Highlight:
    name = e.coffee.name if e.coffee else e.coffee_label or ("Hidden sample" if e.identity_hidden else "Unidentified coffee")
    return Highlight(source=e.source, id=e.id, tasted_at=e.tasted_at, name=name, enjoyment=e.enjoyment or 0, origin=e.origin)


def summary(db: Session) -> Summary:
    f = journal_rows(JournalQuery())
    counts = dict(db.execute(select(f.c.source, func.count()).group_by(f.c.source)).all())
    rated = db.scalar(select(func.count()).select_from(f).where(f.c.enjoyment.is_not(None))) or 0
    coffee_ids = [cid for (cid,) in db.execute(select(f.c.coffee_id).where(f.c.coffee_id.is_not(None)).distinct())]
    unidentified = db.scalar(select(func.count()).select_from(f).where(f.c.coffee_id.is_(None))) or 0
    with_notes = db.scalar(select(func.count()).select_from(f).where(f.c.observed_notes != "[]")) or 0
    notes = _note_counts(db, f)
    coffees = list(db.scalars(select(Coffee).where(Coffee.id.in_(coffee_ids)))) if coffee_ids else []
    countries = Counter(c.country for c in coffees if c.country)
    processes = Counter(c.process for c in coffees if c.process)
    top_rows = db.execute(
        select(f).where(f.c.enjoyment.is_not(None)).order_by(f.c.enjoyment.desc(), f.c.tasted_at.desc(), f.c.id.desc()).limit(5)
    ).all()
    recent_rows = db.execute(select(f).where(f.c.enjoyment >= 8).order_by(f.c.tasted_at.desc(), f.c.id.desc()).limit(5)).all()
    favorites = db.execute(
        select(Coffee.id, Coffee.name).where(Coffee.is_favorite.is_(True), Coffee.id.in_(coffee_ids)).order_by(Coffee.name)
    ).all() if coffee_ids else []  # fmt: skip
    as_counts = lambda c: [Count(label=k, count=v) for k, v in sorted(c.items(), key=lambda kv: (-kv[1], kv[0].casefold()))]  # noqa: E731
    return Summary(
        entries=sum(counts.values()), brew_reviews=counts.get("brew", 0), tastings=counts.get("tasting", 0),
        rated=rated, coffees_tasted=len(coffee_ids), unidentified=unidentified,
        cupping_sessions=db.scalar(select(func.count()).select_from(CuppingSession).where(CuppingSession.archived_at.is_(None))) or 0,
        visits=db.scalar(select(func.count()).select_from(Visit).where(Visit.archived_at.is_(None))) or 0,
        descriptors_basis=with_notes, top_descriptors=as_counts(notes)[:12],
        countries=as_counts(countries)[:10], processes=as_counts(processes)[:10],
        highest_rated=[_highlight(e) for e in _entries(db, top_rows)],
        recent_enjoyed=[_highlight(e) for e in _entries(db, recent_rows)],
        favorite_coffees=[Ref(id=i, name=n) for i, n in favorites],
    )  # fmt: skip


# --- comparison ------------------------------------------------------------------

_KIND = {"brew": "brew", "tasting": "tasting", "visit": "tasting", "cupping": "cupping", "history": "history"}


def _evidence(entries: list[JournalEntry]) -> list[Evidence]:
    out = []
    for kind in ("brew", "tasting", "cupping", "history"):
        group = [e for e in entries if _KIND[e.origin] == kind]
        if not group:
            continue
        enjoy = [e.enjoyment for e in group if e.enjoyment is not None]
        profile = []
        for dim in PROFILE:
            values = [getattr(e, dim) for e in group if getattr(e, dim) is not None]
            profile.append(ProfileStat(dimension=dim, mean=mean_text(values), n=len(values)))
        out.append(Evidence(
            kind=kind, count=len(group), rated=len(enjoy), mean_enjoyment=mean_text(enjoy), profile=profile,  # type: ignore[arg-type]
            first=min(e.tasted_at for e in group), last=max(e.tasted_at for e in group),
        ))  # fmt: skip
    return out


def _noted(entries: list[JournalEntry]) -> list[Count]:
    counts: Counter = Counter()
    spelling: dict[str, str] = {}
    for e in entries:
        for n in e.observed_notes:
            spelling.setdefault(n.casefold(), n)
            counts[spelling[n.casefold()]] += 1
    return [Count(label=k, count=v) for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].casefold()))]


def _roaster_notes(db: Session, coffee_id: int) -> list[str]:
    return list(db.scalars(select(CoffeeTastingNote.note).where(CoffeeTastingNote.coffee_id == coffee_id).order_by(CoffeeTastingNote.position)))


def compare(db: Session, coffee_ids: list[int], tasting_ids: list[int]) -> Comparison:
    total = len(coffee_ids) + len(tasting_ids)
    if not 2 <= total <= 4 or len(set(coffee_ids)) != len(coffee_ids) or len(set(tasting_ids)) != len(tasting_ids):
        raise DomainValidationError([field_error("coffees", "compare_count", "Choose two to four different coffees or tastings.")])
    columns = []
    for cid in coffee_ids:
        coffee = db.get(Coffee, cid)
        if coffee is None:
            raise NotFoundError("Coffee")
        entries, _ = list_journal(db, JournalQuery(coffee_id=cid, limit=500))
        roaster = db.get(Roaster, coffee.roaster_id) if coffee.roaster_id else None
        columns.append(CompareColumn(
            kind="coffee", id=cid, name=coffee.name, roaster=roaster.name if roaster else None,
            country=coffee.country, region=coffee.region, variety=coffee.variety, process=coffee.process,
            roast_level=coffee.roast_level, roaster_notes=_roaster_notes(db, cid), observed_notes=_noted(entries),
            contexts=[Count(label=k, count=v) for k, v in Counter(e.context for e in entries).most_common()],
            evidence=_evidence(entries), entries=len(entries),
        ))  # fmt: skip
    for tid in tasting_ids:
        try:
            e = get_entry(db, "tasting", tid)
        except NotFoundError:
            raise NotFoundError("Tasting") from None
        coffee = db.get(Coffee, e.coffee.id) if e.coffee else None
        roaster_name = e.roaster.name if e.roaster else e.roaster_label
        columns.append(CompareColumn(
            kind="tasting", id=tid, name=(coffee.name if coffee else e.coffee_label) or ("Hidden sample" if e.identity_hidden else "Unidentified coffee"),
            roaster=roaster_name, country=coffee.country if coffee else None, region=coffee.region if coffee else None,
            variety=coffee.variety if coffee else None, process=coffee.process if coffee else None,
            roast_level=coffee.roast_level if coffee else None, roaster_notes=_roaster_notes(db, coffee.id) if coffee else [],
            observed_notes=_noted([e]), contexts=[Count(label=e.context, count=1)], evidence=_evidence([e]), entries=1,
        ))  # fmt: skip
    return Comparison(columns=columns, caution=CAUTION)


def coffee_sensory(db: Session, coffee_id: int) -> CoffeeSensory:
    if db.get(Coffee, coffee_id) is None:
        raise NotFoundError("Coffee")
    entries, _ = list_journal(db, JournalQuery(coffee_id=coffee_id, limit=500))
    non_brew = [e for e in entries if e.source == "tasting"]
    brew_reviews = db.scalar(select(func.count()).select_from(journal_rows(JournalQuery(coffee_id=coffee_id, origin="brew")))) or 0
    visit_ids = {e.visit.id: e.visit for e in non_brew if e.visit}
    cups = {e.cupping.id: e.cupping for e in non_brew if e.cupping}
    history = sorted((e for e in entries if e.enjoyment is not None), key=lambda e: (e.tasted_at, e.id))
    return CoffeeSensory(
        coffee_id=coffee_id, entries=non_brew[:8], brew_review_count=brew_reviews,
        observed_notes=_noted(entries)[:15], enjoyment_history=[_highlight(e) for e in history][-20:],
        visits=list(visit_ids.values()), cupping=list(cups.values()),
    )  # fmt: skip


def require_dates(date_from: Optional[date], date_to: Optional[date]) -> None:
    if date_from and date_to and date_from > date_to:
        raise DomainValidationError([field_error("date_to", "date_range", "The end date is before the start date.")])

