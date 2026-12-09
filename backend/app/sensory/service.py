"""Tastings, cupping sessions and visits (ADR-8). No function here touches the ledger.

Writes commit through ``commit`` (guarded: FK/UNIQUE → 409, lock timeout → 503);
multi-row changes run in one ``write_transaction``. Reads batch their lookups
(``tasting_reads``) so lists never issue a query per row.
"""

import json
import os
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Iterable, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.brewing.service import ratio_text
from app.core import clock
from app.core.config import get_timezone
from app.core.errors import ConflictError, DomainValidationError, NotFoundError, commit, guarded
from app.db.session import write_transaction
from app.inventory.ledger import field_error
from app.library.models import Coffee, CoffeeTastingNote, Roaster
from app.library.service import _escape_like
from app.photos import storage
from app.sensory.models import MAX_VISIT_PHOTOS, CuppingSession, Tasting, Visit, VisitPhoto
from app.sensory.schemas import (
    CuppingComplete,
    CuppingCreate,
    CuppingRead,
    CuppingRef,
    CuppingSummaryRead,
    CuppingUpdate,
    Ref,
    SampleCreate,
    StageRead,
    TastingCreate,
    TastingRead,
    TastingUpdate,
    VisitCreate,
    VisitDetail,
    VisitPhotoRead,
    VisitRead,
    VisitUpdate,
)

ASSESSMENT_FIELDS = (
    "aroma", "sweetness", "acidity", "body", "clarity", "bitterness", "astringency", "aftertaste",
    "balance", "enjoyment",
)  # fmt: skip
VISIT_CONTEXT = {"roastery": "roastery", "cafe": "cafe", "festival": "event", "cupping_event": "event", "other": "other"}


def local_noon(day: date) -> datetime:
    """A date without a time is stored as local midday, so it sorts inside its day."""
    return datetime.combine(day, time(12, 0), tzinfo=get_timezone()).astimezone(timezone.utc)


def local_bounds(start: Optional[date], end: Optional[date]) -> tuple[Optional[datetime], Optional[datetime]]:
    """[start 00:00, end+1 00:00) in local time, as UTC instants."""
    tz = get_timezone()
    lo = datetime.combine(start, time.min, tzinfo=tz).astimezone(timezone.utc) if start else None
    hi = None
    if end:
        hi = datetime.combine(end + timedelta(days=1), time.min, tzinfo=tz).astimezone(timezone.utc)
    return lo, hi


def _missing(field: str, what: str) -> DomainValidationError:
    return DomainValidationError([field_error(field, f"{what}_not_found", f"That {what} does not exist.")])


# --- reads ---------------------------------------------------------------------


@dataclass
class _Lookups:
    coffees: dict[int, Coffee]
    roasters: dict[int, Roaster]
    visits: dict[int, Visit]
    sessions: dict[int, CuppingSession]
    notes: dict[int, list[str]]


def _lookups(db: Session, rows: list[Tasting]) -> _Lookups:
    coffee_ids = {t.coffee_id for t in rows if t.coffee_id}
    coffees = {c.id: c for c in db.scalars(select(Coffee).where(Coffee.id.in_(coffee_ids)))} if coffee_ids else {}
    roaster_ids = {t.roaster_id for t in rows if t.roaster_id}
    roasters = {r.id: r for r in db.scalars(select(Roaster).where(Roaster.id.in_(roaster_ids)))} if roaster_ids else {}
    visit_ids = {t.visit_id for t in rows if t.visit_id}
    visits = {v.id: v for v in db.scalars(select(Visit).where(Visit.id.in_(visit_ids)))} if visit_ids else {}
    session_ids = {t.cupping_session_id for t in rows if t.cupping_session_id}
    sessions = (
        {s.id: s for s in db.scalars(select(CuppingSession).where(CuppingSession.id.in_(session_ids)))} if session_ids else {}
    )
    notes: dict[int, list[str]] = {}
    if coffee_ids:
        for n in db.scalars(
            select(CoffeeTastingNote).where(CoffeeTastingNote.coffee_id.in_(coffee_ids)).order_by(CoffeeTastingNote.position)
        ):
            notes.setdefault(n.coffee_id, []).append(n.note)
    return _Lookups(coffees, roasters, visits, sessions, notes)


