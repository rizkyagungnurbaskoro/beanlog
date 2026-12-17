#!/usr/bin/env bash
# Roll back to the previous release (the image recorded before the last deploy.sh).
#   rollback.sh                         code only. Refused when the last deploy changed the schema, because the
#                                       previous image refuses a newer schema and would stay down.
#   rollback.sh --restore --identity F  restore the pre-deploy backup of the last release (data written since is
#                                       LOST), then redeploy the previous image.
# Atlas's own rollback restores a container only and never data (atlas/docs/volumes.md); this script adds the data step.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
need_root; load_config; docker_guard
RESTORE=0; IDENT=""
while [ $# -gt 0 ]; do case "$1" in --restore) RESTORE=1; shift;; --identity) IDENT="$2"; shift 2;; *) die "usage: rollback.sh [--restore --identity FILE]";; esac; done
[ -s "$BETA_STATE/previous" ] || die "no previous release recorded"
prev="$(cat "$BETA_STATE/previous")"; cur="$(current_image)"
line="$(tail -1 "$BETA_STATE/releases.log")"
field() { printf '%s' "$line" | awk -F'\t' -v k="$1" '{for (i = 1; i <= NF; i++) if (index($i, k "=") == 1) print substr($i, length(k) + 2)}'; }
sch="$(field schema)"; backup="$(field backup)"
changed=0; [ "${sch%%>*}" != "${sch##*>}" ] && changed=1
docker image inspect "$prev" >/dev/null 2>&1 || die "previous image $prev is no longer on this host"
log "current $cur  ->  previous $prev   (schema ${sch:-unknown}, last backup ${backup:-none})"

if [ "$changed" -eq 1 ] && [ "$RESTORE" -eq 0 ]; then
    die "the last deploy changed the schema ($sch); $prev would refuse it. Use --restore --identity FILE (loses data written since), or fix forward."
fi
if [ "$RESTORE" -eq 1 ]; then
    [ -n "$IDENT" ] && [ -d "$backup" ] || die "need --identity FILE and an existing backup directory ($backup)"
    "$HERE/restore.sh" live "$backup" --identity "$IDENT" --yes --image "$prev"
    spec="$BETA_STATE/spec"; "$HERE/render-spec.sh" "$prev" > "$spec/atlas-beanlog-beta.json"
    atlasctl apps redeploy --file "$spec/atlas-beanlog-beta.json"
else
    spec="$BETA_STATE/spec"; "$HERE/render-spec.sh" "$prev" > "$spec/atlas-beanlog-beta.json"
    atlasctl apps redeploy --file "$spec/atlas-beanlog-beta.json"
fi
for _ in $(seq 1 30); do curl -fsS --max-time 5 -H "Host: $PUBLIC_HOST" http://127.0.0.1:8080/health/ready >/dev/null 2>&1 && break; sleep 2; done
curl -fsS --max-time 5 -H "Host: $PUBLIC_HOST" http://127.0.0.1:8080/health/ready >/dev/null || die "previous release is not ready; see docs/beta/operator-runbook.md"
printf '%s\n' "$prev" > "$BETA_STATE/current"; printf '%s\n' "$cur" > "$BETA_STATE/previous"
printf '%s\t%s\trollback-from=%s\tbackup=%s\tschema=%s\n' "$(date -u +%FT%TZ)" "$prev" "$cur" "${backup:-none}" "${sch:-unknown}" >> "$BETA_STATE/releases.log"
log "rolled back to $prev"
