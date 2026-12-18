#!/usr/bin/env bash
# Encrypted backup of the beta: pg_dump (all workspaces) + photos/feedback files, encrypted with age to the
# owner's PUBLIC key(s); nothing readable is ever written to disk and the private key is not on this server.
#   backup.sh [--label NAME]       NAME: pre-deploy | pre-rollback | incident | disaster | anything
# Output: $BETA_BACKUP_DIR/beanlog-<UTC>[-label]/{db.dump.age,files.tar.age,metadata.json,SHA256SUMS}
#
# Consistency: the dump and the per-table row counts come from ONE exported snapshot (REPEATABLE READ), so the counts
# recorded for the restore drill are exactly the rows in the dump even while people write. Files are listed once; the
# archive and its digest are built from that same list. The dump is taken before the files, so a photo uploaded in
# between is at worst an orphan file, never a row without its file.
# Retention: unlabelled (timer) backups follow daily 7 / weekly 4 / monthly 3 buckets (deploy/backup_retention.py).
# Labelled backups never count toward that and are never pruned by a timer run; only pre-deploy ones beyond the newest 10 are.
# Exit status is non-zero on any failure, and a failed backup never leaves a directory that looks complete.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
need_root; load_config; docker_guard
acquire_lock
umask 077
LABEL=""
while [ $# -gt 0 ]; do case "$1" in --label) LABEL="-$2"; shift 2;; *) die "usage: backup.sh [--label NAME]";; esac; done
case "$LABEL" in *[!A-Za-z0-9-]*) die "label may contain letters, digits and hyphens only";; esac

[ -s "$BETA_BACKUP_RECIPIENTS" ] && grep -q '^age1' "$BETA_BACKUP_RECIPIENTS" \
    || die "no age recipient in $BETA_BACKUP_RECIPIENTS (public key only; create the key on your own machine: age-keygen)"
command -v age >/dev/null || die "age is not installed"
docker exec "$PG_NAME" pg_isready -q -U postgres || die "PostgreSQL is not ready"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DEST="$BETA_BACKUP_DIR/beanlog-$STAMP$LABEL"
PART="$DEST.partial"
install -d -m 0700 "$BETA_BACKUP_DIR"
mkdir -m 0700 "$PART"
CID="$$-$RANDOM"
trap 'rm -rf "$PART"; docker exec "$PG_NAME" rm -f "/tmp/bk-$CID.counts" >/dev/null 2>&1 || true' EXIT

# 1. database + counts from one snapshot. A single in-container script keeps one psql session (and its exported
#    snapshot) open while pg_dump --snapshot runs, then counts every table inside that same transaction.
docker exec -i "$PG_NAME" sh -s -- "$PG_DB" "$CID" <<'INNER' | age -R "$BETA_BACKUP_RECIPIENTS" -o "$PART/db.dump.age"
set -eu
db="$1"; id="$2"; fifo="/tmp/bk-$id.in"; out="/tmp/bk-$id.out"
mkfifo "$fifo"
psql -U postgres -d "$db" -At -v ON_ERROR_STOP=1 -X -q < "$fifo" > "$out" 2>/tmp/bk-$id.err &
sp=$!
exec 3> "$fifo"
printf 'BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;\nSELECT pg_export_snapshot();\n' >&3
snap=""; i=0
while [ -z "$snap" ] && [ $i -lt 100 ]; do snap="$(head -1 "$out" 2>/dev/null || true)"; i=$((i+1)); [ -n "$snap" ] || sleep 0.1; done
[ -n "$snap" ] || { echo "no snapshot" >&2; exit 1; }
pg_dump -U postgres -Fc --no-owner --exclude-table-data=public.auth_login_attempt --snapshot="$snap" -d "$db"
# Counts describe the archive: reservation rows are omitted, so record zero for that table.
printf '%s\n' \
    "select case when table_name='auth_login_attempt' then format('select %L, 0', table_name)" \
    "else format('select %L, count(*) from %I', table_name, table_name) end" \
    "from information_schema.tables where table_schema='public' and table_type='BASE TABLE' order by table_name \\gexec" >&3
printf 'COMMIT;\n\\q\n' >&3
exec 3>&-
wait "$sp"
tail -n +2 "$out" | grep '|' > "/tmp/bk-$id.counts"
rm -f "$fifo" "$out" "/tmp/bk-$id.err"
INNER
counts="$(docker exec "$PG_NAME" cat "/tmp/bk-$CID.counts")"
[ -n "$counts" ] || die "could not read table counts"
revision="$(pg_psql -d "$PG_DB" -At -c 'select version_num from alembic_version' | head -1)"

