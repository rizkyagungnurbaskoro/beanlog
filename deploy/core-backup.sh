#!/bin/sh
# Back up BeanLog Core (database + photographs) consistently, verify it, and never leave Core stopped.
#   core-backup.sh [BACKUP_ROOT]      manual: always runs, no pruning, default root ~/beanlog-core-backups
#   core-backup.sh --scheduled        launchd job: runs only when due (daily 03:00 Asia/Jakarta, caught up
#                                     after sleep or power-off), root ~/beanlog-core-backups/scheduled,
#                                     then applies retention (7 daily, 4 weekly, 3 monthly)
# Core is stopped for the copy (about 10 s) so database and photographs are consistent, and is always
# started again; a marker file lets the next run start it if this one was killed in between.
# Log: ~/Library/Logs/beanlog-core-backup.log (never contains credentials).
# Test overrides (disposable twins only): BEANLOG_APP, BEANLOG_HEALTH_URL, BEANLOG_BACKUP_BASE,
# BEANLOG_STATE_DIR, BEANLOG_BACKUP_LOG, BEANLOG_ATLAS.
set -eu
umask 077
MODE=manual; ROOT_ARG=
for a in "$@"; do case $a in
  --scheduled) MODE=scheduled;; --manual) MODE=manual;;
  -h|--help) sed -n 2,13p "$0"; exit 0;;
  -*) echo "unknown option $a" >&2; exit 2;;
  *) ROOT_ARG=$a;; esac; done
HERE=$(cd "$(dirname "$0")" && pwd)
export PATH="/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin:$HOME/.docker/bin"
export DOCKER_HOST=${DOCKER_HOST:-unix://$HOME/.docker/run/docker.sock}
APP=${BEANLOG_APP:-beanlog-core}
HEALTH=${BEANLOG_HEALTH_URL:-http://127.0.0.1:8012/health/ready}
BASE=${BEANLOG_BACKUP_BASE:-$HOME/beanlog-core-backups}
ATLAS=${BEANLOG_ATLAS:-$HOME/.atlas/bin/atlas}
LOG=${BEANLOG_BACKUP_LOG:-$HOME/Library/Logs/beanlog-core-backup.log}
STATE=${BEANLOG_STATE_DIR:-$HOME/.local/state/beanlog-backup}/$APP
if [ "$MODE" = scheduled ]; then ROOT=$BASE/scheduled; else ROOT=${ROOT_ARG:-$BASE}; fi
mkdir -p "$STATE" "$(dirname "$LOG")"; chmod 700 "$STATE"
[ -f "$LOG" ] && [ "$(stat -f %z "$LOG")" -gt 1000000 ] && { mv -f "$LOG.2" "$LOG.3" 2>/dev/null || true; mv -f "$LOG.1" "$LOG.2" 2>/dev/null || true; mv -f "$LOG" "$LOG.1"; } || true
log() { printf '%s %-9s [%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$MODE" "$$" "$*" | tee -a "$LOG"; }
fail() { log "ERROR $*"; exit 1; }

# 0. Due? (scheduled only; cheap, silent when nothing to do)
if [ "$MODE" = scheduled ]; then
  mkdir -p "$ROOT"; chmod 700 "$ROOT"
  set +e; python3 "$HERE/backup_retention.py" due "$ROOT"; RC=$?; set -e
  case $RC in 0) ;; 1) exit 0 ;; *) fail "the due check itself failed (rc=$RC); backups are NOT running" ;; esac
fi

# 1. One run at a time
LOCK=$STATE/lock; STOPPED=0
if ! mkdir "$LOCK" 2>/dev/null; then
  OLD=$(cat "$LOCK/pid" 2>/dev/null || true)
  if [ -n "$OLD" ] && kill -0 "$OLD" 2>/dev/null; then log "another backup run (pid $OLD) is in progress; skipping"; [ "$MODE" = scheduled ] && exit 0 || exit 1; fi
  log "WARN removing stale lock of pid ${OLD:-unknown}"; rm -rf "$LOCK"; mkdir "$LOCK" || fail "cannot take the lock"
fi
echo $$ > "$LOCK/pid"

