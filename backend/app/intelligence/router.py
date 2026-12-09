"""Read-only HTTP layer for Coffee Intelligence (ADR-9). Every endpoint is a GET."""

from datetime import date
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.identity.deps import WorkspaceDB
from app.intelligence import exploration as exploration_mod
from app.intelligence import lab, overview as overview_mod, spending as spending_mod, stock as stock_mod, suggest, taste
from app.intelligence.facts import load_facts
from app.intelligence.period import make_period
from app.library.schemas import MAX_ID

router = APIRouter(prefix="/api/v1/intelligence", tags=["intelligence"])
DB = WorkspaceDB  # bound to the verified caller's workspace (ADR-10)
From = Annotated[Optional[date], Query(description="First local day, inclusive")]
To = Annotated[Optional[date], Query(description="Last local day, inclusive")]


@router.get("/overview")
def get_overview(db: DB, date_from: From = None, date_to: To = None) -> dict:
    return overview_mod.overview(db, load_facts(db), make_period(date_from, date_to))


@router.get("/taste-dna")
def get_taste_dna(db: DB, date_from: From = None, date_to: To = None) -> dict:
    return taste.taste_dna(load_facts(db), make_period(date_from, date_to))


@router.get("/recommendations")
def get_recommendations(db: DB) -> dict:
    return suggest.recommendations(db, load_facts(db))


@router.get("/brewing")
def get_brewing(db: DB, date_from: From = None, date_to: To = None) -> dict:
    return lab.brewing(db, load_facts(db), make_period(date_from, date_to))


@router.get("/spending")
def get_spending(db: DB, date_from: From = None, date_to: To = None) -> dict:
    return spending_mod.spending(load_facts(db), make_period(date_from, date_to))


@router.get("/inventory")
def get_inventory(db: DB, date_from: From = None, date_to: To = None) -> dict:
    return stock_mod.stock(load_facts(db), make_period(date_from, date_to))


@router.get("/exploration")
def get_exploration(db: DB, date_from: From = None, date_to: To = None) -> dict:
    return exploration_mod.exploration(load_facts(db), make_period(date_from, date_to))


@router.get("/coffees/{coffee_id}")
def get_coffee_insight(db: DB, coffee_id: Annotated[int, Path(ge=1, le=MAX_ID)]) -> dict:
    return overview_mod.coffee_insight(db, load_facts(db), coffee_id)
