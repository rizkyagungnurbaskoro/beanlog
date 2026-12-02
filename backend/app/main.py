from typing import Callable, Union

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse

from app.brewing.router import router as brewing_router
from app.core.config import APP_NAME, APP_VERSION
from app.core.errors import register_exception_handlers
from app.db.session import check_database
from app.inventory.router import router as inventory_router
from app.library.router import router as library_router
from app.photos.router import router as photos_router
from app.intelligence.router import router as intelligence_router
from app.sensory.router import router as sensory_router

app = FastAPI(title=APP_NAME, version=APP_VERSION)
register_exception_handlers(app)
app.include_router(library_router)
app.include_router(inventory_router)
app.include_router(photos_router)
app.include_router(brewing_router)
app.include_router(sensory_router)
app.include_router(intelligence_router)


def get_readiness_check() -> Callable[[], bool]:
    """Dependency returning the readiness probe (overridable in tests)."""
    return check_database


@app.get("/health")
def health():
    return {"status": "ok", "service": "beanlog"}


@app.get("/health/ready", response_model=None)
def ready(
    check: Callable[[], bool] = Depends(get_readiness_check),
) -> Union[dict, JSONResponse]:
    """Readiness: database connectivity only (SELECT 1), not migration state."""
    if check():
        return {"status": "ok", "database": "ok"}
    return JSONResponse(
        status_code=503, content={"status": "unavailable", "database": "error"}
    )


@app.get("/api/v1")
def welcome():
    return {"message": "Welcome to BeanLog!"}
