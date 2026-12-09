"""Thin HTTP layer for the Brewing Lab; rules live in the service modules."""

from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.brewing import compare, experiments, recommend, service, sessions
from app.brewing.schemas import (
    Category,
    CoffeeBrewing,
    Comparison,
    DoseCorrection,
    EquipmentCreate,
    EquipmentRead,
    EquipmentUpdate,
    ExperimentConclude,
    ExperimentCreate,
    ExperimentRead,
    ExperimentUpdate,
    LabOverview,
    Method,
    PreferredRead,
    PreferredSet,
    Recommendation,
    RecommendationRequest,
    RecipeCreate,
    RecipeDuplicate,
    RecipeRead,
    RecipeSummary,
    RecipeUpdate,
    ReviewIn,
    ReviewRead,
    SessionComplete,
    SessionCreate,
    SessionRead,
    SessionResult,
    SessionUpdate,
    SessionVoid,
    VariantCreate,
    VariantResult,
    VersionCreate,
    VersionRead,
)
from app.identity.deps import WorkspaceDB
from app.inventory.idempotency import idempotency_key
from app.library.schemas import MAX_ID, Page

router = APIRouter(prefix="/api/v1")

DB = WorkspaceDB  # bound to the verified caller's workspace (ADR-10)
Key = Annotated[str, Depends(idempotency_key)]
EntityId = Annotated[int, Path(ge=1, le=MAX_ID)]
OptId = Annotated[Optional[int], Query(ge=1, le=MAX_ID)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=MAX_ID)]
Q = Annotated[Optional[str], Query(max_length=200)]
Archive = Literal["active", "archived", "all"]
CompareIds = Annotated[list[int], Query(min_length=2, max_length=6)]


def _page(items: list, total: int, limit: int, offset: int) -> dict:
    return {"items": items, "total": total, "limit": limit, "offset": offset}


# --- overview ----------------------------------------------------------------


@router.get("/brewing/overview", response_model=LabOverview)
def overview(db: DB) -> LabOverview:
    return compare.lab_overview(db)


@router.get("/coffees/{coffee_id}/brewing", response_model=CoffeeBrewing)
def coffee_brewing(coffee_id: EntityId, db: DB) -> CoffeeBrewing:
    return compare.coffee_brewing(db, coffee_id)


@router.put("/coffees/{coffee_id}/preferred-recipe", response_model=PreferredRead)
def set_preferred(coffee_id: EntityId, data: PreferredSet, db: DB) -> PreferredRead:
    return service.set_preferred(db, coffee_id, data)


@router.delete("/coffees/{coffee_id}/preferred-recipe", status_code=204)
def clear_preferred(coffee_id: EntityId, db: DB) -> Response:
    service.clear_preferred(db, coffee_id)
    return Response(status_code=204)


# --- equipment ---------------------------------------------------------------


@router.get("/equipment", response_model=list[EquipmentRead])
def list_equipment(
    db: DB, category: Optional[Category] = None, status: Archive = "active", q: Q = None
) -> list[EquipmentRead]:
    return service.list_equipment(db, category, status, q)


@router.post("/equipment", response_model=EquipmentRead, status_code=201)
def create_equipment(data: EquipmentCreate, db: DB) -> EquipmentRead:
    return service.create_equipment(db, data)


@router.get("/equipment/{equipment_id}", response_model=EquipmentRead)
def get_equipment(equipment_id: EntityId, db: DB) -> EquipmentRead:
    return service.equipment_read(db, service.get_equipment(db, equipment_id))


@router.patch("/equipment/{equipment_id}", response_model=EquipmentRead)
def update_equipment(equipment_id: EntityId, data: EquipmentUpdate, db: DB) -> EquipmentRead:
    return service.update_equipment(db, equipment_id, data)


@router.post("/equipment/{equipment_id}/archive", response_model=EquipmentRead)
def archive_equipment(equipment_id: EntityId, db: DB) -> EquipmentRead:
    return service.set_equipment_archived(db, equipment_id, True)


@router.post("/equipment/{equipment_id}/restore", response_model=EquipmentRead)
def restore_equipment(equipment_id: EntityId, db: DB) -> EquipmentRead:
    return service.set_equipment_archived(db, equipment_id, False)


@router.delete("/equipment/{equipment_id}", status_code=204)
def delete_equipment(equipment_id: EntityId, db: DB) -> Response:
    service.delete_equipment(db, equipment_id)
    return Response(status_code=204)


# --- recipes -----------------------------------------------------------------


