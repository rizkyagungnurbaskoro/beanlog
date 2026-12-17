#!/usr/bin/env bash
# Encrypted backup of the beta: pg_dump (all workspaces) + photos/feedback files, encrypted with age to the
# owner's PUBLIC key(s); nothing readable is ever written to disk and the private key is not on this server.
#   backup.sh [--label pre-deploy]
# Output: $BETA_BACKUP_DIR/beanlog-<UTC>[-label]/{db.dump.age,files.tar.age,metadata.json,SHA256SUMS}
# Order matters: the dump is taken first, files after. A photo uploaded in between is an orphan file (harmless,
# reported by app.photos.maintenance); the other order could leave a row without its photo.
# Exit status is non-zero on any failure, and a failed backup never leaves a directory that looks complete.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
need_root; load_config; docker_guard
umask 077
LABEL=""
while [ $# -gt 0 ]; do case "$1" in --label) LABEL="-$2"; shift 2;; *) die "usage: backup.sh [--label NAME]";; esac; done

[ -s "$BETA_BACKUP_RECIPIENTS" ] && grep -q '^age1' "$BETA_BACKUP_RECIPIENTS" \
    || die "no age recipient in $BETA_BACKUP_RECIPIENTS (public key only; create the key on your own machine: age-keygen)"
command -v age >/dev/null || die "age is not installed"
docker exec "$PG_NAME" pg_isready -q -U postgres || die "PostgreSQL is not ready"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DEST="$BETA_BACKUP_DIR/beanlog-$STAMP$LABEL"
PART="$DEST.partial"
install -d -m 0700 "$BETA_BACKUP_DIR"
mkdir -m 0700 "$PART"
trap 'rm -rf "$PART"' EXIT

# 1. database (custom format; owner/ACL kept so a restore reproduces the grants)
docker exec "$PG_NAME" pg_dump -U postgres -Fc --no-owner -d "$PG_DB" | age -R "$BETA_BACKUP_RECIPIENTS" -o "$PART/db.dump.age"

# 2. facts recorded at dump time: schema revision and exact row counts per table (used by the restore drill)
revision="$(pg_psql -d "$PG_DB" -At -c 'select version_num from alembic_version' | head -1)"
counts="$(printf "%s\n\\gexec\n" "select format('select %L, count(*) from %I', table_name, table_name) from information_schema.tables where table_schema='public' and table_type='BASE TABLE' order by table_name;" \
    | pg_psql -d "$PG_DB" -At -F '|' | grep -v '^$')"
[ -n "$counts" ] || die "could not read table counts"

# 3. photos and feedback screenshots (volume mounted read-only, no network, no capabilities)
helper() { docker run --rm --network none --user 10001:10001 --read-only --cap-drop ALL --log-driver none \
    -v "$VOL_DATA:/data:ro" --entrypoint sh "$BETA_PG_IMAGE" -c "$1"; }
helper 'cd /data; set --; for d in photos feedback; do [ -d "$d" ] && set -- "$@" "$d"; done
        if [ $# -gt 0 ]; then exec tar -c "$@"; else exec tar -c -T /dev/null; fi' | age -R "$BETA_BACKUP_RECIPIENTS" -o "$PART/files.tar.age"
files="$(helper 'cd /data; n=$(find photos feedback -type f 2>/dev/null | wc -l); d=$(find photos feedback -type f 2>/dev/null | sort | xargs -r sha256sum | sha256sum | cut -d" " -f1); echo "$n $d"')"
nfiles="${files%% *}"; fdigest="${files##* }"

image="$(current_image)"
jq -n --arg stamp "$STAMP" --arg label "${LABEL#-}" --arg rev "$revision" --arg image "${image:-none}" \
    --arg pg "$(docker exec "$PG_NAME" postgres --version)" --arg host "$(hostname)" \
    --argjson nfiles "$nfiles" --arg fdigest "$fdigest" \
    --arg counts "$counts" '{created_utc:$stamp,label:$label,schema_revision:$rev,app_image:$image,postgres:$pg,host:$host,
      files:{count:$nfiles,sha256_of_file_hashes:$fdigest},
      table_counts:($counts|split("\n")|map(split("|")|{(.[0]):(.[1]|tonumber)})|add),
      encryption:"age (recipients: '"$(grep -c '^age1' "$BETA_BACKUP_RECIPIENTS")"')"}' > "$PART/metadata.json"
( cd "$PART" && sha256sum db.dump.age files.tar.age metadata.json > SHA256SUMS )

# 4. a backup only exists once it is complete
[ "$(head -c 22 "$PART/db.dump.age")" = "age-encryption.org/v1" ] || die "db.dump.age is not an age file"
mv "$PART" "$DEST"; trap - EXIT
log "backup $DEST (schema $revision, $nfiles files, $(du -sh "$DEST" | cut -f1))"
echo "$DEST" > "$BETA_STATE/last-backup"
date +%s > "$BETA_STATE/last-backup-epoch"

# 5. off-server copy (failure is an error: the backup is not safe until it leaves this machine)
if [ -n "$BETA_BACKUP_RSYNC_DEST" ]; then
    rsync -a --chmod=D700,F600 -e "ssh -i $BETA_BACKUP_SSH_KEY -o BatchMode=yes -o StrictHostKeyChecking=yes" \
        "$DEST" "$BETA_BACKUP_RSYNC_DEST" || { alert "backup $DEST made but the off-server copy FAILED"; exit 3; }
    date +%s > "$BETA_STATE/last-offsite-epoch"
    log "copied off-server to $BETA_BACKUP_RSYNC_DEST"
fi

# 6. local retention (newest N kept; never fewer than 3)
keep="$BETA_BACKUP_KEEP"; [ "$keep" -ge 3 ] || keep=3
ls -1d "$BETA_BACKUP_DIR"/beanlog-*Z* 2>/dev/null | grep -v '\.partial$' | sort | head -n -"$keep" | while read -r old; do
    rm -rf -- "$old"; log "pruned $old"
done
echo "$DEST"
