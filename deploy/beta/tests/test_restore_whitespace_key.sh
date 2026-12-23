#!/usr/bin/env bash
# A storage key made only of whitespace is blank: restore.sh drill and live must reject it, with a stub lib.sh and
# stub docker/age (no Docker, no root; needs jq). Its temporary directory is left under $TMPDIR.
#   bash deploy/beta/tests/test_restore_whitespace_key.sh
set -uo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d "${TMPDIR:-/tmp}/beanlog-test.XXXXXX")" || exit 1
fails=0
check() { if eval "$2"; then echo "ok   $1"; else echo "FAIL $1"; fails=$((fails+1)); fi; }
stub() { { echo '#!/usr/bin/env bash'; cat; } > "$1"; chmod +x "$1"; }

A=ab00000000000000000000000000000a.jpg
BLANKS=(" " "   " $'\t' $'\t\t' $' \t ')
D="$T/data"; mkdir -p "$D/photos/ab" "$D/feedback"
echo one > "$D/photos/ab/$A"
C="$T/clean"; cp -R "$D" "$C"   # for files_digest, which splits names on whitespace
# a file exists for every blank key, so only the blank rule can reject it
for k in "${BLANKS[@]}"; do p="$(printf '%.2s' "$k")"; mkdir -p "$D/photos/$p"; echo x > "$D/photos/$p/$k"; done

mkdir -p "$T/bin" "$T/beta" "$T/point"
cp "$SRC/restore.sh" "$SRC/photos-check.sh" "$T/beta/"
stub "$T/beta/backup-verify.sh" <<'S'
exit 0
S
cat > "$T/beta/lib.sh" <<'S'
need_root() { :; }; load_config() { :; }; docker_guard() { :; }; acquire_lock() { :; }; ensure_roles() { :; }
current_image() { echo img; }; oneshot() { :; }; atlasctl() { :; }
log() { echo "$*"; }; die() { echo "$*" >&2; exit 1; }
pg_psql() {
    local sql=""
    case " $* " in *" -c "*) sql="$*" ;; *) sql="$(cat) $*" ;; esac
    case "$sql" in
        *storage_key*) cat "$KEYS" ;;
        *"count(*) from information_schema.tables"*) echo 0 ;;
        *alembic_version*) echo 0001 ;;
        *format*count*) echo "coffee_photo|1" ;;
    esac
}
S
stub "$T/bin/docker" <<'S'
case "$*" in
    "image inspect "*|"volume "*) ;;
    "exec -i "*pg_restore*) cat >/dev/null ;;
    *"--entrypoint tar "*) cat >/dev/null ;;
    *"--user 0:0"*|*".pre-restore-"*) ;;
    "run "*)
        while [ "$1" != -c ]; do shift; done
        script="${2//cd \/data;/cd \"$CLEAN\";}"; shift 2
        [ $# -gt 0 ] || exec sh -c "$script"   # files_digest: /data is written into the script
        exec sh -c "$script" "$1" "$DATA" ;;   # photos-check: NAME /data
    *) echo "unexpected docker $*" >&2; exit 1 ;;
esac
S
stub "$T/bin/wc" <<'S'
/usr/bin/wc "$@" | tr -d ' '   # macOS pads the count; the container's BusyBox wc does not
S
stub "$T/bin/age" <<'S'
exit 0
S
digest="$(cd "$C" && find photos feedback -type f | sort | xargs -r sha256sum | sha256sum | cut -d" " -f1)"
count="$(cd "$C" && find photos feedback -type f | wc -l | tr -d ' ')"
printf '{"schema_revision":"0001","table_counts":{"coffee_photo":1},"files":{"count":%s,"sha256_of_file_hashes":"%s"}}\n' \
    "$count" "$digest" > "$T/point/metadata.json"
: > "$T/key"
restore() {   # restore drill|live KEY ; sets RC and OUT
    printf '%s\0' "$2" > "$T/keys"
    OUT="$(env PATH="$T/bin:$PATH" BETA_STATE="$T" VOL_DATA=vol PG_DB=db PG_NAME=pg BETA_PG_IMAGE=img BETA_APP=app \
        KEYS="$T/keys" DATA="$D" CLEAN="$C" bash "$T/beta/restore.sh" "$1" "$T/point" --identity "$T/key" --yes 2>&1 </dev/null)"; RC=$?
}
for mode in drill live; do
    restore $mode "$A"
    check "$mode: a valid key restores" '[ $RC -eq 0 ]'
    for k in "${BLANKS[@]}"; do
        restore $mode "$k"
        check "$mode: whitespace key $(printf %q "$k") is rejected as blank" \
            '[ $RC -ne 0 ] && echo "$OUT" | grep -q "invalid storage key: blank"'
    done
done

[ "$fails" -eq 0 ] || { echo "$fails check(s) failed"; exit 1; }
echo "all whitespace key checks passed"
