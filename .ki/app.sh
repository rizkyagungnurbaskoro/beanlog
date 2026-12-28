#!/bin/bash
# The real-app check of ki (.ki/app.json). Demo data in the check's own temporary folder; never backend/data, never port 8012.
set -euo pipefail
cd "$(dirname "$0")/.."
main=$(git worktree list --porcelain | sed -n '1s/^worktree //p')
# Dependencies for a ticket folder: a quick copy from the main checkout, only when the lock file is the same.
copy() {   # folder, lock file
  [[ -d $1 ]] && return
  [[ -d $main/$1 ]] && cmp -s "$2" "$main/$2" || { echo "$1 is missing: run devsetup in this folder first" >&2; exit 1; }
  cp -Rc "$main/$1" "$1"
}

export BEANLOG_PREVIEW_DIR="$TMPDIR/preview" BEANLOG_PREVIEW_API_PORT=18000 BEANLOG_PREVIEW_WEB_PORT=15173
export BEANLOG_PREVIEW_PASSWORD=Synthetic-Preview-1234   # demo account only
case ${1:-} in
  setup) copy frontend/node_modules frontend/package-lock.json; copy backend/.venv backend/requirements-dev.lock.txt; scripts/preview.sh setup ;;
  start) scripts/preview.sh start; exec tail -f /dev/null ;;
  stop) scripts/preview.sh stop ;;
esac
