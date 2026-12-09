"""Serve the built single-page application from the API process.

Only installed when ``BEANLOG_FRONTEND_DIR`` points at a Vite ``dist`` folder.
Real API and health routes are registered first and always win. The catch-all
below answers unknown API paths and missing static files with a JSON 404 and
returns the application shell only for extension-less client routes.
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, Response

from app.core.errors import NotFoundError

RESERVED_PREFIXES = ("api", "health", "docs", "redoc", "openapi.json")
IMMUTABLE = "public, max-age=31536000, immutable"
REVALIDATE = "no-cache"
SHORT = "public, max-age=3600"


def _file(path: Path, cache: str) -> FileResponse:
    return FileResponse(path, headers={"Cache-Control": cache, "X-Content-Type-Options": "nosniff"})


def install_frontend(app: FastAPI, dist: Path) -> None:
    dist = dist.resolve()
    index = dist / "index.html"
    if not index.is_file():
        raise RuntimeError(f"BEANLOG_FRONTEND_DIR '{dist}' has no index.html")

    @app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def frontend(full_path: str) -> Response:
        first = full_path.split("/", 1)[0]
        if first in RESERVED_PREFIXES:
            raise NotFoundError("Resource")
        if full_path:
            try:
                candidate = (dist / full_path).resolve()
                served = candidate.is_file() and candidate.is_relative_to(dist)
            except (OSError, ValueError):  # e.g. an embedded NUL byte: treat as a miss
                served = False
            if served:
                if full_path == "index.html":
                    return _file(index, REVALIDATE)
                return _file(candidate, IMMUTABLE if first == "assets" else SHORT)
            if first == "assets" or "." in full_path.rsplit("/", 1)[-1]:
                raise NotFoundError("File")
        return _file(index, REVALIDATE)
