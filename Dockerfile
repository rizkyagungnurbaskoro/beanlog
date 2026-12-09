# syntax=docker/dockerfile:1
# BeanLog production image: React assets built once, served by the FastAPI
# process (one container, one process). The build context is filtered by the
# allowlist in .dockerignore; no database, photograph or credential can enter.

FROM node:24-alpine AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    BEANLOG_ENV=production \
    BEANLOG_DATA_DIR=/data \
    BEANLOG_FRONTEND_DIR=/app/frontend
# tzdata: BEANLOG_TIMEZONE needs OS zone data. /data is created owned by the
# runtime user so a new, empty named volume inherits that ownership on first
# mount. There is deliberately no VOLUME instruction: Atlas must own the volume.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 beanlog \
    && useradd --system --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin beanlog \
    && mkdir /data \
    && chown 10001:10001 /data \
    && chmod 0750 /data
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt && pip check
COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/app ./app
COPY --from=frontend /build/dist ./frontend
COPY deploy/entrypoint.sh /usr/local/bin/beanlog-entrypoint
RUN chmod 0755 /usr/local/bin/beanlog-entrypoint
USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["/usr/local/bin/beanlog-entrypoint"]
