"""Read sync entities by public id and render them in the v1 contract.

Every read goes through the workspace-bound session (ORM criteria + SQL guard), so a
public id of another workspace is simply not found. References are rendered as public
ids, resolved in bulk per page (no per-row queries).
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any, Iterable, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.brewing.models import BrewReview, BrewSession, CoffeePreferredRecipe, Equipment, Recipe, RecipeStep, RecipeVersion
from app.inventory.models import CoffeeBag, InventoryEvent
from app.library.models import Coffee, CoffeeTastingNote, Roaster
from app.photos.models import CoffeePhoto
from app.sync import templates
from app.sync.models import BrewObservation, BrewTemplateRun, ImportBatch, ImportSourceRecord, RecipeFavorite, SyncChange

MODELS: dict[str, Any] = {
    "roaster": Roaster, "coffee": Coffee, "bag": CoffeeBag, "equipment": Equipment, "recipe": Recipe,
    "recipe_version": RecipeVersion, "brew": BrewSession, "brew_observation": BrewObservation,
    "recipe_favorite": RecipeFavorite,
}


def public_ids(db: Session, model: Any, ids: Iterable[Optional[int]]) -> dict[int, str]:
    wanted = sorted({i for i in ids if i is not None})
    if not wanted:
        return {}
    return dict(db.execute(select(model.id, model.public_id).where(model.id.in_(wanted))).all())


def internal_id(db: Session, model: Any, public_id: str) -> Optional[int]:
    return db.scalar(select(model.id).where(model.public_id == public_id))


def revs(db: Session, etype: str, ids: Iterable[str]) -> dict[str, int]:
    wanted = list(set(ids))
    if not wanted:
        return {}
    return dict(db.execute(
        select(SyncChange.entity_public_id, SyncChange.rev)
        .where(SyncChange.entity_type == etype, SyncChange.entity_public_id.in_(wanted))
    ).all())


def _run(r: Optional[BrewTemplateRun]) -> Optional[dict]:
    if r is None:
        return None
    return {
        "template_id": r.template_id, "template_known": templates.known(r.template_id),
        "engine_version": r.engine_version, "inputs": json.loads(r.inputs_json),
        "calculated": json.loads(r.calculated_json) if r.calculated_json else None,
    }


def render(db: Session, etype: str, rows: list[Any], rev_of: dict[str, int]) -> dict[str, dict]:
    """``{public_id: data}`` for ORM rows of one entity type."""
    if not rows:
        return {}
    return _RENDER[etype](db, rows, rev_of)


def load(db: Session, etype: str, ids: Iterable[str], rev_of: Optional[dict[str, int]] = None) -> dict[str, dict]:
    wanted = list(set(ids))
    if not wanted:
        return {}
    model = MODELS[etype]
    rows = list(db.scalars(select(model).where(model.public_id.in_(wanted))))
    return render(db, etype, rows, rev_of if rev_of is not None else revs(db, etype, wanted))


def _roasters(db, rows, rev_of):
    return {r.public_id: dict(
        id=r.public_id, rev=rev_of.get(r.public_id, 0), name=r.name, country=r.country, city=r.city,
        website=r.website, notes=r.notes, is_favorite=bool(r.is_favorite), archived_at=r.archived_at,
        updated_at=r.updated_at) for r in rows}


def _coffees(db, rows, rev_of):
    ids = [c.id for c in rows]
    roaster = public_ids(db, Roaster, (c.roaster_id for c in rows))
    notes: dict[int, list[str]] = defaultdict(list)
    for coffee_id, note in db.execute(
        select(CoffeeTastingNote.coffee_id, CoffeeTastingNote.note).where(CoffeeTastingNote.coffee_id.in_(ids))
        .order_by(CoffeeTastingNote.coffee_id, CoffeeTastingNote.position)
    ):
        notes[coffee_id].append(note)
    prefs = {p.coffee_id: p for p in db.scalars(select(CoffeePreferredRecipe).where(CoffeePreferredRecipe.coffee_id.in_(ids)))}
    recipe = public_ids(db, Recipe, (p.recipe_id for p in prefs.values()))
    version = public_ids(db, RecipeVersion, (p.recipe_version_id for p in prefs.values()))
    photos: dict[int, list[dict]] = defaultdict(list)
    for p in db.scalars(select(CoffeePhoto).where(CoffeePhoto.coffee_id.in_(ids)).order_by(CoffeePhoto.coffee_id, CoffeePhoto.position)):
        photos[p.coffee_id].append(dict(
            id=p.public_id, kind=p.kind, is_primary=bool(p.is_primary), position=p.position,
            content_type=p.content_type, width=p.width, height=p.height, sha256=p.sha256,
            file_url=f"/api/v1/sync/photos/{p.public_id}/file"))
    out = {}
    for c in rows:
        pref = prefs.get(c.id)
        out[c.public_id] = dict(
            id=c.public_id, rev=rev_of.get(c.public_id, 0), roaster_id=roaster.get(c.roaster_id), name=c.name,
            country=c.country, region=c.region, farm=c.farm, producer=c.producer, variety=c.variety,
            process=c.process, roast_level=c.roast_level, is_blend=bool(c.is_blend), personal_notes=c.personal_notes,
            enjoyment_rating=c.enjoyment_rating, repurchase=c.repurchase, is_favorite=bool(c.is_favorite),
            default_rest_days=c.default_rest_days, tasting_notes=notes.get(c.id, []),
            preferred_recipe=None if pref is None else dict(
                recipe_id=recipe[pref.recipe_id], recipe_version_id=version.get(pref.recipe_version_id)),
            photos=photos.get(c.id, []), archived_at=c.archived_at, updated_at=c.updated_at)
    return out


def remaining_by_bag(db: Session, bag_ids: list[int]) -> dict[int, int]:
    if not bag_ids:
        return {}
    return {b: int(v) for b, v in db.execute(
        select(InventoryEvent.bag_id, func.coalesce(func.sum(InventoryEvent.delta_mg), 0))
        .where(InventoryEvent.bag_id.in_(bag_ids)).group_by(InventoryEvent.bag_id)
    )}


def _bags(db, rows, rev_of):
    coffee = public_ids(db, Coffee, (b.coffee_id for b in rows))
    left = remaining_by_bag(db, [b.id for b in rows])
    return {b.public_id: dict(
        id=b.public_id, rev=rev_of.get(b.public_id, 0), coffee_id=coffee[b.coffee_id],
        status="cancelled" if b.cancelled_at else ("finished" if b.finished_at else "active"),
        purchased_weight_mg=b.purchased_weight_mg, remaining_mg=left.get(b.id, 0), purchased_on=b.purchased_on,
        roast_date=b.roast_date, opened_on=b.opened_on, rest_days=b.rest_days, price_minor=b.price_minor,
        currency=b.currency, notes=b.notes, finished_at=b.finished_at, cancelled_at=b.cancelled_at,
        updated_at=b.updated_at) for b in rows}


def _equipment(db, rows, rev_of):
    return {e.public_id: dict(
        id=e.public_id, rev=rev_of.get(e.public_id, 0), category=e.category, name=e.name, brand=e.brand,
        model=e.model, setting_convention=e.setting_convention, notes=e.notes, archived_at=e.archived_at,
        updated_at=e.updated_at) for e in rows}


def _recipes(db, rows, rev_of):
    ids = [r.id for r in rows]
    coffee = public_ids(db, Coffee, (r.coffee_id for r in rows))
    parent = public_ids(db, Recipe, (r.parent_recipe_id for r in rows))
    latest = dict(db.execute(
        select(RecipeVersion.recipe_id, func.max(RecipeVersion.version_number))
        .where(RecipeVersion.recipe_id.in_(ids)).group_by(RecipeVersion.recipe_id)).all())
    current: dict[int, str] = {}
    for rid, pid, number in db.execute(
        select(RecipeVersion.recipe_id, RecipeVersion.public_id, RecipeVersion.version_number)
        .where(RecipeVersion.recipe_id.in_(ids))
    ):
        if latest.get(rid) == number:
            current[rid] = pid
    return {r.public_id: dict(
        id=r.public_id, rev=rev_of.get(r.public_id, 0), name=r.name, method=r.method,
        coffee_id=coffee.get(r.coffee_id), origin=r.origin, parent_recipe_id=parent.get(r.parent_recipe_id),
        description=r.description, current_version_id=current.get(r.id), archived_at=r.archived_at,
        updated_at=r.updated_at) for r in rows}


def _versions(db, rows, rev_of):
    ids = [v.id for v in rows]
    recipe = public_ids(db, Recipe, (v.recipe_id for v in rows))
    equipment = public_ids(db, Equipment, [x for v in rows for x in (v.brewer_id, v.grinder_id, v.filter_id)])
    steps: dict[int, list[dict]] = defaultdict(list)
    for s in db.scalars(select(RecipeStep).where(RecipeStep.recipe_version_id.in_(ids))
                        .order_by(RecipeStep.recipe_version_id, RecipeStep.position)):
        steps[s.recipe_version_id].append(dict(position=s.position, kind=s.kind, start_s=s.start_s,
                                               water_target_mg=s.water_target_mg, instruction=s.instruction))
    return {v.public_id: dict(
        id=v.public_id, rev=rev_of.get(v.public_id, 0), recipe_id=recipe[v.recipe_id], version_number=v.version_number,
        dose_mg=v.dose_mg, water_mg=v.water_mg, water_temp_c=v.water_temp_c, grind_setting=v.grind_setting,
        target_time_s=v.target_time_s, brewer_id=equipment.get(v.brewer_id), brewer_name=v.brewer_name,
        grinder_id=equipment.get(v.grinder_id), grinder_name=v.grinder_name, filter_id=equipment.get(v.filter_id),
        filter_name=v.filter_name, water_note=v.water_note, notes=v.notes, change_note=v.change_note,
        steps=steps.get(v.id, []), created_at=v.created_at) for v in rows}


def _brews(db, rows, rev_of):
    ids = [s.id for s in rows]
    coffee = public_ids(db, Coffee, (s.coffee_id for s in rows))
    bag = public_ids(db, CoffeeBag, (s.bag_id for s in rows))
    version = public_ids(db, RecipeVersion, (s.recipe_version_id for s in rows))
    equipment = public_ids(db, Equipment, [x for s in rows for x in (s.brewer_id, s.grinder_id)])
    reviews = {r.session_id: r for r in db.scalars(select(BrewReview).where(BrewReview.session_id.in_(ids)))}
    runs = {r.session_id: r for r in db.scalars(select(BrewTemplateRun).where(BrewTemplateRun.session_id.in_(ids)))}
    out = {}
    for s in rows:
        r = reviews.get(s.id)
        out[s.public_id] = dict(
            id=s.public_id, rev=rev_of.get(s.public_id, 0), status=s.status, coffee_id=coffee[s.coffee_id],
            bag_id=bag[s.bag_id], recipe_version_id=version.get(s.recipe_version_id), method=s.method,
            dose_mg=s.dose_mg, water_mg=s.water_mg, water_temp_c=s.water_temp_c, grind_setting=s.grind_setting,
            brew_time_s=s.brew_time_s, brewer_id=equipment.get(s.brewer_id), brewer_name=s.brewer_name,
            grinder_id=equipment.get(s.grinder_id), grinder_name=s.grinder_name, observations=s.observations,
            brewed_at=s.brewed_at, completed_at=s.completed_at, voided_at=s.voided_at, void_reason=s.void_reason,
            review=None if r is None else dict(
                enjoyment=r.enjoyment, rating_5=r.rating_5, observed_notes=json.loads(r.observed_notes), notes=r.notes),
            template_run=_run(runs.get(s.id)), updated_at=s.updated_at)
    return out


def sources(db: Session, etype: str, ids: list[str]) -> dict[str, dict]:
    """Import provenance per entity public id."""
    if not ids:
        return {}
    rows = db.execute(
        select(ImportSourceRecord, ImportBatch.public_id)
        .join(ImportBatch, ImportBatch.id == ImportSourceRecord.batch_id)
        .where(ImportSourceRecord.entity_type == etype, ImportSourceRecord.entity_public_id.in_(ids))
    ).all()
    return {rec.entity_public_id: dict(system=rec.source_system, kind=rec.source_kind, source_id=rec.source_id,
                                       batch_id=batch) for rec, batch in rows}


def _observations(db, rows, rev_of):
    ids = [o.id for o in rows]
    coffee = public_ids(db, Coffee, (o.coffee_id for o in rows))
    bag = public_ids(db, CoffeeBag, (o.bag_id for o in rows))
    version = public_ids(db, RecipeVersion, (o.recipe_version_id for o in rows))
    grinder = public_ids(db, Equipment, (o.grinder_id for o in rows))
    resolved = public_ids(db, BrewSession, (o.resolved_session_id for o in rows))
    runs = {r.observation_id: r for r in db.scalars(select(BrewTemplateRun).where(BrewTemplateRun.observation_id.in_(ids)))}
    src = sources(db, "brew_observation", [o.public_id for o in rows])
    return {o.public_id: dict(
        id=o.public_id, rev=rev_of.get(o.public_id, 0), origin=o.origin, stock_status=o.stock_status,
        coffee_id=coffee.get(o.coffee_id), coffee_name=o.coffee_name, bag_id=bag.get(o.bag_id),
        recipe_version_id=version.get(o.recipe_version_id), template_id=o.template_id, template_name=o.template_name,
        template_known=None if o.template_id is None else templates.known(o.template_id), method=o.method,
        dose_mg=o.dose_mg, water_mg=o.water_mg, ratio_milli=o.ratio_milli, water_temp_c=o.water_temp_c,
        brew_time_s=o.brew_time_s, grind_clicks=o.grind_clicks, grind_setting=o.grind_setting,
        grinder_id=grinder.get(o.grinder_id), grinder_name=o.grinder_name, brewed_at=o.brewed_at,
        rating_5=o.rating_5, enjoyment=o.enjoyment, tags=json.loads(o.tags), note=o.note,
        stock_conflict=o.stock_conflict, resolved_brew_id=resolved.get(o.resolved_session_id),
        resolution_reason=o.resolution_reason, resolved_at=o.resolved_at, source=src.get(o.public_id),
        template_run=_run(runs.get(o.id)), updated_at=o.updated_at) for o in rows}


def _favorites(db, rows, rev_of):
    recipe = public_ids(db, Recipe, (f.recipe_id for f in rows))
    return {f.public_id: dict(id=f.public_id, rev=rev_of.get(f.public_id, 0), template_id=f.template_id,
                              recipe_id=recipe.get(f.recipe_id)) for f in rows}


_RENDER = {
    "roaster": _roasters, "coffee": _coffees, "bag": _bags, "equipment": _equipment, "recipe": _recipes,
    "recipe_version": _versions, "brew": _brews, "brew_observation": _observations, "recipe_favorite": _favorites,
}
