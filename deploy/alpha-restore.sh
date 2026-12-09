#!/bin/sh
# Restore a backup directory into a NEW, EMPTY named volume.
#   deploy/alpha-restore.sh BACKUP_DIR NEW_VOLUME IMAGE
# The volume must already exist and be empty (create it first, with the labels the
# deployment expects, e.g. for Atlas app "beanlog":
#   docker volume create --label atlas.managed=true --label atlas.app=beanlog NEW_VOLUME).
# Never restores over an existing database and never touches the live alpha volume.
set -eu
[ $# -eq 3 ] || { echo "usage: $0 BACKUP_DIR NEW_VOLUME IMAGE" >&2; exit 2; }
BACKUP=$(cd "$1" && pwd); VOLUME=$2; IMAGE=$3
docker volume inspect "$VOLUME" >/dev/null
RUNNING=$(docker ps -q --filter "volume=$VOLUME")
[ -z "$RUNNING" ] || { echo "refusing: a running container uses $VOLUME" >&2; exit 1; }
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges:true \
  --user 10001:10001 -v "$BACKUP":/backup:ro -v "$VOLUME":/data \
  --entrypoint python "$IMAGE" -m app.ops.restore --src /backup --dest /data || {
  echo "restore failed: discard volume $VOLUME (docker volume rm $VOLUME, after checking it is your test volume) and restore into a new empty one" >&2
  exit 1
}
