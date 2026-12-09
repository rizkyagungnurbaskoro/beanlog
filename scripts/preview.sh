#!/usr/bin/env bash
# BeanLog local product preview — isolated demo database, localhost only.
#
#   scripts/preview.sh setup    create backend/preview-data, migrate it, load demo data
#   scripts/preview.sh start    start backend (127.0.0.1:8000) and the built frontend (127.0.0.1:5173)
#   scripts/preview.sh status   show whether both are running and healthy
#   scripts/preview.sh stop     stop only the processes this script started
#   scripts/preview.sh reset    stop, delete preview DB + photos, then run setup again
#
# Data: BEANLOG_PREVIEW_DIR (default backend/preview-data) selects another isolated preview.
# PostgreSQL (Phase 7B): BEANLOG_PREVIEW_DATABASE=postgresql uses a disposable database
# beanlog_preview_<dir name> on the cluster from `eval "$(scripts/pg-dev.sh env)"`
# (BEANLOG_TEST_PG_ADMIN_URL); the app connects as the runtime role. Photos stay in the dir.
# Ports: BEANLOG_PREVIEW_API_PORT (default 8000) and BEANLOG_PREVIEW_WEB_PORT (default 5173),
# e.g. BEANLOG_PREVIEW_API_PORT=8001 BEANLOG_PREVIEW_WEB_PORT=5174 scripts/preview.sh start
#
# Never touches backend/data (the personal database). Migrations run explicitly here,
# never at application startup.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
PREVIEW_DIR="${BEANLOG_PREVIEW_DIR:-$BACKEND/preview-data}"  # override for a second, isolated preview
RUN_DIR="$PREVIEW_DIR/run"
PY="$BACKEND/.venv/bin/python"
API_PORT="${BEANLOG_PREVIEW_API_PORT:-8000}"
WEB_PORT="${BEANLOG_PREVIEW_WEB_PORT:-5173}"

export BEANLOG_ENV=development
export BEANLOG_DATA_DIR="$PREVIEW_DIR"
DB_KIND="${BEANLOG_PREVIEW_DATABASE:-sqlite}"
if [[ "$DB_KIND" == postgresql ]]; then
  [[ -n "${BEANLOG_TEST_PG_ADMIN_URL:-}" ]] || { echo 'set BEANLOG_TEST_PG_ADMIN_URL: eval "$(scripts/pg-dev.sh env)"' >&2; exit 1; }
  PG_DB="beanlog_preview_$(basename "$PREVIEW_DIR" | tr 'A-Z' 'a-z' | tr -c 'a-z0-9_\n' '_' | cut -c1-40)"
  eval "$(cd "$BACKEND" && "$PY" -m app.devtools.pgdev env "$PG_DB")"  # role URLs, never printed
elif [[ "$DB_KIND" == sqlite ]]; then
  export BEANLOG_DATABASE_URL="sqlite:///$PREVIEW_DIR/beanlog.db"
else
  echo "BEANLOG_PREVIEW_DATABASE must be sqlite or postgresql" >&2; exit 1
fi
if [[ -z "${BEANLOG_TIMEZONE:-}" ]]; then
  tz="$(readlink /etc/localtime 2>/dev/null | sed 's#.*/zoneinfo/##' || true)"
  export BEANLOG_TIMEZONE="${tz:-UTC}"
fi

backend_pid="$RUN_DIR/backend.pid"
frontend_pid="$RUN_DIR/frontend.pid"

running() { [[ -f "$1" ]] && kill -0 "$(cat "$1")" 2>/dev/null; }
port_busy() { lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }

wait_for() { # url, label
  for _ in $(seq 1 40); do
    if curl -fsS -o /dev/null "$1" 2>/dev/null; then echo "  $2 ready: $1"; return 0; fi
    sleep 0.5
  done
  echo "  $2 did not become ready; see $RUN_DIR/*.log" >&2
  return 1
}

