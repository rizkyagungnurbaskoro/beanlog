#!/usr/bin/env bash
# Verify a backup directory without the private key: checksums, age headers, metadata fields.
#   backup-verify.sh DIR [--identity FILE]
# Without --identity it proves integrity only (checksums, age headers, metadata). A backup that nobody can decrypt is
# worthless, so with the private key it also decrypts both files completely and checks the dump header (PGDMP) and the
# archive listing. On the server the key is absent: the monthly restore drill (restore.sh drill) is the decryptability proof.
set -euo pipefail
DIR="${1:?usage: backup-verify.sh DIR [--identity FILE]}"; IDENT=""
if [ "${2:-}" = "--identity" ]; then IDENT="${3:?identity file}"; fi
cd "$DIR"
sha256sum -c SHA256SUMS >/dev/null || { echo "checksum mismatch in $DIR" >&2; exit 1; }
for f in db.dump.age files.tar.age; do
    [ "$(head -c 22 "$f")" = "age-encryption.org/v1" ] || { echo "$f is not an age file" >&2; exit 1; }
done
jq -e '.schema_revision and .table_counts and (.files.count >= 0)' metadata.json >/dev/null || { echo "metadata incomplete" >&2; exit 1; }
if [ -n "$IDENT" ]; then
    age -d -i "$IDENT" db.dump.age > /dev/null || { echo "db.dump.age does not decrypt with this key" >&2; exit 1; }
    magic="$(age -d -i "$IDENT" db.dump.age 2>/dev/null | head -c 5 || true)"
    [ "$magic" = PGDMP ] || { echo "db.dump.age is not a PostgreSQL custom-format dump" >&2; exit 1; }
    age -d -i "$IDENT" files.tar.age | tar -t >/dev/null || { echo "files.tar.age does not decrypt to a tar archive" >&2; exit 1; }
    echo "decrypts: yes"
fi
echo "ok $DIR schema=$(jq -r .schema_revision metadata.json) files=$(jq -r .files.count metadata.json) tables=$(jq '.table_counts|length' metadata.json)"