@router.get("/recipes", response_model=Page[RecipeSummary])
def list_recipes(
    db: DB,
    coffee_id: OptId = None,
    include_general: bool = True,
    method: Optional[Method] = None,
    status: Archive = "active",
    q: Q = None,
    sort: Literal["name", "-name", "updated_at", "-updated_at", "created_at", "-created_at"] = "-updated_at",
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict:
    query = service.RecipeQuery(coffee_id, include_general, method, status, q, sort, limit, offset)
    items, total = service.list_recipes(db, query)
    return _page(items, total, limit, offset)


@router.post("/recipes", response_model=RecipeRead, status_code=201)
def create_recipe(data: RecipeCreate, db: DB) -> RecipeRead:
    return service.recipe_read(db, service.create_recipe(db, data))


@router.get("/recipe-versions/compare", response_model=Comparison)
def compare_versions(db: DB, ids: CompareIds) -> Comparison:
    return compare.compare_versions(db, ids)


@router.get("/recipe-versions/{version_id}", response_model=VersionRead)
def get_version(version_id: EntityId, db: DB) -> VersionRead:
    return service.version_read(db, service.get_version(db, version_id))


@router.get("/recipes/{recipe_id}", response_model=RecipeRead)
def get_recipe(recipe_id: EntityId, db: DB) -> RecipeRead:
    return service.recipe_read(db, service.get_recipe(db, recipe_id))


@router.patch("/recipes/{recipe_id}", response_model=RecipeRead)
def update_recipe(recipe_id: EntityId, data: RecipeUpdate, db: DB) -> RecipeRead:
    return service.recipe_read(db, service.update_recipe(db, recipe_id, data))


@router.get("/recipes/{recipe_id}/versions", response_model=list[VersionRead])
def list_versions(recipe_id: EntityId, db: DB) -> list[VersionRead]:
    return service.list_versions(db, recipe_id)


@router.post("/recipes/{recipe_id}/versions", response_model=RecipeRead, status_code=201)
def create_version(recipe_id: EntityId, data: VersionCreate, db: DB) -> RecipeRead:
    service.create_version(db, recipe_id, data)
    return service.recipe_read(db, service.get_recipe(db, recipe_id))


@router.post("/recipes/{recipe_id}/duplicate", response_model=RecipeRead, status_code=201)
def duplicate_recipe(recipe_id: EntityId, data: RecipeDuplicate, db: DB) -> RecipeRead:
    return service.recipe_read(db, service.duplicate_recipe(db, recipe_id, data))


@router.post("/recipes/{recipe_id}/archive", response_model=RecipeRead)
def archive_recipe(recipe_id: EntityId, db: DB) -> RecipeRead:
    return service.recipe_read(db, service.set_recipe_archived(db, recipe_id, True))


@router.post("/recipes/{recipe_id}/restore", response_model=RecipeRead)
def restore_recipe(recipe_id: EntityId, db: DB) -> RecipeRead:
    return service.recipe_read(db, service.set_recipe_archived(db, recipe_id, False))


@router.delete("/recipes/{recipe_id}", status_code=204)
def delete_recipe(recipe_id: EntityId, db: DB) -> Response:
    service.delete_recipe(db, recipe_id)
    return Response(status_code=204)


@router.post("/brew-recommendations", response_model=Recommendation)
def recommend_recipe(data: RecommendationRequest, db: DB) -> Recommendation:
    return recommend.recommend(db, data)


# --- brew sessions -----------------------------------------------------------


@router.get("/brews", response_model=Page[SessionRead])
def list_brews(
    db: DB,
    coffee_id: OptId = None,
    bag_id: OptId = None,
    recipe_id: OptId = None,
    recipe_version_id: OptId = None,
    experiment_id: OptId = None,
    status: Literal["draft", "completed", "voided", "all"] = "completed",
    reviewed: Optional[bool] = None,
    q: Q = None,
    sort: Literal["brewed_at", "-brewed_at", "enjoyment", "-enjoyment"] = "-brewed_at",
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict:
    query = sessions.SessionQuery(
        coffee_id, bag_id, recipe_id, recipe_version_id, experiment_id, status, reviewed, q, sort, limit, offset
    )
    items, total = sessions.list_sessions(db, query)
    return _page(items, total, limit, offset)


@router.post("/brews", response_model=SessionRead, status_code=201)
def create_brew(data: SessionCreate, db: DB, key: Key) -> Response:
    return sessions.create_session(db, key, data)


@router.get("/brews/compare", response_model=Comparison)
def compare_brews(db: DB, ids: CompareIds) -> Comparison:
    return compare.compare_sessions(db, ids)


@router.get("/brews/{session_id}", response_model=SessionRead)
def get_brew(session_id: EntityId, db: DB) -> SessionRead:
    return sessions.session_read(db, sessions.get_session(db, session_id))


@router.patch("/brews/{session_id}", response_model=SessionRead)
def update_brew(session_id: EntityId, data: SessionUpdate, db: DB) -> SessionRead:
    return sessions.update_session(db, session_id, data)


@router.delete("/brews/{session_id}", status_code=204)
def delete_brew(session_id: EntityId, db: DB) -> Response:
    sessions.delete_session(db, session_id)
    return Response(status_code=204)


@router.post("/brews/{session_id}/complete", response_model=SessionResult)
def complete_brew(session_id: EntityId, data: SessionComplete, db: DB, key: Key) -> Response:
    return sessions.complete_session(db, key, session_id, data)


@router.post("/brews/{session_id}/correct-dose", response_model=SessionResult)
def correct_brew_dose(session_id: EntityId, data: DoseCorrection, db: DB, key: Key) -> Response:
    return sessions.correct_dose(db, key, session_id, data)


@router.post("/brews/{session_id}/void", response_model=SessionResult)
def void_brew(session_id: EntityId, db: DB, key: Key, data: Optional[SessionVoid] = None) -> Response:
    return sessions.void_session(db, key, session_id, data or SessionVoid())


@router.put("/brews/{session_id}/review", response_model=ReviewRead)
def put_review(session_id: EntityId, data: ReviewIn, db: DB) -> ReviewRead:
    return sessions.put_review(db, session_id, data)


@router.delete("/brews/{session_id}/review", status_code=204)
def delete_review(session_id: EntityId, db: DB) -> Response:
    sessions.delete_review(db, session_id)
    return Response(status_code=204)


# --- experiments -------------------------------------------------------------


@router.get("/experiments", response_model=Page[ExperimentRead])
def list_experiments(
    db: DB,
    coffee_id: OptId = None,
    status: Literal["active", "concluded", "all"] = "all",
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict:
    items, total = experiments.list_experiments(db, coffee_id, status, limit, offset)
    return _page(items, total, limit, offset)


@router.post("/experiments", response_model=ExperimentRead, status_code=201)
def create_experiment(data: ExperimentCreate, db: DB) -> ExperimentRead:
    return experiments.experiment_read(db, experiments.create_experiment(db, data), detail=True)


@router.get("/experiments/{experiment_id}", response_model=ExperimentRead)
def get_experiment(experiment_id: EntityId, db: DB) -> ExperimentRead:
    return experiments.experiment_read(db, experiments.get_experiment(db, experiment_id), detail=True)


@router.patch("/experiments/{experiment_id}", response_model=ExperimentRead)
def update_experiment(experiment_id: EntityId, data: ExperimentUpdate, db: DB) -> ExperimentRead:
    exp = experiments.update_experiment(db, experiment_id, data)
    return experiments.experiment_read(db, exp, detail=True)


@router.post("/experiments/{experiment_id}/variants", response_model=VariantResult, status_code=201)
def add_variant(experiment_id: EntityId, data: VariantCreate, db: DB) -> VariantResult:
    return experiments.add_variant(db, experiment_id, data)


@router.get("/experiments/{experiment_id}/suggestions", response_model=Recommendation)
def experiment_suggestions(experiment_id: EntityId, db: DB) -> Recommendation:
    exp = experiments.get_experiment(db, experiment_id)
    base = service.get_version(db, exp.baseline_version_id)
    recipe = service.get_recipe(db, base.recipe_id)
    rec = recommend.recommend(
        db,
        RecommendationRequest(
            coffee_id=exp.coffee_id, method=recipe.method, objective=exp.objective,
            objective_text=exp.objective_text,
        ),
    )
    # Suggestions are relative to the experiment's baseline, not a fresh template.
    rec.suggestions = recommend.suggestions_for(exp.objective, base.dose_mg, base.water_mg, base.water_temp_c)
    return rec


@router.post("/experiments/{experiment_id}/conclude", response_model=ExperimentRead)
def conclude_experiment(experiment_id: EntityId, data: ExperimentConclude, db: DB) -> ExperimentRead:
    return experiments.experiment_read(db, experiments.conclude(db, experiment_id, data), detail=True)


@router.post("/experiments/{experiment_id}/reopen", response_model=ExperimentRead)
def reopen_experiment(experiment_id: EntityId, db: DB) -> ExperimentRead:
    return experiments.experiment_read(db, experiments.reopen(db, experiment_id), detail=True)


@router.delete("/experiments/{experiment_id}", status_code=204)
def delete_experiment(experiment_id: EntityId, db: DB) -> Response:
    experiments.delete_experiment(db, experiment_id)
    return Response(status_code=204)