def hidden(session: Optional[CuppingSession]) -> bool:
    return bool(session and session.blind and session.revealed_at is None)


def _stages(raw: str) -> list[StageRead]:
    return [StageRead.model_validate(s) for s in json.loads(raw)]


def tasting_reads(db: Session, rows: list[Tasting]) -> list[TastingRead]:
    lk = _lookups(db, rows)
    out = []
    for t in rows:
        session = lk.sessions.get(t.cupping_session_id) if t.cupping_session_id else None
        masked = hidden(session)
        coffee = lk.coffees.get(t.coffee_id) if t.coffee_id and not masked else None
        roaster = lk.roasters.get(t.roaster_id) if t.roaster_id and not masked else None
        visit = lk.visits.get(t.visit_id) if t.visit_id else None
        out.append(TastingRead(
            id=t.id, tasted_at=t.tasted_at, time_known=bool(t.time_known), context=t.context,
            coffee=Ref(id=coffee.id, name=coffee.name) if coffee else None,
            roaster=Ref(id=roaster.id, name=roaster.name) if roaster else None,
            coffee_label=None if masked else t.coffee_label, roaster_label=None if masked else t.roaster_label,
            identity_hidden=masked,
            visit=Ref(id=visit.id, name=visit.venue_name) if visit else None,
            cupping=CuppingRef(
                id=session.id, title=session.title, blind=bool(session.blind),
                revealed=session.revealed_at is not None, status=session.status,
            ) if session else None,
            sample_label=t.sample_label, sample_position=t.sample_position, is_preferred=bool(t.is_preferred),
            method=t.method, preparation=t.preparation,
            **{f: getattr(t, f) for f in ASSESSMENT_FIELDS},
            observed_notes=json.loads(t.observed_notes),
            roaster_notes=[] if masked or not t.coffee_id else lk.notes.get(t.coffee_id, []),
            stages=_stages(t.stages), notes=t.notes,
            would_repeat=None if t.would_repeat is None else bool(t.would_repeat),
            would_buy=None if t.would_buy is None else bool(t.would_buy),
            purchased=bool(t.purchased), is_archived=t.archived_at is not None,
            created_at=t.created_at, updated_at=t.updated_at,
        ))  # fmt: skip
    return out


def tasting_read(db: Session, t: Tasting) -> TastingRead:
    return tasting_reads(db, [t])[0]


# --- tastings ------------------------------------------------------------------


def get_tasting(db: Session, tasting_id: int) -> Tasting:
    t = db.get(Tasting, tasting_id)
    if t is None:
        raise NotFoundError("Tasting")
    return t


def _identity(db: Session, t: Tasting, values: dict[str, Any]) -> None:
    """Apply coffee/roaster links. Linking a coffee keeps the label as recorded and
    fills only what is missing (the coffee's name, its roaster)."""
    if "coffee_id" in values:
        cid = values["coffee_id"]
        coffee = db.get(Coffee, cid) if cid else None
        if cid and coffee is None:
            raise _missing("coffee_id", "coffee")
        t.coffee_id = cid
        if coffee is not None:
            if not t.coffee_label and "coffee_label" not in values:
                t.coffee_label = coffee.name
            if coffee.roaster_id and "roaster_id" not in values and t.roaster_id is None:
                t.roaster_id = coffee.roaster_id
    if "roaster_id" in values:
        rid = values["roaster_id"]
        if rid and db.get(Roaster, rid) is None:
            raise _missing("roaster_id", "roaster")
        t.roaster_id = rid
    if t.roaster_id and not t.roaster_label and "roaster_label" not in values:
        roaster = db.get(Roaster, t.roaster_id)
        t.roaster_label = roaster.name if roaster else None
    for f in ("coffee_label", "roaster_label"):
        if f in values:
            setattr(t, f, values[f])


