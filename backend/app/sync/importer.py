"""Historical Brew Bench import (docs/sync.md section 7).

Input: a Brew Bench export, either the app's local backup
(``{"app": "BrewBench", "exportedAt", "beans", "brews", "favorites"}``) or the Vapor
server's ``GET /v1/export`` (``{"serverTime", "beans", "brews", "favorites"}``); dates are
milliseconds since 1970 (``BrewJSON``). Synthetic exports only in tests.

Process: ``plan`` validates every record and decides every mapping without writing
(dry run = plan only). ``commit`` re-plans inside one write transaction and applies the
plan atomically: one ``import_batch``, one ``import_source_record`` per imported record
(original values verbatim), coffees/roasters/observations/favourites. Any error rolls
everything back. Re-importing is idempotent on ``(source_system, kind, source id)``:
unchanged records are skipped, records whose source values changed since the first
import are reported and left untouched.

Mapping (nothing invented):
* bean -> coffee, unless ``coffee_matches[bean]`` names an existing coffee (explicit
  match; the coffee is then linked, not modified). No bag, no stock, no price: the
  original ``roastDate``, ``roast``, ``short``, ``about``, ``tip``, ``recipeIDs`` stay in
  the source values. ``notes`` (flavour notes) become the coffee's tasting notes.
* roaster text -> a new roaster per distinct text, or the existing roaster chosen in
  ``roaster_matches`` (a roaster id, or ``"new"``); a case/space-folded name match is only
  reported as a ``roaster_match_suggested`` warning, never merged (Phase 7D); empty -> none.
* brew -> ``brew_observation`` (origin ``import``, ``historical``): never a ledger event.
  dose g -> exact integer mg (rounded to the milligram, reported when rounding
  changed the value); ratio -> ``ratio_milli``; clicks -> ``grind_clicks`` with the
  grinder given in the options or explicitly unknown; seconds -> ``brew_time_s`` (0 ->
  unknown); rating 1-5 -> ``rating_5``, 0 -> unrated; tags, note, brewedAt kept;
  recipeID -> ``template_id`` (known or not, reported), recipeName -> ``template_name``.
* favourite (``isFavorite``) -> ``recipe_favorite`` of that template.
* deleted records (``deletedAt``) are skipped and reported.
"""

from __future__ import annotations

import hashlib
import json
import math
import unicodedata
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.brewing.models import Equipment
from app.core import clock
from app.core.errors import DomainValidationError
from app.db.session import write_transaction
from app.library import service as library
from app.library.models import Coffee, Roaster
from app.library.schemas import CoffeeCreate, RoasterCreate
from app.sync import templates
from app.sync.models import MAX_JSON, BrewObservation, ImportBatch, ImportSourceRecord, RecipeFavorite
from app.sync.schemas import Uuid, strip_unstorable, unstorable

SYSTEM = "brewbench"
MAX_BEANS = 2_000
MAX_BREWS = 20_000
MAX_FAVORITES = 500
MAX_ISSUES = 200
MIN_MS = 946_684_800_000  # 2000-01-01
MAX_TAGS = 20


class ImportOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    coffee_matches: dict[Uuid, Uuid] = Field(default_factory=dict, max_length=MAX_BEANS,
                                             description="bean id -> existing coffee id (explicit match)")
    roaster_matches: dict[str, str] = Field(default_factory=dict, max_length=MAX_BEANS,
                                            description="roaster text -> existing roaster id or \"new\"")
    grinder_id: Optional[Uuid] = Field(default=None, description="grinder the clicks refer to; omitted = unknown")
    skip_invalid: bool = Field(default=False, description="import valid records and skip (report) invalid ones")


class ImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    export: dict[str, Any]
    options: ImportOptions = Field(default_factory=ImportOptions)


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha(value: Any) -> str:
    # surrogatepass: an export may carry unpaired surrogates (refused per record below), and
    # hashing the whole file must not fail on them.
    return hashlib.sha256(_canon(value).encode("utf-8", "surrogatepass")).hexdigest()


