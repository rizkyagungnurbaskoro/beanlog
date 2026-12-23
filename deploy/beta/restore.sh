#!/usr/bin/env bash
# Restore from an encrypted backup. The age PRIVATE key (identity file) is supplied by the operator for the
# duration of the command only (put it on a tmpfs such as /dev/shm and delete it afterwards).
#   restore.sh drill DIR --identity FILE                restore into a scratch database and volume, compare with
#                                                       the recorded counts, then remove them. Touches nothing live.
#   restore.sh live  DIR --identity FILE --yes [--image IMAGE]
#                                                       stop the app, move the current database and photos aside,
#                                                       restore, revoke all sessions (pg_post_restore), leave the app
#                                                       STOPPED: start it with deploy.sh or `atlas apps start`.
# The archive records the owner of every object. It is restored by the cluster administrator (postgres) WITHOUT
# --no-owner, so the identity functions keep beanlog_identity as their owner; pg_post_restore and the startup
# preflight refuse a database where they do not. That needs the four roles to exist first: ensure_roles (lib.sh)
# creates or verifies them before anything is touched. Nothing restored may stay owned by the administrator.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
need_root; load_config; docker_guard
# Run in a helper container as "sh -c <text>": a missing file would be an empty script that succeeds.
[ -r "$HERE/photos-check.sh" ] && [ -s "$HERE/photos-check.sh" ] || die "$HERE/photos-check.sh is missing or unreadable; nothing changed"
acquire_lock
umask 077
MODE="${1:-}"; DIR="${2:-}"; shift 2 || die "usage: restore.sh drill|live DIR --identity FILE [--yes] [--image IMAGE]"
IDENT=""; YES=0; IMAGE="$(current_image)"
while [ $# -gt 0 ]; do case "$1" in
    --identity) IDENT="$2"; shift 2;; --yes) YES=1; shift;; --image) IMAGE="$2"; shift 2;; *) die "unknown option $1";; esac; done
[ -f "$IDENT" ] || die "--identity FILE is required"
[ -n "$IMAGE" ] || die "no current image recorded; pass --image"
docker image inspect "$IMAGE" >/dev/null || die "image $IMAGE not found"
"$HERE/backup-verify.sh" "$DIR"
META="$DIR/metadata.json"
TS="$(date -u +%s)"   # lowercase digits only: safe inside unquoted SQL identifiers
# The roles are ensured while the app still runs, so a cluster with missing or different roles stops here, before
# the live database is moved aside or a scratch database is created.
ensure_roles