def _when(t: Tasting, values: dict[str, Any]) -> None:
    if values.get("tasted_at") is not None:
        t.tasted_at, t.time_known = values["tasted_at"], True
    elif values.get("tasted_on") is not None:
        t.tasted_at, t.time_known = local_noon(values["tasted_on"]), False


def _assess(t: Tasting, values: dict[str, Any]) -> None:
    for f in (*ASSESSMENT_FIELDS, "notes", "would_repeat", "would_buy", "method", "preparation", "purchased"):
        if f in values:
            setattr(t, f, values[f])
    if "observed_notes" in values:
        t.observed_notes = json.dumps(values["observed_notes"], ensure_ascii=False)
    if "stages" in values:
        full = [
            {"label": st["label"], "temperature_c": st.get("temperature_c"),
             "observed_notes": st.get("observed_notes", []), "notes": st.get("notes")}
            for st in values["stages"]
        ]  # fmt: skip  (exclude_unset also drops nested defaults)
        t.stages = json.dumps(full, ensure_ascii=False)


def create_tasting(db: Session, data: TastingCreate) -> TastingRead:
    values = data.model_dump(exclude_unset=True)
    visit = db.get(Visit, data.visit_id) if data.visit_id is not None else None
    if data.visit_id is not None and visit is None:
        raise _missing("visit_id", "visit")
    now = clock.utcnow()
    # A visit tasting happened on the visit's day and, unless said otherwise, in the visit's kind of place.
    context = data.context if "context" in data.model_fields_set or visit is None else VISIT_CONTEXT[visit.kind]
    day = visit.visited_on if visit is not None else clock.local_today()
    t = Tasting(
        tasted_at=local_noon(day), time_known=False, context=context,
        visit_id=data.visit_id, observed_notes="[]", stages="[]", created_at=now, updated_at=now,
    )  # fmt: skip
    _when(t, values)
    _identity(db, t, values)
    _assess(t, values)
    db.add(t)
    commit(db)
    return tasting_read(db, t)


def update_tasting(db: Session, tasting_id: int, data: TastingUpdate) -> TastingRead:
    t = get_tasting(db, tasting_id)
    values = data.model_dump(exclude_unset=True)
    if t.cupping_session_id is not None:
        for f in ("context", "visit_id", "tasted_on", "tasted_at"):
            if f in values:
                raise DomainValidationError([field_error(f, "sample_field", "Set this on the cupping session, not the sample.")])
        session = db.get(CuppingSession, t.cupping_session_id)
        if session is not None and session.status == "completed":
            _check_completed_identity(t, values)
        if "sample_label" in values:
            taken = {(x.sample_label or "").casefold() for x in _samples(db, t.cupping_session_id) if x.id != t.id}
            if values["sample_label"].casefold() in taken:
                raise DomainValidationError([field_error("sample_label", "label_taken", "Another sample already uses this label.")])
    else:
        if values.get("context") == "cupping":
            raise DomainValidationError([field_error("context", "cupping_context", "Cupping samples are added to a cupping session.")])
        if "sample_label" in values:
            raise DomainValidationError([field_error("sample_label", "not_a_sample", "Only cupping samples have a label.")])
    if values.get("visit_id") is not None and db.get(Visit, values["visit_id"]) is None:
        raise _missing("visit_id", "visit")
    with guarded(db):
        _when(t, values)
        _identity(db, t, values)
        _assess(t, values)
        for f in ("context", "visit_id", "sample_label"):
            if f in values:
                setattr(t, f, values[f])
        t.updated_at = clock.utcnow()
    commit(db)
    return tasting_read(db, t)


