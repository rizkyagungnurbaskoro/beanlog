#!/bin/sh
# Back up BeanLog Core (database + photographs) with a brief stop, verify it, restart Core.
#   deploy/core-backup.sh [BACKUP_ROOT]        default: ~/beanlog-core-backups
# The volume and image are read from the RUNNING container (so a restored volume is honoured).
# Core is stopped for the copy (about 10 s) and is always started again, even on failure.
set -eu
APP=beanlog-core
ROOT=${1:-$HOME/beanlog-core-backups}
HERE=$(cd "$(dirname "$0")" && pwd)
ATLAS=$HOME/.atlas/bin/atlas
[ -f "$HOME/.config/atlas/controller.env" ] || { echo "missing ~/.config/atlas/controller.env" >&2; exit 1; }
ATLAS_API_TOKEN=$(sed -n 's/^ATLAS_API_TOKEN=//p' "$HOME/.config/atlas/controller.env"); export ATLAS_API_TOKEN
curl -s --max-time 3 http://127.0.0.1:9000/health | grep -qE '"ok"|unauthorized' || { echo "the Atlas controller is not running (see docs/personal-alpha.md section 3)" >&2; exit 1; }
VOL=$(docker inspect "$APP" --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}')
IMG=$(docker inspect "$APP" --format '{{.Config.Image}}')
[ -n "$VOL" ] && [ -n "$IMG" ] || { echo "$APP is not running; start it first" >&2; exit 1; }
mkdir -p "$ROOT"; chmod 700 "$ROOT"
BEFORE=$(ls -1d "$ROOT"/beanlog-* 2>/dev/null | wc -l | tr -d ' ')
STOPPED=0
restart() { if [ "$STOPPED" = 1 ]; then "$ATLAS" apps start "$APP" >/dev/null && echo "Core started again"; STOPPED=0; fi; }
trap restart EXIT
"$ATLAS" apps stop "$APP" >/dev/null; STOPPED=1
"$HERE/alpha-backup.sh" "$VOL" "$IMG" "$ROOT" >/dev/null
restart
NEW=$(ls -1d "$ROOT"/beanlog-* | tail -1)
[ "$(ls -1d "$ROOT"/beanlog-* | wc -l | tr -d ' ')" -gt "$BEFORE" ] || { echo "no new backup directory appeared" >&2; exit 1; }
"$HERE/core-backup-verify.sh" "$NEW"
for i in 1 2 3 4 5 6 7 8 9 10; do curl -sf --max-time 3 http://127.0.0.1:8012/health/ready >/dev/null && break; sleep 3; done
curl -s http://127.0.0.1:8012/health/ready; echo
