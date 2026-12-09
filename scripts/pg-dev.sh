#!/usr/bin/env bash
# BeanLog disposable PostgreSQL for development and tests (Phase 7B).
#
#   scripts/pg-dev.sh up [15|18|19]     start beanlog-pg7b-<major> and a loopback tunnel
#   scripts/pg-dev.sh env [major]       print the export line for the test suite
#   scripts/pg-dev.sh status            list this script's containers and tunnels
#   scripts/pg-dev.sh down [major]      stop the tunnel and remove that container only
#
# Safety (mirrors Atlas's disposable-daemon guard, docs/testing-integration.md):
# * The Docker daemon is ALWAYS the Colima "atlas-test" VM socket, given with --host;
#   DOCKER_HOST and Docker contexts are ignored. The daemon must carry the label
#   atlas.test.disposable=true and must not be Docker Desktop, or the script refuses.
# * The VM has no host mounts and no port forwarding. PostgreSQL publishes only on the
#   VM's loopback; an SSH tunnel (Lima's own key) forwards it to 127.0.0.1 on this Mac.
#   Nothing listens on another interface.
# * Data lives on tmpfs inside the container: removing the container destroys it.
#   It never holds personal data: tests and previews use synthetic data only.
# * Only resources named beanlog-pg7b-* are created or removed. No prune, no cleanup
#   of anything else.
# The superuser password is random per start, kept in ~/.beanlog-pgdev (mode 700).
set -euo pipefail

PROFILE="atlas-test"
SOCK="unix://$HOME/.colima/$PROFILE/docker.sock"
SSH_CFG="$HOME/.colima/_lima/colima-$PROFILE/ssh.config"
SSH_HOST="lima-colima-$PROFILE"
STATE="${BEANLOG_PGDEV_DIR:-$HOME/.beanlog-pgdev}"
MAJOR="${2:-18}"

case "$MAJOR" in 15|16|17|18|19) ;; *) echo "pg-dev: unsupported major '$MAJOR'" >&2; exit 2;; esac
NAME="beanlog-pg7b-$MAJOR"
PORT="554$MAJOR"            # 55415, 55418, ... on both the VM loopback and the Mac loopback
IMAGE="postgres:$MAJOR-alpine"

d() { docker --host "$SOCK" "$@"; }

guard() {
  local info
  info="$(d info --format '{{.Name}}|{{.OperatingSystem}}|{{json .Labels}}' 2>/dev/null)" || {
    echo "pg-dev: refusing: the $PROFILE daemon is not reachable (colima start --profile $PROFILE)" >&2; exit 1; }
  case "$info" in
    *"Docker Desktop"*|docker-desktop*) echo "pg-dev: refusing: daemon is Docker Desktop" >&2; exit 1;;
  esac
  [[ "$info" == *'"atlas.test.disposable=true"'* ]] || {
    echo "pg-dev: refusing: daemon lacks the atlas.test.disposable=true label" >&2; exit 1; }
}

tunnel_pid() { echo "$STATE/$NAME.tunnel.pid"; }
tunnel_up() { [[ -f "$(tunnel_pid)" ]] && kill -0 "$(cat "$(tunnel_pid)")" 2>/dev/null; }

up() {
  guard
  mkdir -p "$STATE"; chmod 700 "$STATE"
  if ! d inspect "$NAME" >/dev/null 2>&1; then
    umask 077
    openssl rand -hex 24 > "$STATE/$NAME.password"
    d run -d --name "$NAME" --label beanlog.pgdev=7b \
      -e POSTGRES_PASSWORD_FILE=/run/pw -e POSTGRES_INITDB_ARGS="--encoding=UTF8 --locale=C.UTF-8" \
      --tmpfs /var/lib/postgresql:rw,size=1g \
      -p "127.0.0.1:$PORT:5432" \
      --entrypoint sh "$IMAGE" -c "printf %s '$(cat "$STATE/$NAME.password")' > /run/pw && exec docker-entrypoint.sh postgres -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c max_connections=200" >/dev/null
  fi
  for _ in $(seq 1 60); do
    d exec "$NAME" pg_isready -q -U postgres 2>/dev/null && break
    sleep 1
  done
  d exec "$NAME" pg_isready -q -U postgres || { echo "pg-dev: $NAME did not become ready" >&2; exit 1; }
  # Marker that app.devtools.pgdev requires before it touches roles (never on a real cluster).
  d exec "$NAME" psql -q -U postgres -d postgres -c "COMMENT ON DATABASE postgres IS 'beanlog-pgdev-disposable'" >/dev/null
  for _ in $(seq 1 25); do nc -z 127.0.0.1 "$PORT" 2>/dev/null && break; sleep 0.2; done
  if nc -z 127.0.0.1 "$PORT" 2>/dev/null; then
    : # Lima's SSH multiplexer already forwards the VM loopback port to 127.0.0.1 here
  elif ! tunnel_up; then
    ssh -F "$SSH_CFG" -o ControlMaster=no -o ControlPath=none -o ExitOnForwardFailure=yes -N \
      -L "127.0.0.1:$PORT:127.0.0.1:$PORT" "$SSH_HOST" &
    echo $! > "$(tunnel_pid)"
    for _ in $(seq 1 30); do nc -z 127.0.0.1 "$PORT" 2>/dev/null && break; sleep 0.2; done
  fi
  if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN | awk 'NR>1 {print $9}' | grep -qv '^127\.0\.0\.1:'; then
    echo "pg-dev: refusing: port $PORT listens on a non-loopback address" >&2; down; exit 1
  fi
  echo "pg-dev: $NAME ($(d exec "$NAME" postgres --version)) on 127.0.0.1:$PORT"
  env_line
}

env_line() {
  [[ -f "$STATE/$NAME.password" ]] || { echo "pg-dev: $NAME is not set up" >&2; exit 1; }
  echo "export BEANLOG_TEST_PG_ADMIN_URL='postgresql+psycopg://postgres:$(cat "$STATE/$NAME.password")@127.0.0.1:$PORT/postgres'"
}

down() {
  guard
  if tunnel_up; then kill "$(cat "$(tunnel_pid)")"; fi
  rm -f "$(tunnel_pid)"
  if d inspect "$NAME" >/dev/null 2>&1; then d rm -f "$NAME" >/dev/null; fi
  rm -f "$STATE/$NAME.password"
  echo "pg-dev: removed $NAME"
}

status() {
  guard
  d ps -a --filter label=beanlog.pgdev=7b --format '{{.Names}}  {{.Image}}  {{.Status}}  {{.Ports}}'
  for f in "$STATE"/*.tunnel.pid; do
    [[ -f "$f" ]] || continue
    if kill -0 "$(cat "$f")" 2>/dev/null; then echo "tunnel $(basename "$f" .tunnel.pid): up"; else echo "tunnel $(basename "$f" .tunnel.pid): stale"; fi
  done
}

case "${1:-}" in
  up) up ;;
  env) env_line ;;
  down) down ;;
  status) status ;;
  *) sed -n '2,8p' "$0"; exit 2 ;;
esac