create_db() {   # create_db NAME : empty database with the project's ownership/grants (same SQL as the bootstrap)
    local name="$1"
    pg_psql -d postgres -c "CREATE DATABASE $name OWNER beanlog_owner ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C.UTF-8' TEMPLATE template0" \
        -c "REVOKE ALL ON DATABASE $name FROM PUBLIC" -c "GRANT CONNECT ON DATABASE $name TO beanlog_app, beanlog_maint"
    pg_psql -d "$name" -c "REVOKE ALL ON SCHEMA public FROM PUBLIC" -c "ALTER SCHEMA public OWNER TO beanlog_owner" \
        -c "GRANT USAGE ON SCHEMA public TO beanlog_app, beanlog_maint"
}
restore_db() {  # restore_db NAME : decrypt straight into pg_restore (no plaintext on disk), every object with its recorded owner
    age -d -i "$IDENT" "$DIR/db.dump.age" | docker exec -i "$PG_NAME" pg_restore -U postgres -d "$1" \
        --exit-on-error --single-transaction
}
foreign_owners() {   # foreign_owners NAME : objects in NAME not owned by beanlog_owner or beanlog_identity (one line each)
    pg_psql -d "$1" -At <<'SQL'
SELECT 'table ' || c.relname || ' is owned by ' || pg_get_userbyid(c.relowner) FROM pg_class c
 WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f')
   AND pg_get_userbyid(c.relowner) NOT IN ('beanlog_owner', 'beanlog_identity')
UNION ALL
SELECT 'function ' || p.proname || ' is owned by ' || pg_get_userbyid(p.proowner) FROM pg_proc p
 WHERE p.pronamespace = 'public'::regnamespace
   AND pg_get_userbyid(p.proowner) NOT IN ('beanlog_owner', 'beanlog_identity')
UNION ALL
SELECT 'type ' || t.typname || ' is owned by ' || pg_get_userbyid(t.typowner) FROM pg_type t
 WHERE t.typnamespace = 'public'::regnamespace AND t.typtype IN ('e', 'd')
   AND pg_get_userbyid(t.typowner) NOT IN ('beanlog_owner', 'beanlog_identity')
UNION ALL
SELECT 'schema public is owned by ' || pg_get_userbyid(n.nspowner) FROM pg_namespace n
 WHERE n.nspname = 'public' AND pg_get_userbyid(n.nspowner) <> 'beanlog_owner'
SQL
}
restore_files() {  # restore_files VOLUME : untar into the volume as uid 10001
    age -d -i "$IDENT" "$DIR/files.tar.age" | docker run --rm -i --network none --user 10001:10001 --read-only --cap-drop ALL --log-driver none \
        -v "$1:/data" --entrypoint tar "$BETA_PG_IMAGE" -x -C /data -f -
}
live_counts() {  # live_counts NAME : "table|count" lines
    printf "%s \\gexec\n" "select format('select %L, count(*) from %I', table_name, table_name) from information_schema.tables where table_schema='public' and table_type='BASE TABLE' order by table_name" \
        | pg_psql -d "$1" -At -F '|' | grep -v '^$'
}
compare_counts() {  # compare_counts NAME : exit 1 on any difference from metadata.json
    local want got
    want="$(jq -r '.table_counts|to_entries|sort_by(.key)|.[]|"\(.key)|\(.value)"' "$META")"
    got="$(live_counts "$1" | sort)"
    [ "$(printf '%s\n' "$want" | sort)" = "$got" ] || { diff <(printf '%s\n' "$want" | sort) <(printf '%s\n' "$got") >&2 || true; return 1; }
}
files_digest() {
    docker run --rm --network none --user 10001:10001 --read-only --cap-drop ALL --log-driver none -v "$1:/data:ro" --entrypoint sh "$BETA_PG_IMAGE" \
        -c 'cd /data; n=$(find photos feedback -type f 2>/dev/null | wc -l); d=$(find photos feedback -type f 2>/dev/null | sort | xargs -r sha256sum | sha256sum | cut -d" " -f1); echo "$n $d"'
}
photo_keys() {  # photo_keys NAME : storage_key of every photo row in database NAME, each ended by a NUL byte (-0)
    printf '%s \\gexec\n' "select format('select storage_key from %I', table_name) from information_schema.tables where table_schema='public' and table_name in ('coffee_photo','visit_photo')" \
        | pg_psql -d "$1" -At -0
}
# Prints the report. Succeeds only when every restored photo row has its file AND as many keys were checked as the
# backup records photo rows: a failed helper, no output or a short key list is a failure.
check_photos() {  # check_photos NAME VOLUME
    local script rows report
    script="$(cat "$HERE/photos-check.sh")" && [ -n "$script" ] || return 1
    rows="$(jq -er '.table_counts | (.coffee_photo // 0) + (.visit_photo // 0)' "$META")" || return 1
    report="$(photo_keys "$1" | docker run --rm -i --network none --user 10001:10001 --read-only --tmpfs /tmp:rw,size=32m --cap-drop ALL --log-driver none \
        -v "$2:/data:ro" --entrypoint sh "$BETA_PG_IMAGE" -c "$script" photos-check /data)" || { printf '%s\n' "$report"; return 1; }
    printf '%s\n' "$report"
    [ "$report" = "every photo row has its file ($rows rows)" ]
}

case "$MODE" in
drill)
    DB="beanlog_drill_$TS"; VOL="beanlog-drill-$TS"; fail=0
    cleanup() { pg_psql -d postgres -c "DROP DATABASE IF EXISTS $DB WITH (FORCE)" >/dev/null 2>&1 || true
                docker volume rm "$VOL" >/dev/null 2>&1 || true; }
    trap cleanup EXIT
    log "drill: scratch database $DB and volume $VOL (live data untouched)"
    create_db "$DB"
    restore_db "$DB"
    foreign="$(foreign_owners "$DB")"
    [ -z "$foreign" ] && log "drill: every object is owned by beanlog_owner or beanlog_identity, as recorded in the backup" \
        || { log "drill: OBJECTS WITH ANOTHER OWNER: $(printf '%s; ' "$foreign")"; fail=1; }
    compare_counts "$DB" && log "drill: every table row count equals the backup's recorded count ($(jq '.table_counts|length' "$META") tables)" \
        || { log "drill: ROW COUNT MISMATCH"; fail=1; }
    rev="$(pg_psql -d "$DB" -At -c 'select version_num from alembic_version')"
    [ "$rev" = "$(jq -r .schema_revision "$META")" ] && log "drill: schema revision $rev matches" || { log "drill: schema revision differs"; fail=1; }
    docker volume create --label beanlog.drill=1 "$VOL" >/dev/null
    docker run --rm --network none --user 0:0 --cap-drop ALL --cap-add CHOWN -v "$VOL:/data" --entrypoint sh "$BETA_PG_IMAGE" -c 'chown 10001:10001 /data'
    restore_files "$VOL"
    want="$(jq -r '"\(.files.count) \(.files.sha256_of_file_hashes)"' "$META")"; got="$(files_digest "$VOL")"
    [ "$want" = "$got" ] && log "drill: files restored: count and content digest match (${want%% *} files)" || { log "drill: FILES DIFFER ($want vs $got)"; fail=1; }
    if report="$(check_photos "$DB" "$VOL")"; then log "drill: $report"
    else log "drill: PHOTO FILES INCOMPLETE: ${report:-could not check the restored photo rows}"; fail=1; fi
    oneshot admin "$IMAGE" --db "$DB" -- -m app.ops.pg_post_restore --check >/dev/null \
        && log "drill: pg_post_restore --check passed (revision, objects, runtime role cannot bypass RLS, ledgers non-negative)" \
        || { log "drill: pg_post_restore --check FAILED"; fail=1; }
    [ "$fail" -eq 0 ] && { log "DRILL OK $DIR"; date +%s > "$BETA_STATE/last-drill-epoch"; } || { log "DRILL FAILED $DIR"; exit 1; }
    ;;
