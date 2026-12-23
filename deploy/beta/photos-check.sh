# Run by restore.sh inside a helper container (POSIX sh, BusyBox): photos-check.sh DATA_DIR
# A symlink (the file or a directory above it) counts as missing: the app never creates one.
# stdin: the storage_key of every restored photo row, each ended by a NUL byte. Fails when a row's file is not in
# photos/, or a key is blank, contains a slash or a control character (newlines included) or starts with a dot
# (the app never generates such a key).
set -eu
export LC_ALL=C
cd "$1"
tmp="$(mktemp "${TMPDIR:-/tmp}/keys.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
# one line per NUL-ended key; a newline inside a key becomes \001 and so never splits it into two keys
tr '\n\000' '\001\n' > "$tmp"
total=0; missing=0; invalid=0
while IFS= read -r k || [ -n "$k" ]; do
    total=$((total+1))
    case "$k" in   # blank: empty or only whitespace
        *[![:space:]]*) ;;
        *) invalid=$((invalid+1)); echo "invalid storage key: blank"; continue ;;
    esac
    case "$k" in
        *[[:cntrl:]]*) invalid=$((invalid+1)); echo "invalid storage key: contains a control character"; continue ;;
        */*|.*) invalid=$((invalid+1)); printf "invalid storage key: '%s'\n" "$k"; continue ;;
    esac
    p="$(printf '%.2s' "$k")"
    # -f follows symlinks: a link anywhere on the path could stand in for an absent photo with a file outside photos/
    [ -f "photos/$p/$k" ] && [ ! -L photos ] && [ ! -L "photos/$p" ] && [ ! -L "photos/$p/$k" ] || { missing=$((missing+1)); printf 'missing file: photos/%s/%s\n' "$p" "$k"; }
done < "$tmp"
if [ "$missing" -ne 0 ] || [ "$invalid" -ne 0 ]; then
    echo "$missing photo row(s) reference a file missing from photos/, $invalid have an invalid storage key"
    exit 1
fi
echo "every photo row has its file ($total rows)"