def _check_completed_identity(t: Tasting, values: dict[str, Any]) -> None:
    """A completed session keeps its samples as recorded: labels and identities are fixed,
    observations stay editable, and an unidentified sample may still be linked once."""
    if "sample_label" in values and values["sample_label"] != t.sample_label:
        raise ConflictError("cupping_completed", "Sample labels are fixed once the session is completed.")
    for f in ("coffee_label", "roaster_label"):
        if f in values and getattr(t, f) is not None and values[f] != getattr(t, f):
            raise ConflictError("cupping_completed", "The recorded identity of a completed session's sample is fixed.")
    for f in ("coffee_id", "roaster_id"):
        if f in values and getattr(t, f) is not None and values[f] != getattr(t, f):
            raise ConflictError("cupping_completed", "A completed session's sample can be linked once, not re-linked.")


def set_tasting_archived(db: Session, tasting_id: int, archived: bool) -> TastingRead:
    t = get_tasting(db, tasting_id)
    t.archived_at = clock.utcnow() if archived else None
    t.updated_at = clock.utcnow()
    commit(db)
    return tasting_read(db, t)


def delete_tasting(db: Session, tasting_id: int) -> None:
    with write_transaction(db):
        t = get_tasting(db, tasting_id)
        if t.cupping_session_id is not None:
            session = db.get(CuppingSession, t.cupping_session_id)
            if session is not None and session.status == "completed":
                raise ConflictError("cupping_completed", "Samples of a completed cupping session are kept; archive the session instead.")
        db.delete(t)
        db.flush()


# --- cupping -------------------------------------------------------------------


def get_cupping(db: Session, session_id: int) -> CuppingSession:
    s = db.get(CuppingSession, session_id)
    if s is None:
        raise NotFoundError("Cupping session")
    return s


def _samples(db: Session, session_id: int) -> list[Tasting]:
    return list(
        db.scalars(select(Tasting).where(Tasting.cupping_session_id == session_id).order_by(Tasting.sample_position, Tasting.id))
    )


def _assessed(t: Tasting) -> bool:
    return any(getattr(t, f) is not None for f in ASSESSMENT_FIELDS) or t.observed_notes != "[]" or bool(t.notes)


def cupping_read(db: Session, s: CuppingSession) -> CuppingRead:
    samples = _samples(db, s.id)
    visit = db.get(Visit, s.visit_id) if s.visit_id else None
    preferred = next((t.id for t in samples if t.is_preferred), None)
    return CuppingRead(
        id=s.id, title=s.title, held_at=s.held_at, location=s.location,
        visit=Ref(id=visit.id, name=visit.venue_name) if visit else None,
        purpose=s.purpose, notes=s.notes, blind=bool(s.blind), revealed_at=s.revealed_at, identity_hidden=hidden(s),
        dose_mg=s.dose_mg, water_mg=s.water_mg, water_temp_c=s.water_temp_c, grind_setting=s.grind_setting,
        prep_notes=s.prep_notes, ratio=ratio_text(s.dose_mg, s.water_mg) if s.dose_mg and s.water_mg else None,
        status=s.status, completed_at=s.completed_at, conclusion=s.conclusion, preferred_sample_id=preferred,
        sample_count=len(samples), assessed_count=sum(_assessed(t) for t in samples),
        is_archived=s.archived_at is not None, created_at=s.created_at, updated_at=s.updated_at,
        samples=tasting_reads(db, samples),
    )  # fmt: skip


def list_cupping(db: Session, status: Optional[str], include_archived: bool, limit: int, offset: int) -> tuple[list[CuppingSummaryRead], int]:
    stmt = select(CuppingSession)
    if status:
        stmt = stmt.where(CuppingSession.status == status)
    if not include_archived:
        stmt = stmt.where(CuppingSession.archived_at.is_(None))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(db.scalars(stmt.order_by(CuppingSession.held_at.desc(), CuppingSession.id.desc()).limit(limit).offset(offset)))
    counts = dict(
        db.execute(
            select(Tasting.cupping_session_id, func.count()).where(Tasting.cupping_session_id.in_([r.id for r in rows])).group_by(Tasting.cupping_session_id)
        ).all()
    ) if rows else {}
    visit_ids = {r.visit_id for r in rows if r.visit_id}
    visits = {v.id: v for v in db.scalars(select(Visit).where(Visit.id.in_(visit_ids)))} if visit_ids else {}
    return [
        CuppingSummaryRead(
            id=r.id, title=r.title, held_at=r.held_at, location=r.location, status=r.status, blind=bool(r.blind),
            sample_count=counts.get(r.id, 0), is_archived=r.archived_at is not None,
            visit=Ref(id=r.visit_id, name=visits[r.visit_id].venue_name) if r.visit_id in visits else None,
        )
        for r in rows
    ], total  # fmt: skip