setup() {
  mkdir -p "$PREVIEW_DIR"
  cd "$BACKEND"
  "$PY" -m app.devtools.preview init
  if [[ "$DB_KIND" == postgresql ]]; then
    "$PY" -m app.devtools.pgdev create "$PG_DB"   # new, empty, migrated by the owner role
  else
    "$PY" -m alembic upgrade head
  fi
  "$PY" -m app.devtools.preview seed
}

start() {
  [[ -f "$PREVIEW_DIR/.beanlog-preview" ]] || setup
  mkdir -p "$RUN_DIR"
  if running "$backend_pid"; then echo "backend already running (pid $(cat "$backend_pid"))"
  elif port_busy "$API_PORT"; then echo "port $API_PORT is in use by another process; not starting the backend (set BEANLOG_PREVIEW_API_PORT)" >&2; exit 1
  else
    (cd "$BACKEND"; nohup "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$API_PORT" >"$RUN_DIR/backend.log" 2>&1 & echo $! >"$backend_pid")
  fi
  if running "$frontend_pid"; then echo "frontend already running (pid $(cat "$frontend_pid"))"
  elif port_busy "$WEB_PORT"; then echo "port $WEB_PORT is in use by another process; not starting the frontend (set BEANLOG_PREVIEW_WEB_PORT)" >&2; exit 1
  else
    # A production build served by `vite preview` (no dev-server lock, no HMR); /api is proxied.
    # Each preview builds into its own run directory, so a second preview never replaces
    # the files another running preview serves (frontend/dist is left alone).
    (cd "$FRONTEND" && VITE_BEANLOG_PREVIEW=1 ./node_modules/.bin/vite build --logLevel warn --outDir "$RUN_DIR/dist" --emptyOutDir >"$RUN_DIR/frontend-build.log" 2>&1)
    (cd "$FRONTEND"; BEANLOG_API_ORIGIN="http://127.0.0.1:$API_PORT" nohup ./node_modules/.bin/vite preview --host 127.0.0.1 --port "$WEB_PORT" --strictPort --outDir "$RUN_DIR/dist" --bypass-lock >"$RUN_DIR/frontend.log" 2>&1 & echo $! >"$frontend_pid")
  fi
  wait_for "http://127.0.0.1:$API_PORT/health/ready" "backend"
  wait_for "http://127.0.0.1:$WEB_PORT/api/v1/auth/config" "frontend (with API proxy)"
  echo
  echo "BeanLog preview: http://127.0.0.1:$WEB_PORT   (API docs: http://127.0.0.1:$API_PORT/docs)"
  echo "Sign in with the synthetic account in $PREVIEW_DIR/preview-account.txt"
}

stop_one() { # pidfile, label
  if running "$1"; then
    local pid; pid="$(cat "$1")"
    kill "$pid"
    for _ in $(seq 1 50); do kill -0 "$pid" 2>/dev/null || break; sleep 0.1; done  # wait until the port is free
    echo "stopped $2 (pid $pid)"
  else
    echo "$2 not running"
  fi
  rm -f "$1"
}

stop() {
  stop_one "$frontend_pid" frontend
  stop_one "$backend_pid" backend
}

status() {
  running "$backend_pid" && echo "backend: running (pid $(cat "$backend_pid"))" || echo "backend: stopped"
  running "$frontend_pid" && echo "frontend: running (pid $(cat "$frontend_pid"))" || echo "frontend: stopped"
  curl -fsS "http://127.0.0.1:$API_PORT/health/ready" 2>/dev/null && echo || true
}

reset() {
  stop
  if [[ -f "$PREVIEW_DIR/.beanlog-preview" ]]; then (cd "$BACKEND" && "$PY" -m app.devtools.preview reset); fi
  if [[ "$DB_KIND" == postgresql ]]; then (cd "$BACKEND" && "$PY" -m app.devtools.pgdev drop "$PG_DB"); fi
  setup
}

case "${1:-}" in
  setup) setup ;;
  start) start ;;
  stop) stop ;;
  status) status ;;
  reset) reset ;;
  *) sed -n '2,15p' "$0"; exit 1 ;;
esac