live)
    [ "$YES" -eq 1 ] || die "live restore replaces the running data: add --yes"
    log "live restore from $DIR"
    atlasctl apps stop "$BETA_APP" >/dev/null 2>&1 && log "app stopped" || log "app not running (fresh server?)"
    has_schema="$(pg_psql -d "$PG_DB" -At -c "select count(*) from information_schema.tables where table_schema='public'" 2>/dev/null || echo missing)"
    if [ "$has_schema" = missing ]; then
        create_db "$PG_DB"
    elif [ "$has_schema" != 0 ]; then
        old="${PG_DB}_pre_restore_$TS"
        pg_psql -d postgres -c "ALTER DATABASE $PG_DB RENAME TO $old" -c "SELECT 1" >/dev/null 2>&1 \
            || { pg_psql -d postgres -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='$PG_DB' AND pid<>pg_backend_pid()" >/dev/null
                 pg_psql -d postgres -c "ALTER DATABASE $PG_DB RENAME TO $old"; }
        log "previous database kept as $old (drop it once the restore is accepted)"
        create_db "$PG_DB"
    fi
    # From the moment the restored data is in place, sessions of the OLD database must never be honoured: pg_post_restore
    # (revoke sessions and refresh tokens, expire invites, reset throttles) always runs before anything can start the
    # A mismatch, a failed pg_post_restore included, is reported loudly AFTER that and fails the command.
    post_done=0
    finish_post() { [ "$post_done" -eq 1 ] && return 0; post_done=1
        # pg_post_restore is also the only check that the bl_* functions are owned by beanlog_identity. Its failure
        # is reported and returned to the caller; the EXIT trap keeps the exit status of the error that caused it.
        oneshot admin "$IMAGE" -- -m app.ops.pg_post_restore && return 0
        log "ERROR: pg_post_restore FAILED: the restored database is not verified (revision, objects, identity function ownership, ledgers). Do NOT start the app; run it by hand (ops.sh admin ... / restore.sh)"
        return 1; }
    trap 'rc=$?; [ $rc -ne 0 ] && { finish_post || true; }; exit $rc' EXIT
    restore_db "$PG_DB"
    docker run --rm --network none --user 10001:10001 --read-only --cap-drop ALL --log-driver none -v "$VOL_DATA:/data" --entrypoint sh "$BETA_PG_IMAGE" \
        -c "cd /data; for d in photos feedback; do [ -e \$d ] && mv \$d \$d.pre-restore-$TS; done; true"
    restore_files "$VOL_DATA"
    mismatch=0
    foreign="$(foreign_owners "$PG_DB")"
    [ -z "$foreign" ] || { log "ERROR: restored objects are not owned by the BeanLog roles: $(printf '%s; ' "$foreign")"; mismatch=1; }
    compare_counts "$PG_DB" && log "row counts equal the backup's recorded counts" || mismatch=1
    want="$(jq -r '"\(.files.count) \(.files.sha256_of_file_hashes)"' "$META")"; got="$(files_digest "$VOL_DATA")"
    [ "$want" = "$got" ] || { log "ERROR: restored files differ from the backup ($want vs $got)"; mismatch=1; }
    if report="$(check_photos "$PG_DB" "$VOL_DATA")"; then log "$report"
    else log "ERROR: restored photo files are incomplete: ${report:-could not check the restored photo rows}"; mismatch=1; fi
    finish_post || mismatch=1
    trap - EXIT
    if [ "$mismatch" -ne 0 ]; then
        log "ERROR: RESTORE VERIFICATION FAILED (row counts, files, photos, object ownership or pg_post_restore). Sessions were revoked and the app is STOPPED. Do not start it; investigate or restore another backup."
        exit 1
    fi
    log "restore complete; every session was revoked. The app is STOPPED: run deploy.sh <image> (or atlas apps start)."
    ;;
*) die "usage: restore.sh drill|live DIR --identity FILE" ;;
esac