_PREP = ("location", "purpose", "notes", "dose_mg", "water_mg", "water_temp_c", "grind_setting", "prep_notes")


def create_cupping(db: Session, data: CuppingCreate) -> CuppingRead:
    if data.visit_id is not None and db.get(Visit, data.visit_id) is None:
        raise _missing("visit_id", "visit")
    now = clock.utcnow()
    s = CuppingSession(
        title=data.title, held_at=data.held_at or now, visit_id=data.visit_id, blind=data.blind,
        status="draft", created_at=now, updated_at=now, **{f: getattr(data, f) for f in _PREP},
    )  # fmt: skip
    db.add(s)
    commit(db)
    return cupping_read(db, s)


def _set_preferred(db: Session, s: CuppingSession, sample_id: Optional[int]) -> None:
    samples = _samples(db, s.id)
    if sample_id is not None and sample_id not in {t.id for t in samples}:
        raise DomainValidationError([field_error("preferred_sample_id", "not_a_sample", "Choose one of this session's samples.")])
    for t in samples:  # clear first so the partial UNIQUE index holds
        if t.is_preferred and t.id != sample_id:
            t.is_preferred = False
    db.flush()
    for t in samples:
        if t.id == sample_id:
            t.is_preferred = True
    db.flush()


def update_cupping(db: Session, session_id: int, data: CuppingUpdate) -> CuppingRead:
    values = data.model_dump(exclude_unset=True)
    with write_transaction(db):
        s = get_cupping(db, session_id)
        if values.get("visit_id") is not None and db.get(Visit, values["visit_id"]) is None:
            raise _missing("visit_id", "visit")
        if s.status == "completed":
            if "held_at" in values and values["held_at"] != s.held_at:
                raise ConflictError("cupping_completed", "The time of a completed session is fixed.")
            if "preferred_sample_id" in values and values["preferred_sample_id"] != next(
                (t.id for t in _samples(db, s.id) if t.is_preferred), None
            ):
                raise ConflictError("cupping_completed", "The preferred sample is chosen when completing the session.")
        for f in (*_PREP, "title", "visit_id", "conclusion"):
            if f in values:
                setattr(s, f, values[f])
        if "held_at" in values and values["held_at"] != s.held_at:
            s.held_at = values["held_at"]
            for t in _samples(db, s.id):
                t.tasted_at = s.held_at
        if "blind" in values and bool(values["blind"]) != bool(s.blind):
            if s.status == "completed" or s.revealed_at is not None:
                raise ConflictError("cupping_blind_fixed", "Blind mode cannot change after the samples are revealed or the session is completed.")
            s.blind = values["blind"]
        if "preferred_sample_id" in values:
            _set_preferred(db, s, values["preferred_sample_id"])
        s.updated_at = clock.utcnow()
        db.flush()
        result = cupping_read(db, s)
    return result


def _next_label(existing: Iterable[str]) -> str:
    taken = {e.upper() for e in existing}
    for i in range(26):
        if chr(65 + i) not in taken:
            return chr(65 + i)
    n = 27
    while str(n) in taken:
        n += 1
    return str(n)


