import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable, Optional, Union

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.account.router import router as account_router
from app.assistant.router import router as assistant_router
from app.brewing.router import router as brewing_router
from app.core.config import APP_NAME, APP_VERSION, Settings, get_settings
from app.core.hardening import SecurityHeadersMiddleware, scrub_privileged_environment, startup_problems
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
logger = logging.getLogger(__name__)


def get_readiness_check() -> Callable[[], bool]:
    """Dependency returning the readiness probe (overridable in tests).

    Production readiness is schema-aware; other environments only check that
    the database answers."""
    try:
        production = get_settings().env == "production"
    except ValidationError:
        production = False  # check_database reports the invalid settings as unavailable
    return check_ready if production else check_database


def _settings_or_none() -> Optional[Settings]:
    try:
        return Settings()  # not cached: importing the application must leave no state behind
    except ValidationError:
        return None  # check_database reports invalid settings as unavailable


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = _settings_or_none()
    if settings is not None and settings.env == "production":
        for warning in startup_problems(settings).warnings + startup_problems(settings).errors:
            logger.warning("production configuration: %s", warning)
        removed = scrub_privileged_environment()
        if removed:
            logger.info("serving process dropped %d privileged environment variable(s)", len(removed))
        get_settings.cache_clear()  # nothing cached may keep a scrubbed value
    yield


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    """The application. In production the interactive docs and the OpenAPI schema are not served."""
    settings = settings if settings is not None else _settings_or_none()
    production = settings is not None and settings.env == "production"
    application = FastAPI(
        title=APP_NAME, version=APP_VERSION, lifespan=lifespan,
        docs_url=None if production else "/docs", redoc_url=None if production else "/redoc",
        openapi_url=None if production else "/openapi.json",
    )
    register_exception_handlers(application)
    application.add_middleware(UnstorableTextMiddleware)  # innermost: after CSRF and body limits
    application.add_middleware(BodyLimitMiddleware)
    application.add_middleware(ApiSecurityMiddleware)
    application.add_middleware(SecurityHeadersMiddleware, hsts=bool(settings and settings.public_https))  # outermost
    for router in (
        identity_router, account_router, library_router, inventory_router, photos_router, brewing_router,
        sensory_router, intelligence_router, assistant_router, sync_router, feedback_router,
    ):
        application.include_router(router)

    @application.get("/health")
    def health():
        return {"status": "ok", "service": "beanlog"}

    @application.get("/health/ready", response_model=None)
    def ready(
        check: Callable[[], bool] = Depends(get_readiness_check),
    ) -> Union[dict, JSONResponse]:
        """Readiness: database connectivity; in production also the Alembic revision."""
        if check():
            return {"status": "ok", "database": "ok"}
        return JSONResponse(
            status_code=503, content={"status": "unavailable", "database": "error"}
        )

    @application.get("/api/v1")
    def welcome():
        return {"message": "Welcome to BeanLog!"}

    return application


app = create_app()


# Production image only: serve the built SPA after every API route is registered.
_frontend_dir = os.environ.get("BEANLOG_FRONTEND_DIR")
if _frontend_dir:
    install_frontend(app, Path(_frontend_dir))