# 2. files (an empty set becomes 10 KiB of zeros, a valid empty tar): one listing, the archive and the digest are both made from it
helper() { docker run --rm --network none --user 10001:10001 --read-only --tmpfs /tmp:rw,size=32m --cap-drop ALL --log-driver none \
    -v "$VOL_DATA:/data:ro" --entrypoint sh "$BETA_PG_IMAGE" -c "$1"; }
helper 'cd /data; find photos feedback -type f 2>/dev/null | sort > /tmp/list
        n=$(wc -l < /tmp/list); d=$(xargs -r sha256sum < /tmp/list | sha256sum | cut -d" " -f1); echo "$n $d" >&2
        if [ "$n" -gt 0 ]; then tar -c -T /tmp/list; else head -c 10240 /dev/zero; fi' 2> "$PART/.files" | age -R "$BETA_BACKUP_RECIPIENTS" -o "$PART/files.tar.age"
files="$(tail -1 "$PART/.files")"; rm -f "$PART/.files"
nfiles="${files%% *}"; fdigest="${files##* }"
[[ "$nfiles" =~ ^[0-9]+$ ]] || die "could not list files"

image="$(current_image)"
jq -n --arg stamp "$STAMP" --arg label "${LABEL#-}" --arg rev "$revision" --arg image "${image:-none}" \
    --arg pg "$(docker exec "$PG_NAME" postgres --version)" --arg host "$(hostname)" \
    --argjson nfiles "$nfiles" --arg fdigest "$fdigest" \
    --arg counts "$counts" '{created_utc:$stamp,label:$label,schema_revision:$rev,app_image:$image,postgres:$pg,host:$host,
      consistency:"table counts and dump from one REPEATABLE READ snapshot",
      files:{count:$nfiles,sha256_of_file_hashes:$fdigest},
      table_counts:($counts|split("\n")|map(select(length>0)|split("|")|{(.[0]):(.[1]|tonumber)})|add),
      encryption:"age (recipients: '"$(grep -c '^age1' "$BETA_BACKUP_RECIPIENTS")"')"}' > "$PART/metadata.json"
( cd "$PART" && sha256sum db.dump.age files.tar.age metadata.json > SHA256SUMS )

# 3. a backup only exists once it is complete
[ "$(head -c 22 "$PART/db.dump.age")" = "age-encryption.org/v1" ] || die "db.dump.age is not an age file"
mv "$PART" "$DEST"; trap - EXIT
docker exec "$PG_NAME" rm -f "/tmp/bk-$CID.counts" >/dev/null 2>&1 || true
log "backup $DEST (schema $revision, $nfiles files, $(du -sh "$DEST" | cut -f1))"
echo "$DEST" > "$BETA_STATE/last-backup"
date +%s > "$BETA_STATE/last-backup-epoch"

# 4. off-server copy (failure is an error: the backup is not safe until it leaves this machine)
if [ -n "$BETA_BACKUP_RSYNC_DEST" ]; then
    rsync -a --chmod=D700,F600 -e "ssh -i $BETA_BACKUP_SSH_KEY -o BatchMode=yes -o StrictHostKeyChecking=yes" \
        "$DEST" "$BETA_BACKUP_RSYNC_DEST" || { alert "backup $DEST made but the off-server copy FAILED"; exit 3; }
    date +%s > "$BETA_STATE/last-offsite-epoch"
    log "copied off-server to $BETA_BACKUP_RSYNC_DEST"
fi

# 5. retention. Unlabelled: daily 7 / weekly 4 / monthly 3 (backup_retention.py ignores every labelled directory).
#    Labelled: only pre-deploy ones beyond the newest 10 go; incident, pre-rollback, disaster are never pruned here.
BEANLOG_RETENTION_TZ=Asia/Singapore python3 "$BETA_HOME/deploy/backup_retention.py" prune "$BETA_BACKUP_DIR" --verify "$HERE/backup-verify.sh" \
    | grep -E '^(delete|UNVERIFIED)' | sed 's/^/retention: /' || true
ls -1d "$BETA_BACKUP_DIR"/beanlog-*Z-pre-deploy 2>/dev/null | sort | head -n -10 | while read -r old; do rm -rf -- "$old"; log "pruned $old"; done || true
echo "$DEST"
