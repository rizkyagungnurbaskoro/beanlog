#!/usr/bin/env bash
# BeanLog backend test tiers (docs/development.md, "Testing tiers").
#
#   scripts/test.sh quick [pytest args]      targeted tests on SQLite, e.g. tests/test_bags_api.py -k close
#   scripts/test.sh regression               full suite on SQLite, sharded across workers
#   scripts/test.sh postgresql [major]       full suite on the disposable PostgreSQL <major> (default 18)
#   scripts/test.sh release                  regression with a full migration per test, then
#                                            PostgreSQL 18 and 15 (the supported minimum)
#
# Workers: BEANLOG_TEST_WORKERS (default: SQLite min(4, CPUs-2); PostgreSQL 3: the disposable
# VM has 2 CPUs and 4 workers gained only 14%, measured). Sharding uses separate pytest processes, no extra dependency: every process
# has its own temp directories and its own PostgreSQL databases (named by pid), so shards
# cannot see each other's data. Tests marked `serial` (cluster-wide role changes, timing-
# sensitive concurrency) run afterwards in one process. Any failing shard fails the tier.
# PostgreSQL needs `scripts/pg-dev.sh up <major>` first. Nothing here touches backend/data.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="$ROOT/backend"
PY="$BACKEND/.venv/bin/python"
cd "$BACKEND"

cpus="$(sysctl -n hw.ncpu 2>/dev/null || nproc)"

run_sharded() { # workers, label, extra env...
  local workers="$1" label="$2"; shift 2
  local out; out="$(mktemp -d "${TMPDIR:-/tmp}/beanlog-test-XXXXXX")"
  # Collect once, then deal files out heaviest-first (by test count) to the lightest shard.
  # (with the project's addopts -q this prints "tests/test_x.py: 31" per file)
  local rc=0
  env "$@" "$PY" -m pytest -p no:cacheprovider --collect-only -q -m "not serial" > "$out/collect.log" 2>&1 || rc=$?
  if [[ $rc -ne 0 && $rc -ne 5 ]]; then  # a file that fails to import must not silently drop out
    tail -20 "$out/collect.log" >&2; echo "$label: test collection failed (exit $rc)" >&2; return 1
  fi
  awk -F': ' '/^tests\/.*\.py: [0-9]+$/ {print $2, $1}' "$out/collect.log" | sort -rn > "$out/files"
  [[ -s "$out/files" ]] || { echo "$label: no tests collected" >&2; return 1; }
  local -a load files
  for ((i = 0; i < workers; i++)); do load[i]=0; files[i]=""; done
  while read -r n f; do
    local best=0
    for ((i = 1; i < workers; i++)); do ((load[i] < load[best])) && best=$i; done
    load[best]=$((load[best] + n)); files[best]+="$f "
  done < "$out/files"
  local start=$SECONDS status=0; local -a pids
  for ((i = 0; i < workers; i++)); do
    [[ -n "${files[i]}" ]] || continue
    # shellcheck disable=SC2086
    env "$@" "$PY" -m pytest -p no:cacheprovider -m "not serial" -rfE ${files[i]} > "$out/shard$i.log" 2>&1 &
    pids[i]=$!
  done
  for ((i = 0; i < workers; i++)); do
    [[ -n "${pids[i]:-}" ]] || continue
    wait "${pids[i]}" || status=1
    echo "  shard $i: $(tail -1 "$out/shard$i.log")"
  done
  env "$@" "$PY" -m pytest -p no:cacheprovider -m serial -rfE > "$out/serial.log" 2>&1 || {
    [[ $? -eq 5 ]] || status=1  # 5 = nothing selected
  }
  echo "  serial:  $(tail -1 "$out/serial.log")"
  local totals=""
  for word in passed failed skipped errors error deselected; do
    local sum; sum="$(grep -h -oE "[0-9]+ $word\b" "$out"/shard*.log "$out/serial.log" 2>/dev/null | awk '{s += $1} END {print s + 0}' || true)"
    [[ "$word" == deselected || "$sum" == 0 ]] || totals+="$sum $word, "
  done
  echo "$label: ${totals%, } in $((SECONDS - start)) s (logs: $out)"
  if ((status)); then grep -h -E '^(FAILED|ERROR)' "$out"/*.log >&2 || true; echo "$label: FAILED" >&2; return 1; fi
}

pg_env() { # major -> exports BEANLOG_TEST_PG_ADMIN_URL for exactly that major, or exits
  unset BEANLOG_TEST_PG_ADMIN_URL  # never reuse a URL from the shell or from a previous major
  local line
  line="$("$ROOT/scripts/pg-dev.sh" env "$1")" || { echo "PostgreSQL $1 is not up: scripts/pg-dev.sh up $1" >&2; exit 1; }
  eval "$line"
  [[ -n "${BEANLOG_TEST_PG_ADMIN_URL:-}" ]] || { echo "no admin URL for PostgreSQL $1" >&2; exit 1; }
  "$PY" -c "import os, sys; from app.devtools.pgdev import admin_engine
from sqlalchemy import text
e = admin_engine(os.environ['BEANLOG_TEST_PG_ADMIN_URL'])
with e.connect() as c: v = c.execute(text('SHOW server_version_num')).scalar()
e.dispose(); sys.exit(0 if int(v) // 10000 == int(sys.argv[1]) else f'expected PostgreSQL {sys.argv[1]}, the URL reaches {v}')" "$1"
  # Prepare roles once before the workers start (they would only wait on each other).
  "$PY" -c "import os; from app.devtools.pgdev import Cluster; Cluster.prepare(os.environ['BEANLOG_TEST_PG_ADMIN_URL']).reap_stale_test_databases()"
}

sqlite_workers="${BEANLOG_TEST_WORKERS:-$(( cpus - 2 < 4 ? (cpus - 2 < 1 ? 1 : cpus - 2) : 4 ))}"
pg_workers="${BEANLOG_TEST_WORKERS:-3}"

case "${1:-}" in
  quick) shift; exec env -u BEANLOG_TEST_DATABASE "$PY" -m pytest -p no:cacheprovider "$@" ;;
  regression) run_sharded "$sqlite_workers" "regression (SQLite, $sqlite_workers workers)" BEANLOG_TEST_DATABASE=sqlite ;;
  postgresql)
    major="${2:-18}"; pg_env "$major"
    run_sharded "$pg_workers" "postgresql $major ($pg_workers workers)" BEANLOG_TEST_DATABASE=postgresql \
      BEANLOG_TEST_PG_ADMIN_URL="$BEANLOG_TEST_PG_ADMIN_URL" ;;
  release)
    run_sharded "$sqlite_workers" "regression, full migration per test" BEANLOG_TEST_DATABASE=sqlite BEANLOG_TEST_MIGRATE_EACH=1
    for major in 18 15; do
      pg_env "$major"
      run_sharded "$pg_workers" "postgresql $major" BEANLOG_TEST_DATABASE=postgresql BEANLOG_TEST_PG_ADMIN_URL="$BEANLOG_TEST_PG_ADMIN_URL"
    done ;;
  *) sed -n '2,15p' "$0"; exit 1 ;;
esac