def add_sample(db: Session, session_id: int, data: SampleCreate) -> CuppingRead:
    values = data.model_dump(exclude_unset=True)
    with write_transaction(db):
        s = get_cupping(db, session_id)
        if s.status != "draft":
            raise ConflictError("cupping_completed", "Samples can only be added while the session is in preparation.")
        samples = _samples(db, s.id)
        label = data.sample_label or _next_label(t.sample_label or "" for t in samples)
        if label.casefold() in {(t.sample_label or "").casefold() for t in samples}:
            raise DomainValidationError([field_error("sample_label", "label_taken", "Another sample already uses this label.")])
        now = clock.utcnow()
        t = Tasting(
            tasted_at=s.held_at, time_known=True, context="cupping", cupping_session_id=s.id, sample_label=label,
            sample_position=max((x.sample_position for x in samples), default=-1) + 1, preparation=data.preparation,
            observed_notes="[]", stages="[]", created_at=now, updated_at=now,
        )  # fmt: skip
        _identity(db, t, values)
        db.add(t)
        s.updated_at = now
        db.flush()
        result = cupping_read(db, s)
    return result


def reveal_cupping(db: Session, session_id: int) -> CuppingRead:
    s = get_cupping(db, session_id)
    if not s.blind:
        raise ConflictError("cupping_not_blind", "This session is not blind; identities are already visible.")
    if s.revealed_at is None:
        s.revealed_at = clock.utcnow()
        s.updated_at = s.revealed_at
        commit(db)
    return cupping_read(db, s)


def complete_cupping(db: Session, session_id: int, data: CuppingComplete) -> CuppingRead:
    with write_transaction(db):
        s = get_cupping(db, session_id)
        if s.status == "completed":
            raise ConflictError("cupping_completed", "This session is already completed.")
        if not _samples(db, s.id):
            raise ConflictError("cupping_no_samples", "Add at least one sample before completing the session.")
        if "preferred_sample_id" in data.model_fields_set:
            _set_preferred(db, s, data.preferred_sample_id)
        if "conclusion" in data.model_fields_set:
            s.conclusion = data.conclusion
        now = clock.utcnow()
        s.status, s.completed_at, s.updated_at = "completed", now, now
        db.flush()
        result = cupping_read(db, s)
    return result


def set_cupping_archived(db: Session, session_id: int, archived: bool) -> CuppingRead:
    s = get_cupping(db, session_id)
    s.archived_at = clock.utcnow() if archived else None
    s.updated_at = clock.utcnow()
    commit(db)
    return cupping_read(db, s)


def delete_cupping(db: Session, session_id: int) -> None:
    with write_transaction(db):
        s = get_cupping(db, session_id)
        if s.status == "completed":
            raise ConflictError("cupping_completed", "A completed cupping session is kept as history; archive it instead.")
        db.delete(s)  # draft samples go with it (ON DELETE CASCADE)
        db.flush()


# --- visits --------------------------------------------------------------------


def get_visit(db: Session, visit_id: int) -> Visit:
    v = db.get(Visit, visit_id)
    if v is None:
        raise NotFoundError("Visit")
    return v


def _visit_reads(db: Session, rows: list[Visit]) -> list[VisitRead]:
    ids = [v.id for v in rows]
    tastings = dict(db.execute(select(Tasting.visit_id, func.count()).where(Tasting.visit_id.in_(ids)).group_by(Tasting.visit_id)).all()) if ids else {}
    photos: dict[int, list[int]] = {}
    if ids:
        for vid, pid in db.execute(
            select(VisitPhoto.visit_id, VisitPhoto.id).where(VisitPhoto.visit_id.in_(ids)).order_by(VisitPhoto.position, VisitPhoto.id)
        ):
            photos.setdefault(vid, []).append(pid)
    rids = {v.roaster_id for v in rows if v.roaster_id}
    roasters = {r.id: r for r in db.scalars(select(Roaster).where(Roaster.id.in_(rids)))} if rids else {}
    return [
        VisitRead(
            id=v.id, venue_name=v.venue_name, kind=v.kind,
            roaster=Ref(id=v.roaster_id, name=roasters[v.roaster_id].name) if v.roaster_id in roasters else None,
            visited_on=v.visited_on, city=v.city, country=v.country, address=v.address, website=v.website,
            notes=v.notes, enjoyment=v.enjoyment, would_return=None if v.would_return is None else bool(v.would_return),
            is_favorite=bool(v.is_favorite), is_archived=v.archived_at is not None,
            tasting_count=tastings.get(v.id, 0), photo_count=len(photos.get(v.id, [])),
            cover_photo_id=(photos.get(v.id) or [None])[0], created_at=v.created_at, updated_at=v.updated_at,
        )
        for v in rows
    ]  # fmt: skip


