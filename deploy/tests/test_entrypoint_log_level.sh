#!/bin/sh
# deploy/entrypoint.sh refuses uvicorn's trace and debug log levels before anything starts.
# `python` is a stub that records its calls, so nothing is migrated or served.
set -u
entrypoint="$(cd "$(dirname "$0")/.." && pwd)/entrypoint.sh"
work="$(mktemp -d "${TMPDIR:-/tmp}/entrypoint.XXXXXX")" || exit 1
trap 'rm -r "$work"' EXIT
calls="$work/calls"
cat > "$work/python" <<'STUB'
#!/bin/sh
echo "$*" >> "$CALLS"
STUB
chmod +x "$work/python"
failures=0

log_config=""

run() {  # run <UVICORN_LOG_LEVEL> [entrypoint args...]; $log_config is UVICORN_LOG_CONFIG
    env_level="$1"; shift
    : > "$calls"
    env -i PATH="$work:/usr/bin:/bin" CALLS="$calls" ${env_level:+UVICORN_LOG_LEVEL="$env_level"} \
        ${log_config:+UVICORN_LOG_CONFIG="$log_config"} \
        sh "$entrypoint" "$@" > "$work/out" 2>&1
    status=$?
}

fail() { echo "FAIL: $1 (exit $status)"; cat "$work/out" "$calls"; failures=$((failures + 1)); }

refused() {
    run "$@"
    if [ "$status" -eq 0 ] || [ -s "$calls" ] || ! grep -q "is refused" "$work/out"; then
        fail "not refused: $*"
    fi
}

accepted() {  # accepted <expected server argument> <UVICORN_LOG_LEVEL> [args...]
    expected="$1"; shift
    run "$@"
    if [ "$status" -ne 0 ] || ! grep -q -- "-m uvicorn app.main:app" "$calls"; then
        fail "server not started: $*"
    elif [ -n "$expected" ] && ! grep -q -- "$expected" "$calls"; then
        fail "level not passed on: $*"
    fi
}

for level in trace debug TRACE Debug; do
    refused "" --log-level "$level"
    refused "" "--log-level=$level"
    refused "$level"
done
refused "" --log-level info --log-level=trace

log_config="$work/logging.json"
refused ""
refused info
log_config=""

for level in info warning INFO Warning; do
    lower="$(printf '%s' "$level" | tr '[:upper:]' '[:lower:]')"
    accepted "--log-level $lower" "" --log-level "$level"
    accepted "--log-level $lower" "" "--log-level=$level"
done
accepted "" info
accepted "" warning
accepted "" ""

[ "$failures" -eq 0 ] && echo "entrypoint log level: ok"
exit "$((failures > 0))"
