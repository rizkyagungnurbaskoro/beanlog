import os
from pathlib import Path
from typing import Callable, Union

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.account.router import router as account_router
from app.brewing.router import router as brewing_router
from app.core.config import APP_NAME, APP_VERSION, get_settings
from app.core.frontend import install_frontend
from app.core.errors import register_exception_handlers
from app.core.http import ApiSecurityMiddleware
from app.core.text_guard import UnstorableTextMiddleware
from app.feedback.router import router as feedback_router
from app.identity.router import router as identity_router
from app.db.session import check_database
from app.inventory.router import router as inventory_router
from app.library.router import router as library_router
from app.ops.readiness import check_ready
from app.photos.router import router as photos_router
from app.intelligence.router import router as intelligence_router
from app.sensory.router import router as sensory_router
from app.sync.limits import BodyLimitMiddleware
from app.sync.router import router as sync_router

app = FastAPI(title=APP_NAME, version=APP_VERSION)
register_exception_handlers(app)
app.add_middleware(UnstorableTextMiddleware)  # innermost: after CSRF and body limits
app.add_middleware(BodyLimitMiddleware)
app.add_middleware(ApiSecurityMiddleware)
app.include_router(identity_router)
app.include_router(account_router)
app.include_router(library_router)
app.include_router(inventory_router)
app.include_router(photos_router)
app.include_router(brewing_router)
app.include_router(sensory_router)
app.include_router(intelligence_router)
app.include_router(sync_router)
app.include_router(feedback_router)


def get_readiness_check() -> Callable[[], bool]:
    """Dependency returning the readiness probe (overridable in tests).

    Production readiness is schema-aware; other environments only check that
    the database answers."""
    try:
        production = get_settings().env == "production"
    except ValidationError:
        production = False  # check_database reports the invalid settings as unavailable
    return check_ready if production else check_database


@app.get("/health")
def health():
    return {"status": "ok", "service": "beanlog"}


@app.get("/health/ready", response_model=None)
def ready(
    check: Callable[[], bool] = Depends(get_readiness_check),
) -> Union[dict, JSONResponse]:
    """Readiness: database connectivity; in production also the Alembic revision."""
    if check():
        return {"status": "ok", "database": "ok"}
    return JSONResponse(
        status_code=503, content={"status": "unavailable", "database": "error"}
    )


@app.get("/api/v1")
def welcome():
    return {"message": "Welcome to BeanLog!"}


# Production image only: serve the built SPA after every API route is registered.
_frontend_dir = os.environ.get("BEANLOG_FRONTEND_DIR")
if _frontend_dir:
    install_frontend(app, Path(_frontend_dir))