def _unstorable_record(raw: Any) -> Optional[str]:
    """Why a source record cannot be kept verbatim as provenance, or None."""
    text = _canon(raw)
    if unstorable(text):
        return "contains NUL characters or unpaired surrogates"
    if len(text) > MAX_JSON:
        return f"is larger than {MAX_JSON} characters"
    return None


def _fold(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _uuid(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    try:
        u = uuid.UUID(value)
    except ValueError:
        return None
    return None if u.int == 0 else str(u)


def _ms(value: Any) -> Optional[datetime]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    if value < MIN_MS or value > (clock.utcnow().timestamp() + 86_400) * 1000:
        return None
    return datetime.fromtimestamp(value / 1000, tz=timezone.utc)


def _text(value: Any, limit: int) -> Optional[str]:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or len(value) > limit or unstorable(value):
        return None
    return value


class Plan:
    def __init__(self) -> None:
        self.errors: list[dict] = []
        self.warnings: list[dict] = []
        self.counts = {k: 0 for k in (
            "beans", "brews", "favorites", "coffees_created", "coffees_matched", "roasters_created",
            "roasters_matched", "observations_created", "favorites_created", "unchanged", "changed_in_source",
            "skipped_deleted", "skipped_invalid", "unknown_templates", "doses_rounded", "unrated")}
        self.beans: list[dict] = []  # planned coffee writes
        self.brews: list[dict] = []
        self.favorites: list[dict] = []
        self.roasters: dict[str, dict] = {}  # folded name -> {"id": existing id | None, "name": text}
        self.bean_coffee: dict[str, Optional[str]] = {}  # bean id -> coffee public id (None: created in this batch)

    def issue(self, kind: str, record: str, source_id: str, code: str, detail: str) -> None:
        bucket = self.errors if kind == "error" else self.warnings
        if len(bucket) < MAX_ISSUES:
            bucket.append({"record": record, "source_id": strip_unstorable(source_id)[:64], "code": code, "detail": detail})

    def report(self) -> dict:
        return {"counts": self.counts, "errors": self.errors, "warnings": self.warnings,
                "error_count": self.counts["skipped_invalid"] if self.errors else 0,
                "can_commit": not self.errors or self._skip}

    _skip = False


def _prior(db: Session, kind: str) -> dict[str, ImportSourceRecord]:
    return {r.source_id: r for r in db.scalars(select(ImportSourceRecord).where(
        ImportSourceRecord.source_system == SYSTEM, ImportSourceRecord.source_kind == kind))}


def _records(export: dict, key: str, limit: int, plan: Plan) -> list:
    value = export.get(key, [])
    if not isinstance(value, list):
        plan.issue("error", key, "", "not_a_list", f"'{key}' must be a list.")
        return []
    if len(value) > limit:
        plan.issue("error", key, "", "too_many_records", f"At most {limit} {key} per import.")
        return []
    return value


def plan(db: Session, req: ImportRequest) -> Plan:
    p = Plan()
    p._skip = req.options.skip_invalid
    export = req.export
    if not any(k in export for k in ("beans", "brews", "favorites")):
        p.issue("error", "export", "", "not_a_brewbench_export", "No beans, brews or favorites found.")
    grinder = None
    if req.options.grinder_id is not None:
        grinder = db.scalar(select(Equipment).where(Equipment.public_id == req.options.grinder_id))
        if grinder is None or grinder.category != "grinder":
            p.issue("error", "options", req.options.grinder_id, "grinder_not_found", "The grinder is not in this workspace.")
            grinder = None
    roasters = {_fold(r.name): r for r in db.scalars(select(Roaster))}
    prior_beans, prior_brews, prior_favs = _prior(db, "bean"), _prior(db, "brew"), _prior(db, "favorite")

    seen_beans: set[str] = set()
    for raw in _records(export, "beans", MAX_BEANS, p):
        p.counts["beans"] += 1
        bid = _uuid(raw.get("id")) if isinstance(raw, dict) else None
        if bid is None:
            p.counts["skipped_invalid"] += 1
            p.issue("error", "bean", str(raw.get("id") if isinstance(raw, dict) else "")[:64], "invalid_id", "A bean needs a UUID id.")
            continue
        if bid in seen_beans:
            p.counts["skipped_invalid"] += 1
            p.issue("error", "bean", bid, "duplicate_id", "The export lists this bean id more than once.")
            continue
        seen_beans.add(bid)
        why = _unstorable_record(raw)
        if why:
            p.counts["skipped_invalid"] += 1
            p.issue("error", "bean", bid, "unstorable_record", f"The record {why}.")
            continue
        prior = prior_beans.get(bid)
        if prior is not None:
            if db.scalar(select(Coffee.id).where(Coffee.public_id == prior.entity_public_id)) is not None:
                p.bean_coffee[bid] = prior.entity_public_id
            else:  # imported before, coffee deleted since: its brews keep only the bean name
                p.issue("warning", "bean", bid, "coffee_deleted", "Imported before; its coffee was deleted since.")
            if prior.source_hash == _sha(raw):
                p.counts["unchanged"] += 1
            else:
                p.counts["changed_in_source"] += 1
                p.issue("warning", "bean", bid, "changed_in_source", "Imported before with other values; the existing coffee is kept.")
            continue
        if raw.get("deletedAt") is not None:
            p.counts["skipped_deleted"] += 1
            continue
        name = _text(raw.get("name"), 200)
        notes_raw = raw.get("notes", [])
        notes = [n for n in (_text(x, 200) for x in notes_raw) if n] if isinstance(notes_raw, list) else None
        if name is None or notes is None or len(notes) > MAX_TAGS:
            p.counts["skipped_invalid"] += 1
            p.issue("error", "bean", bid, "invalid_bean", "A bean needs a name (1-200 characters) and at most 20 notes.")
            continue
        entry: dict[str, Any] = {"source_id": bid, "raw": raw, "name": name, "notes": list(dict.fromkeys(notes))}
        roaster_choice = req.options.roaster_matches.get(_text(raw.get("roaster"), 200) or "")
        if bid not in req.options.coffee_matches and roaster_choice not in (None, "new") and db.scalar(
                select(Roaster.id).where(Roaster.public_id == _uuid(roaster_choice))) is None:
            p.counts["skipped_invalid"] += 1
            p.issue("error", "bean", bid, "roaster_not_found", "The matched roaster is not in this workspace.")
            continue
        match = req.options.coffee_matches.get(bid)
        if match is not None:
            coffee = db.scalar(select(Coffee).where(Coffee.public_id == match))
            if coffee is None:
                p.counts["skipped_invalid"] += 1
                p.issue("error", "bean", bid, "coffee_not_found", "The matched coffee is not in this workspace.")
                continue
            entry["coffee_id"] = coffee.public_id
            p.counts["coffees_matched"] += 1
        else:
            entry["coffee_id"] = None
            p.counts["coffees_created"] += 1
            roaster_text = _text(raw.get("roaster"), 200)
            if roaster_text is not None:
                # Owner decision (Phase 7D): a case/space-folded name match is a *suggestion*,
                # never an automatic merge. Only an explicit ``roaster_matches`` choice links an
                # existing roaster; the same exact text within one export shares one new roaster.
                key = roaster_text.strip()
                entry["roaster_key"] = key
                if key not in p.roasters:
                    choice = req.options.roaster_matches.get(roaster_text)
                    existing = None
                    if choice not in (None, "new"):  # checked above: it exists in this workspace
                        existing = db.scalar(select(Roaster).where(Roaster.public_id == _uuid(choice)))
                    p.roasters[key] = {"id": existing.public_id if existing else None, "name": roaster_text}
                    p.counts["roasters_matched" if existing else "roasters_created"] += 1
                    similar = roasters.get(_fold(roaster_text))
                    if choice is None and similar is not None:
                        p.issue("warning", "bean", bid, "roaster_match_suggested",
                                f"An existing roaster has a similar name ({similar.public_id}); a new roaster is "
                                "created unless roaster_matches links it.")
                    folded = {_fold(k): k for k in p.roasters if k != key}
                    if choice is None and _fold(key) in folded:
                        p.issue("warning", "bean", bid, "roaster_match_suggested",
                                "Another roaster in this export has a similar name; they are kept apart "
                                "unless roaster_matches links them.")
        p.bean_coffee[bid] = entry["coffee_id"]
        p.beans.append(entry)
        if raw.get("roastDate"):
            p.issue("warning", "bean", bid, "roast_date_kept_as_source",
                    "No bag is created: the roast date is kept with the source values.")

    seen_brews: set[str] = set()
    for raw in _records(export, "brews", MAX_BREWS, p):
        p.counts["brews"] += 1
        brid = _uuid(raw.get("id")) if isinstance(raw, dict) else None
        if brid is None:
            p.counts["skipped_invalid"] += 1
            p.issue("error", "brew", "", "invalid_id", "A brew needs a UUID id.")
            continue
        if brid in seen_brews:
            p.counts["skipped_invalid"] += 1
            p.issue("error", "brew", brid, "duplicate_id", "The export lists this brew id more than once.")
            continue
        seen_brews.add(brid)
        why = _unstorable_record(raw)
        if why:
            p.counts["skipped_invalid"] += 1
            p.issue("error", "brew", brid, "unstorable_record", f"The record {why}.")
            continue
        prior = prior_brews.get(brid)
        if prior is not None:
            if prior.source_hash == _sha(raw):
                p.counts["unchanged"] += 1
            else:
                p.counts["changed_in_source"] += 1
                p.issue("warning", "brew", brid, "changed_in_source", "Imported before with other values; kept as first imported.")
            continue
        if raw.get("deletedAt") is not None:
            p.counts["skipped_deleted"] += 1
            continue
        problems = []
        dose = raw.get("dose")
        dose_mg = None
        if isinstance(dose, bool) or not isinstance(dose, (int, float)) or not math.isfinite(dose) or not 0 < dose <= 2000:
            problems.append("dose must be a positive number of grams")
        else:
            dose_mg = int(round(dose * 1000))
            if abs(dose * 1000 - dose_mg) > 1e-6:
                p.counts["doses_rounded"] += 1
        brewed_at = _ms(raw.get("brewedAt"))
        if brewed_at is None:
            problems.append("brewedAt must be a plausible time in milliseconds")
        rating = raw.get("rating", 0)
        if isinstance(rating, bool) or not isinstance(rating, int) or not 0 <= rating <= 5:
            problems.append("rating must be 0-5")
            rating = 0
        if rating == 0:
            p.counts["unrated"] += 1
        tags_raw = raw.get("tags", [])
        tags = [t for t in (_text(x, 100) for x in tags_raw) if t] if isinstance(tags_raw, list) else None
        if tags is None or len(tags) > MAX_TAGS:
            problems.append("at most 20 tags")
        ratio = raw.get("ratio")
        ratio_milli = (int(round(ratio * 1000)) if isinstance(ratio, (int, float)) and not isinstance(ratio, bool)
                       and math.isfinite(ratio) and 0 < ratio <= 100 else None)
        ratio_milli = ratio_milli or None  # below 1:0.0005 rounds to 0: unknown, not zero
        clicks = raw.get("clicks")
        clicks = clicks if isinstance(clicks, int) and not isinstance(clicks, bool) and 0 <= clicks <= 1000 else None
        seconds = raw.get("seconds")
        seconds = seconds if isinstance(seconds, int) and not isinstance(seconds, bool) and 0 < seconds <= 172_800 else None
        template_id = _text(raw.get("recipeID"), 64)
        known = template_id is not None and templates.known(template_id)
        if template_id is not None and not known:
            p.counts["unknown_templates"] += 1
            p.issue("warning", "brew", brid, "unknown_template", "Recipe id not in the template registry; kept as recorded.")
        bean = _uuid(raw.get("beanID")) if raw.get("beanID") is not None else None
        coffee_name = _text(raw.get("beanName"), 200)
        if bean is None or bean not in p.bean_coffee:
            if bean is not None:
                p.issue("warning", "brew", brid, "bean_not_in_export", "The brew's bean is not in this export; only its name is kept.")
            bean = None
            if coffee_name is None:
                problems.append("a brew needs its bean or a bean name")
        note = raw.get("note")
        note = _text(note, 4000) if note else None
        if problems:
            p.counts["skipped_invalid"] += 1
            p.issue("error", "brew", brid, "invalid_brew", "; ".join(problems))
            continue
        t = templates.get_template(template_id) if known else None
        p.brews.append({
            "source_id": brid, "raw": raw, "bean": bean, "coffee_name": coffee_name, "dose_mg": dose_mg,
            "ratio_milli": ratio_milli, "grind_clicks": clicks, "brew_time_s": seconds, "brewed_at": brewed_at,
            "rating_5": rating or None, "tags": list(dict.fromkeys(tags)), "note": note, "template_id": template_id,
            "template_name": _text(raw.get("recipeName"), 200), "method": t.method if t else None,
            "grinder": grinder,
        })
        p.counts["observations_created"] += 1

    existing_favs = {f.template_id for f in db.scalars(select(RecipeFavorite).where(RecipeFavorite.template_id.is_not(None)))}
    seen_favs: set[str] = set()
    for raw in _records(export, "favorites", MAX_FAVORITES, p):
        p.counts["favorites"] += 1
        rid = _text(raw.get("recipeID"), 64) if isinstance(raw, dict) else None
        if rid is None or raw.get("isFavorite") not in (True, False) or _unstorable_record(raw):
            p.counts["skipped_invalid"] += 1
            p.issue("error", "favorite", "", "invalid_favorite", "A favourite needs a recipeID and isFavorite.")
            continue
        if rid in seen_favs:
            p.counts["skipped_invalid"] += 1
            p.issue("error", "favorite", rid, "duplicate_id", "The export lists this favourite more than once.")
            continue
        seen_favs.add(rid)
        if rid in prior_favs:
            p.counts["unchanged"] += 1
            continue
        if raw["isFavorite"] is not True:
            continue
        if not templates.known(rid):
            p.counts["unknown_templates"] += 1
            p.issue("warning", "favorite", rid, "unknown_template", "Recipe id not in the template registry; kept as recorded.")
        p.favorites.append({"source_id": rid, "raw": raw, "exists": rid in existing_favs})
        if rid not in existing_favs:
            p.counts["favorites_created"] += 1
    return p


def dry_run(db: Session, req: ImportRequest) -> dict:
    try:
        return {"dry_run": True, "status": "validated", **plan(db, req).report()}
    finally:
        db.rollback()


def _source(db: Session, batch: ImportBatch, kind: str, source_id: str, etype: str, entity: str, raw: Any) -> None:
    db.add(ImportSourceRecord(source_system=SYSTEM, source_kind=kind, source_id=source_id, entity_type=etype,
                              entity_public_id=entity, batch_id=batch.id, source_values=_canon(raw),
                              source_hash=_sha(raw), created_at=clock.utcnow()))


def commit(db: Session, req: ImportRequest) -> dict:
    with write_transaction(db):
        p = plan(db, req)
        report = p.report()
        if p.errors and not req.options.skip_invalid:
            raise DomainValidationError([{"in": "body", "field": e["record"], "code": e["code"], "message": e["detail"]}
                                         for e in p.errors[:50]])
        if not (p.beans or p.brews or p.favorites):
            return {"dry_run": False, "status": "no_changes", "batch_id": None, **report}
        exported = _ms(req.export.get("exportedAt") or req.export.get("serverTime"))
        now = clock.utcnow()
        batch = ImportBatch(source_system=SYSTEM, source_app=_text(req.export.get("app"), 80),
                            source_exported_at=exported, source_sha256=_sha(req.export),
                            report_json=_canon({**report, "dry_run": False}), created_at=now)
        db.add(batch)
        db.flush()
        roaster_ids: dict[str, int] = {}
        for key, r in p.roasters.items():
            if r["id"] is not None:
                roaster_ids[key] = db.scalar(select(Roaster.id).where(Roaster.public_id == r["id"]))
            else:
                created, _ = library.create_roaster(db, RoasterCreate(name=r["name"]), commit_now=False)
                roaster_ids[key] = created.id
        for b in p.beans:
            if b["coffee_id"] is None:
                coffee, _ = library.create_coffee(db, CoffeeCreate(
                    name=b["name"], roaster_id=roaster_ids.get(b.get("roaster_key")),
                    tasting_notes=b["notes"] or None), commit_now=False)
                b["coffee_id"] = coffee.public_id
                p.bean_coffee[b["source_id"]] = coffee.public_id
            _source(db, batch, "bean", b["source_id"], "coffee", b["coffee_id"], b["raw"])
        coffee_rows = {c.public_id: c for c in db.scalars(select(Coffee).where(
            Coffee.public_id.in_([v for v in p.bean_coffee.values() if v])))}
        for br in p.brews:
            coffee = coffee_rows.get(p.bean_coffee.get(br["bean"])) if br["bean"] else None
            g = br["grinder"]
            obs = BrewObservation(
                origin="import", stock_status="historical", import_batch_id=batch.id,
                coffee_id=coffee.id if coffee else None,
                coffee_name=br["coffee_name"] or (coffee.name if coffee else None),
                template_id=br["template_id"], template_name=br["template_name"], method=br["method"],
                dose_mg=br["dose_mg"], ratio_milli=br["ratio_milli"], brew_time_s=br["brew_time_s"],
                grind_clicks=br["grind_clicks"], grinder_id=g.id if g else None, grinder_name=g.name if g else None,
                brewed_at=br["brewed_at"], rating_5=br["rating_5"], tags=json.dumps(br["tags"], ensure_ascii=False),
                note=br["note"], created_at=now, updated_at=now)
            db.add(obs)
            db.flush()
            _source(db, batch, "brew", br["source_id"], "brew_observation", obs.public_id, br["raw"])
        for f in p.favorites:
            fav = db.scalar(select(RecipeFavorite).where(RecipeFavorite.template_id == f["source_id"]))
            if fav is None:
                fav = RecipeFavorite(template_id=f["source_id"], created_at=now)
                db.add(fav)
                db.flush()
            _source(db, batch, "favorite", f["source_id"], "recipe_favorite", fav.public_id, f["raw"])
        db.flush()
        batch_id = batch.public_id
    return {"dry_run": False, "status": "committed", "batch_id": batch_id, **report}


def batches(db: Session) -> list[dict]:
    rows = db.execute(
        select(ImportBatch, func.count(ImportSourceRecord.source_id))
        .outerjoin(ImportSourceRecord, ImportSourceRecord.batch_id == ImportBatch.id)
        .group_by(ImportBatch.id).order_by(ImportBatch.id.desc())
    ).all()
    return [{"id": b.public_id, "source_system": b.source_system, "source_app": b.source_app,
             "source_exported_at": b.source_exported_at, "created_at": b.created_at, "records": n,
             "report": json.loads(b.report_json)} for b, n in rows]
