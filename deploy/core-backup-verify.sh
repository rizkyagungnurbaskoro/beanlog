#!/bin/sh
# Verify one backup directory: owner-only access, SHA-256 checksums, metadata and the schema.
#   deploy/core-backup-verify.sh ~/beanlog-core-backups/beanlog-<stamp>
set -eu
[ $# -eq 1 ] && [ -d "$1" ] || { echo "usage: $0 BACKUP_DIR" >&2; exit 2; }
D=$(cd "$1" && pwd -P)
PARENT=$(dirname "$D")
for p in "$PARENT" "$D"; do
  [ "$(stat -f %Lp "$p")" = 700 ] || { echo "FAIL: $p is not mode 700" >&2; exit 1; }
done
[ "$(stat -f %Lp "$D/beanlog.db")" = 600 ] || { echo "FAIL: beanlog.db is not mode 600" >&2; exit 1; }
(cd "$D" && shasum -a 256 -c SHA256SUMS) >/dev/null || { echo "FAIL: checksum mismatch" >&2; exit 1; }
python3 - "$D" <<'PY'
import json, sys, os
d = sys.argv[1]; m = json.load(open(os.path.join(d, "metadata.json")))
assert m.get("schema_state") == "current", m
print(f"backup OK: {d}\n  schema {m['schema_revision']}, database {m['database_bytes']} bytes, photos {m['photo_files']}, taken {m['created_at']}")
PY
