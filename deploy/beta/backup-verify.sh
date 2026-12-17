#!/usr/bin/env bash
# Verify a backup directory without the private key: checksums, age headers, metadata fields.
#   backup-verify.sh DIR
set -euo pipefail
DIR="${1:?usage: backup-verify.sh DIR}"
cd "$DIR"
sha256sum -c SHA256SUMS >/dev/null || { echo "checksum mismatch in $DIR" >&2; exit 1; }
for f in db.dump.age files.tar.age; do
    [ "$(head -c 22 "$f")" = "age-encryption.org/v1" ] || { echo "$f is not an age file" >&2; exit 1; }
done
jq -e '.schema_revision and .table_counts and (.files.count >= 0)' metadata.json >/dev/null || { echo "metadata incomplete" >&2; exit 1; }
echo "ok $DIR schema=$(jq -r .schema_revision metadata.json) files=$(jq -r .files.count metadata.json) tables=$(jq '.table_counts|length' metadata.json)"
