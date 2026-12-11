#!/bin/sh
# Coordinated backup of a STOPPED BeanLog alpha volume (database + photographs).
#   deploy/alpha-backup.sh VOLUME IMAGE [BACKUP_ROOT]
# VOLUME is mounted read-only into a helper container started from IMAGE (the
# same image the app runs). Backups default to ~/beanlog-backups, outside this
# repository and outside synchronized folders. Nothing is deleted or changed.
set -eu
[ $# -ge 2 ] || { echo "usage: $0 VOLUME IMAGE [BACKUP_ROOT]" >&2; exit 2; }
VOLUME=$1; IMAGE=$2; ROOT=${3:-$HOME/beanlog-backups}
mkdir -p "$ROOT"
ROOT=$(cd "$ROOT" && pwd -P)
case "$ROOT" in *:*) echo "refusing: ':' in the backup path" >&2; exit 2;; esac
case "$ROOT" in
  "$HOME/Desktop"*|"$HOME/Documents"*|"$HOME/Library/Mobile Documents"*|"$HOME/Dropbox"*|"$HOME/iCloud"*|"$HOME/Projects"*)
    echo "refusing: $ROOT is inside a project or synchronized folder" >&2; exit 2;;
esac
docker volume inspect "$VOLUME" >/dev/null
RUNNING=$(docker ps -q --filter "volume=$VOLUME")
[ -z "$RUNNING" ] || { echo "refusing: a running container uses $VOLUME; stop the Atlas app that uses this volume first (atlas apps stop <app> --yes)" >&2; exit 1; }
chmod 700 "$ROOT"
IMAGE_ID=$(docker image inspect --format '{{.Id}}' "$IMAGE")
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges:true \
  --user 10001:10001 -v "$VOLUME":/data:ro -v "$ROOT":/backup \
  --entrypoint python "$IMAGE" -m app.ops.backup --src /data --dest /backup --image "$IMAGE_ID"