# 2. Helpers
[ -f "$HOME/.config/atlas/controller.env" ] || fail "missing ~/.config/atlas/controller.env"
ATLAS_API_TOKEN=$(sed -n 's/^ATLAS_API_TOKEN=//p' "$HOME/.config/atlas/controller.env"); export ATLAS_API_TOKEN
wait_health() { i=0; while [ $i -lt 30 ]; do curl -sf --max-time 3 "$HEALTH" >/dev/null 2>&1 && return 0; i=$((i+1)); sleep 3; done; return 1; }
start_app() {
  "$ATLAS" apps start "$APP" >/dev/null 2>&1 || true
  if wait_health; then rm -f "$STATE/stopped-by-backup"; STOPPED=0; log "$APP is running and healthy"; return 0; fi
  log "ERROR $APP did not become healthy after start; marker kept so the next run retries"; return 1
}
cleanup() {
  rc=$?
  if [ "$STOPPED" = 1 ]; then log "WARN interrupted while $APP was stopped; starting it"; start_app || true; fi
  rm -rf "$LOCK"
  exit $rc
}
trap cleanup EXIT; trap 'exit 130' INT HUP TERM

# 3. A previous run was killed while Core was stopped: start it first
if [ -f "$STATE/stopped-by-backup" ]; then
  log "WARN a previous run left $APP stopped; starting it"; start_app || fail "could not restart $APP"
fi

# 4. Preconditions
# At login Docker and the controller come up a little later; a scheduled run just tries again in 15 minutes.
notready() { if [ "$MODE" = scheduled ]; then log "WARN $1; will retry"; exit 0; else fail "$1"; fi; }
docker info >/dev/null 2>&1 || notready "Docker is not running"
curl -s --max-time 3 http://127.0.0.1:9000/health 2>/dev/null | grep -qE '"ok"|unauthorized' || notready "the Atlas controller is not running (needed to stop/start $APP)"
app_state() { docker inspect "$APP" --format '{{.State.Status}} {{.State.Health.Status}}' 2>/dev/null || true; }
S=$(app_state); i=0   # right after a start Docker says "starting" until its next health probe
while [ "$S" = "running starting" ] && [ $i -lt 40 ]; do sleep 3; i=$((i+1)); S=$(app_state); done
[ "$S" = "running healthy" ] || fail "$APP is '${S:-missing}', not running healthy; not touching it"
VOL=$(docker inspect "$APP" --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}')
IMG=$(docker inspect "$APP" --format '{{.Config.Image}}')
[ -n "$VOL" ] && [ -n "$IMG" ] || fail "cannot determine the data volume or image of $APP"
mkdir -p "$ROOT"; chmod 700 "$ROOT"
ls -1 "$ROOT" | sort > "$STATE/before.txt"

# 5. Stop, copy, always start again
log "start: $APP volume=$VOL image=$IMG root=$ROOT"
date -u +%Y-%m-%dT%H:%M:%SZ > "$STATE/stopped-by-backup"; STOPPED=1
"$ATLAS" apps stop "$APP" >/dev/null 2>&1 || { start_app || true; fail "could not stop $APP"; }
set +e; "$HERE/alpha-backup.sh" "$VOL" "$IMG" "$ROOT" > "$STATE/last-backup.out" 2>&1; RC=$?; set -e
start_app || fail "backup finished (rc=$RC) but $APP is not healthy"
[ $RC -eq 0 ] || fail "backup tool failed (rc=$RC): $(tail -3 "$STATE/last-backup.out" | tr '\n' ' ')"
ls -1 "$ROOT" | sort > "$STATE/after.txt"
NEW=$(comm -13 "$STATE/before.txt" "$STATE/after.txt" | grep '^beanlog-' | tail -1 || true)
[ -n "$NEW" ] || fail "no new backup directory appeared in $ROOT"

# 6. Verify: permissions, SHA-256, metadata, database integrity inside the image
if ! OUT=$("$HERE/core-backup-verify.sh" "$ROOT/$NEW" "$IMG" 2>&1); then
  mv "$ROOT/$NEW" "$ROOT/FAILED-$NEW"; fail "verification failed, kept as FAILED-$NEW: $(printf '%s' "$OUT" | tr '\n' ' ')"
fi
log "OK $NEW: $(printf '%s' "$OUT" | tail -1 | sed 's/^ *//')"
date -u +%Y-%m-%dT%H:%M:%SZ > "$STATE/last-success"

# 7. Retention (scheduled only, only after a verified backup)
if [ "$MODE" = scheduled ]; then
  if POUT=$(python3 "$HERE/backup_retention.py" prune "$ROOT" --verify "$HERE/core-backup-verify.sh" --image "$IMG" 2>&1); then
    printf '%s\n' "$POUT" | grep -E '^(delete|UNVERIFIED)' | while read -r l; do log "retention: $l"; done || true
  else log "WARN retention failed (backups are kept): $(printf '%s' "$POUT" | tail -2 | tr '\n' ' ')"; fi
  log "retention applied; $(ls -1d "$ROOT"/beanlog-* 2>/dev/null | wc -l | tr -d ' ') scheduled backups kept"
fi