def visit_detail(db: Session, v: Visit) -> VisitDetail:
    base = _visit_reads(db, [v])[0]
    tastings = list(db.scalars(select(Tasting).where(Tasting.visit_id == v.id).order_by(Tasting.tasted_at, Tasting.id)))
    sessions = list(db.scalars(select(CuppingSession).where(CuppingSession.visit_id == v.id).order_by(CuppingSession.held_at)))
    counts = dict(
        db.execute(select(Tasting.cupping_session_id, func.count()).where(Tasting.cupping_session_id.in_([s.id for s in sessions])).group_by(Tasting.cupping_session_id)).all()
    ) if sessions else {}
    photos = list(db.scalars(select(VisitPhoto).where(VisitPhoto.visit_id == v.id).order_by(VisitPhoto.position, VisitPhoto.id)))
    return VisitDetail(
        **base.model_dump(), tastings=tasting_reads(db, tastings),
        cupping=[
            CuppingSummaryRead(
                id=s.id, title=s.title, held_at=s.held_at, location=s.location, status=s.status, blind=bool(s.blind),
                sample_count=counts.get(s.id, 0), visit=Ref(id=v.id, name=v.venue_name), is_archived=s.archived_at is not None,
            )
            for s in sessions
        ],
        photos=[VisitPhotoRead.model_validate(p) for p in photos],
    )  # fmt: skip


@dataclass
class VisitQuery:
    q: Optional[str] = None
    kind: Optional[str] = None
    city: Optional[str] = None
    country: Optional[str] = None
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    favorite: Optional[bool] = None
    status: str = "active"
    limit: int = 50
    offset: int = 0


def list_visits(db: Session, query: VisitQuery) -> tuple[list[VisitRead], int]:
    stmt = select(Visit)
    for token in (query.q or "").split():
        like = _escape_like(token)
        stmt = stmt.where(or_(*(c.ilike(like, escape="\\") for c in (Visit.venue_name, Visit.city, Visit.country, Visit.notes))))
    if query.kind:
        stmt = stmt.where(Visit.kind == query.kind)
    if query.city:
        stmt = stmt.where(func.lower(Visit.city) == query.city.lower())
    if query.country:
        stmt = stmt.where(func.lower(Visit.country) == query.country.lower())
    if query.date_from:
        stmt = stmt.where(Visit.visited_on >= query.date_from)
    if query.date_to:
        stmt = stmt.where(Visit.visited_on <= query.date_to)
    if query.favorite is not None:
        stmt = stmt.where(Visit.is_favorite == query.favorite)
    if query.status == "active":
        stmt = stmt.where(Visit.archived_at.is_(None))
    elif query.status == "archived":
        stmt = stmt.where(Visit.archived_at.is_not(None))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(db.scalars(stmt.order_by(Visit.visited_on.desc(), Visit.id.desc()).limit(query.limit).offset(query.offset)))
    return _visit_reads(db, rows), total


def _visit_values(db: Session, v: Visit, values: dict[str, Any]) -> None:
    if values.get("roaster_id") is not None and db.get(Roaster, values["roaster_id"]) is None:
        raise _missing("roaster_id", "roaster")
    for f, value in values.items():
        setattr(v, f, value)


def create_visit(db: Session, data: VisitCreate) -> VisitDetail:
    values = data.model_dump()
    values["visited_on"] = values["visited_on"] or clock.local_today()
    now = clock.utcnow()
    v = Visit(created_at=now, updated_at=now)
    _visit_values(db, v, values)
    db.add(v)
    commit(db)
    return visit_detail(db, v)


