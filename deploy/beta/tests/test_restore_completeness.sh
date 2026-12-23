#!/usr/bin/env bash
# photos-check.sh on temporary directories, and restore.sh drill and live end to end with a stub lib.sh and stub
# docker/age (no Docker, no root; needs jq). Its temporary directory is left under $TMPDIR.
#   bash deploy/beta/tests/test_restore_completeness.sh
set -uo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d "${TMPDIR:-/tmp}/beanlog-test.XXXXXX")" || exit 1
fails=0
check() { if eval "$2"; then echo "ok   $1"; else echo "FAIL $1"; fails=$((fails+1)); fi; }
stub() { { echo '#!/usr/bin/env bash'; cat; } > "$1"; chmod +x "$1"; }

A=ab00000000000000000000000000000a.jpg; B=cd00000000000000000000000000000b.png
D="$T/data"; mkdir -p "$D/photos/ab" "$D/photos/cd" "$D/feedback"
echo one > "$D/photos/ab/$A"; echo two > "$D/photos/cd/$B"; echo '{}' > "$D/feedback/feedback.jsonl"

# --- photos-check.sh: NUL-ended keys ----------------------------------------
keys() { [ $# -eq 0 ] || printf '%s\0' "$@"; }
photos() { sh "$SRC/photos-check.sh" "$D"; }
rejects() { local out; out="$(keys "$@" | photos)" && return 1; echo "$out" | grep -q "invalid storage key"; }
check "every file present passes" 'keys $A $B | photos >/dev/null'
check "no photo rows passes" 'keys | photos >/dev/null'
out="$(keys $A ee000000000000000000000000000000.jpg | photos)"; rc=$?
check "missing file fails with a message" '[ $rc -ne 0 ] && echo "$out" | grep -q "missing from photos/"'
check "blank key fails" 'rejects $A ""'
check "single blank key fails" 'rejects ""'
check "slash key fails" 'rejects "ab/$A"'
check "dot-prefixed key fails" 'rejects ".$A"'
check "two valid names joined by a newline fail" 'rejects "$A"$'\''\n'\''"$B"'
check "trailing newline fails" 'rejects "$A"$'\''\n'\'''
check "leading newline fails" 'rejects $'\''\n'\''"$A"'

# --- photos-check.sh: a symlink never stands in for a photo -------------------
linked() {   # linked DATA_DIR KEY : rejected as a missing file
    local out; out="$(keys "$2" | sh "$SRC/photos-check.sh" "$1")" && return 1; echo "$out" | grep -q "missing file:"; }
S="$T/links"; mkdir -p "$S/outside/ab" "$S/file/photos/ab" "$S/prefix/photos" "$S/root"
echo one > "$S/outside/ab/$A"
ln -s "$S/outside/ab/$A" "$S/file/photos/ab/$A"
ln -s "$S/outside/ab" "$S/prefix/photos/ab"
ln -s "$S/outside" "$S/root/photos"
check "symlinked photo file fails" 'linked "$S/file" $A'
check "symlinked prefix directory fails" 'linked "$S/prefix" $A'
check "symlinked photos directory fails" 'linked "$S/root" $A'

# --- restore.sh end to end --------------------------------------------------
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
        *storage_key*) case " $* " in *" -0 "*) cat "$KEYS" ;; *) echo "keys not NUL-delimited" >&2; return 1 ;; esac ;;
        *"count(*) from information_schema.tables"*) echo 0 ;;
        *alembic_version*) echo 0001 ;;
        *format*count*) printf 'coffee_photo|%s\nvisit_photo|0\n' "$(jq .table_counts.coffee_photo "$META")" ;;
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
        script="${2//cd \/data;/cd \"$DATA\";}"; shift 2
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
# metadata as written before this change: nothing new is required of an old backup
legacy="$(cd "$D" && find photos feedback -type f | sort | xargs sha256sum | sha256sum | cut -d" " -f1)"
metadata() {  # metadata PHOTO_ROWS
    printf '{"schema_revision":"0001","table_counts":{"coffee_photo":%s,"visit_photo":0},"files":{"count":3,"sha256_of_file_hashes":"%s"}}\n' "$1" "$legacy" > "$T/point/metadata.json"
}
: > "$T/key"
restore() {   # restore drill|live KEY... ; sets RC and OUT
    local mode="$1"; shift
    keys "$@" > "$T/keys"
    metadata "${ROWS:-$#}"
    OUT="$(env PATH="$T/bin:$PATH" BETA_STATE="$T" VOL_DATA=vol PG_DB=db PG_NAME=pg BETA_PG_IMAGE=img BETA_APP=app \
        KEYS="$T/keys" DATA="$D" bash "$T/beta/restore.sh" "$mode" "$T/point" --identity "$T/key" --yes 2>&1 </dev/null)"; RC=$?
}
for mode in drill live; do
    restore $mode $A $B
    check "$mode: legacy backup with every file present restores" '[ $RC -eq 0 ] && echo "$OUT" | grep -q "every photo row has its file (2 rows)"'
    restore $mode $A ee000000000000000000000000000000.jpg
    check "$mode: missing photo file fails" '[ $RC -ne 0 ] && echo "$OUT" | grep -q "missing file:"'
    for bad in "" "ab/$A" ".$A" "$A"$'\n'"$B"; do
        restore $mode "$bad"
        check "$mode: invalid key $(printf %q "$bad") fails" '[ $RC -ne 0 ] && echo "$OUT" | grep -q "invalid storage key"'
    done
