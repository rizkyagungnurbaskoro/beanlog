#!/bin/sh
# Prove a backup restores: restore it into a NEW, disposable volume, check integrity, schema and
# counts, then remove only that scratch volume. Never touches live data or the running app.
#   core-restore-test.sh BACKUP_DIR [IMAGE]
set -eu
export PATH="/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin:$HOME/.docker/bin"
export DOCKER_HOST=${DOCKER_HOST:-unix://$HOME/.docker/run/docker.sock}
[ $# -ge 1 ] && [ -d "$1" ] || { echo "usage: $0 BACKUP_DIR [IMAGE]" >&2; exit 2; }
HERE=$(cd "$(dirname "$0")" && pwd); B=$(cd "$1" && pwd -P)
IMG=${2:-$(docker inspect beanlog-core --format '{{.Config.Image}}')}
V=beanlog-restoretest-$$
docker volume create --label beanlog.disposable=restore-test "$V" >/dev/null
cleanup() { [ "$(docker volume inspect "$V" --format '{{index .Labels "beanlog.disposable"}}' 2>/dev/null)" = restore-test ] && docker volume rm "$V" >/dev/null; }
trap cleanup EXIT
"$HERE/alpha-restore.sh" "$B" "$V" "$IMG" >/dev/null
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges:true --user 10001:10001 \
  -v "$V":/data:ro -v "$B":/b:ro --entrypoint python "$IMG" -c "
import sqlite3,json,os,sys
c=sqlite3.connect('file:/data/beanlog.db?mode=ro&immutable=1',uri=True)
assert c.execute('pragma integrity_check').fetchone()[0]=='ok','integrity'
rev=c.execute('select version_num from alembic_version').fetchone()[0]
m=json.load(open('/b/metadata.json')); assert rev==m['schema_revision'],(rev,m['schema_revision'])
photos=sum(len(f) for _,_,f in os.walk('/data/photos')) if os.path.isdir('/data/photos') else 0
assert photos==m['photo_files'],(photos,m['photo_files'])
print('restore test OK: integrity ok, schema',rev,', accounts',c.execute('select count(*) from user_account').fetchone()[0],', photos',photos)
"