def update_visit(db: Session, visit_id: int, data: VisitUpdate) -> VisitDetail:
    v = get_visit(db, visit_id)
    _visit_values(db, v, data.model_dump(exclude_unset=True))
    v.updated_at = clock.utcnow()
    commit(db)
    return visit_detail(db, v)


def set_visit_archived(db: Session, visit_id: int, archived: bool) -> VisitDetail:
    v = get_visit(db, visit_id)
    v.archived_at = clock.utcnow() if archived else None
    v.updated_at = clock.utcnow()
    commit(db)
    return visit_detail(db, v)


def delete_visit(db: Session, visit_id: int) -> None:
    with write_transaction(db):
        v = get_visit(db, visit_id)
        if db.scalar(select(func.count()).select_from(Tasting).where(Tasting.visit_id == v.id)) or db.scalar(
            select(func.count()).select_from(CuppingSession).where(CuppingSession.visit_id == v.id)
        ):
            raise ConflictError("visit_has_records", "This visit has tastings or cupping sessions; archive it instead.")
        keys = list(db.scalars(select(VisitPhoto.storage_key).where(VisitPhoto.visit_id == v.id)))
        db.delete(v)  # photo rows go with it (ON DELETE CASCADE)
        db.flush()
    storage.remove_quietly(keys)  # after commit; failures leave reportable orphans


# --- visit photos --------------------------------------------------------------


def create_visit_photo(db: Session, visit_id: int, upload: Any, caption: Optional[str]) -> VisitPhoto:
    """``upload`` is an ``app.photos.upload.Received``; its temp file is moved into
    place inside the transaction and removed again if the commit fails."""
    final_path = None
    try:
        with write_transaction(db), guarded(db):
            get_visit(db, visit_id)
            count = db.scalar(select(func.count()).select_from(VisitPhoto).where(VisitPhoto.visit_id == visit_id)) or 0
            if count >= MAX_VISIT_PHOTOS:
                raise ConflictError("photo_limit_reached", f"A visit can have at most {MAX_VISIT_PHOTOS} photos.")
            if db.scalar(select(VisitPhoto.id).where(VisitPhoto.visit_id == visit_id, VisitPhoto.sha256 == upload.sha256)):
                raise ConflictError("photo_duplicate", "This photo is already attached to the visit.")
            position = db.scalar(select(func.coalesce(func.max(VisitPhoto.position) + 1, 0)).where(VisitPhoto.visit_id == visit_id))
            photo = VisitPhoto(
                visit_id=visit_id, caption=caption, storage_key=storage.new_storage_key(upload.info.content_type),
                content_type=upload.info.content_type, byte_size=upload.byte_size, width=upload.info.width,
                height=upload.info.height, sha256=upload.sha256, original_filename=upload.original_filename,
                position=int(position or 0), created_at=clock.utcnow(),
            )  # fmt: skip
            db.add(photo)
            db.flush()
            final_path = storage.path_for_key(photo.storage_key)
            final_path.parent.mkdir(exist_ok=True)
            os.replace(upload.path, final_path)
    except BaseException:
        if final_path is not None:
            final_path.unlink(missing_ok=True)
        raise
    db.refresh(photo)
    return photo


def get_visit_photo(db: Session, photo_id: int) -> VisitPhoto:
    p = db.get(VisitPhoto, photo_id)
    if p is None:
        raise NotFoundError("Photo")
    return p


def update_visit_photo(db: Session, photo_id: int, caption: Optional[str]) -> VisitPhoto:
    p = get_visit_photo(db, photo_id)
    p.caption = caption
    commit(db)
    return p


def delete_visit_photo(db: Session, photo_id: int) -> None:
    p = get_visit_photo(db, photo_id)
    key = p.storage_key
    with guarded(db):
        db.delete(p)
    commit(db)
    storage.remove_quietly([key])


def visit_photo_file(db: Session, photo_id: int):
    p = get_visit_photo(db, photo_id)
    try:
        path = storage.path_for_key(p.storage_key)
    except ValueError:
        raise NotFoundError("Photo file") from None
    if not path.is_file():
        raise NotFoundError("Photo file")
    return path, p.content_type