done
mv "$D/photos/cd/$B" "$T/outside.png"; ln -s "$T/outside.png" "$D/photos/cd/$B"
for mode in drill live; do
    restore $mode $A $B
    check "$mode: symlinked photo file fails" '[ $RC -ne 0 ] && echo "$OUT" | grep -q "missing file:"'
done
rm "$D/photos/cd/$B"; mv "$T/outside.png" "$D/photos/cd/$B"
# fail closed: a short or empty key list, a silent helper and a failing key query
for mode in drill live; do
    ROWS=2 restore $mode $A
    check "$mode: fewer keys than recorded photo rows fails" '[ $RC -ne 0 ] && echo "$OUT" | grep -qi "photo files.*incomplete"'
    ROWS=2 restore $mode
    check "$mode: empty key list with recorded photo rows fails" '[ $RC -ne 0 ] && echo "$OUT" | grep -qi "photo files.*incomplete"'
    restore $mode
    check "$mode: backup without photo rows restores" '[ $RC -eq 0 ]'
done
cp "$T/beta/photos-check.sh" "$T/photos-check.orig"
echo 'exit 0' > "$T/beta/photos-check.sh"
restore drill $A
check "helper with no output fails" '[ $RC -ne 0 ] && echo "$OUT" | grep -q "could not check"'
echo 'exit 1' > "$T/beta/photos-check.sh"
restore live $A
check "failing helper fails" '[ $RC -ne 0 ] && echo "$OUT" | grep -q "could not check"'
cp "$T/photos-check.orig" "$T/beta/photos-check.sh"
mv "$T/beta/lib.sh" "$T/lib.orig"
sed 's/\*storage_key\*) .*;;$/*storage_key*) return 1 ;;/' "$T/lib.orig" > "$T/beta/lib.sh"
restore drill
check "failing key query fails" '[ $RC -ne 0 ] && echo "$OUT" | grep -q "PHOTO FILES INCOMPLETE"'
cp "$T/lib.orig" "$T/beta/lib.sh"
rm "$T/beta/photos-check.sh"
restore live $A
check "missing photos-check.sh fails restore before anything changes" '[ $RC -ne 0 ] && echo "$OUT" | grep -q "nothing changed"'

[ "$fails" -eq 0 ] || { echo "$fails check(s) failed"; exit 1; }
echo "all restore completeness checks passed"
