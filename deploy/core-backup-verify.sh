#!/bin/sh
# Verify one backup directory: owner-only access, SHA-256 checksums (database and photographs),
# metadata, and SQLite integrity checked inside the Core image (no network, read-only).
#   core-backup-verify.sh BACKUP_DIR [IMAGE]      IMAGE defaults to the running beanlog-core's
set -eu
export PATH="/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin:$HOME/.docker/bin"
export DOCKER_HOST=${DOCKER_HOST:-unix://$HOME/.docker/run/docker.sock}
[ $# -ge 1 ] && [ -d "$1" ] || { echo "usage: $0 BACKUP_DIR [IMAGE]" >&2; exit 2; }
D=$(cd "$1" && pwd -P); IMG=${2:-$(docker inspect beanlog-core --format '{{.Config.Image}}' 2>/dev/null || true)}
PARENT=$(dirname "$D")
for p in "$PARENT" "$D"; do
  [ "$(stat -f %Lp "$p")" = 700 ] || { echo "FAIL: $p is not mode 700" >&2; exit 1; }
done
[ "$(stat -f %Lp "$D/beanlog.db")" = 600 ] || { echo "FAIL: beanlog.db is not mode 600" >&2; exit 1; }
(cd "$D" && shasum -a 256 -c SHA256SUMS) >/dev/null 2>&1 || { echo "FAIL: checksum mismatch" >&2; exit 1; }
if [ -n "$IMG" ]; then
  docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges:true --user 10001:10001 \
    -v "$D":/b:ro --entrypoint python "$IMG" -c "
import sqlite3,sys
c=sqlite3.connect('file:/b/beanlog.db?mode=ro&immutable=1',uri=True)
r=c.execute('pragma integrity_check').fetchone()[0]
sys.exit(0 if r=='ok' else 'integrity_check: '+r)" >/dev/null 2>&1 || { echo "FAIL: database integrity check" >&2; exit 1; }
  INTEG="integrity ok"
else
  echo "FAIL: no image to run the integrity check (is beanlog-core running? pass IMAGE)" >&2; exit 1
fi
python3 - "$D" "$INTEG" <<'PY'
import json, sys, os
d = sys.argv[1]; m = json.load(open(os.path.join(d, "metadata.json")))
assert m.get("schema_state") == "current", m
print(f"backup OK {os.path.basename(d)}: schema {m['schema_revision']}, database {m['database_bytes']} bytes, photos {m['photo_files']}, checksums ok, {sys.argv[2]}")
PY
