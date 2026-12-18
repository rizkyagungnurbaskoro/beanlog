#!/usr/bin/env bash
# Roll back according to the LAST line of /var/lib/beanlog/releases.log (what really happened, ok or FAILED):
#   target image = its prev=  ; data restore point = its backup= (taken just before that action) ; schema = its before>after
#   rollback.sh                         code only. Refused when that action changed (or may have changed) the schema:
#                                       the target image would refuse a newer schema and stay down.
#   rollback.sh --restore --identity F  first takes a safety backup of the CURRENT state (label pre-rollback), then restores
#                                       the recorded backup (everything written since is lost) and redeploys the target.
# The rollback is itself recorded (result=ROLLBACK, prev = the image just left, backup = the safety backup), so running
# rollback.sh again correctly goes back the other way. Atlas's own rollback restores a container only, never data.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
need_root; load_config; docker_guard
acquire_lock
RESTORE=0; IDENT=""
while [ $# -gt 0 ]; do case "$1" in --restore) RESTORE=1; shift;; --identity) IDENT="$2"; shift 2;; *) die "usage: rollback.sh [--restore --identity FILE]";; esac; done
LOG="$BETA_STATE/releases.log"
[ -s "$LOG" ] || die "no release recorded"
line="$(tail -1 "$LOG")"
field() { printf '%s' "$line" | awk -F'\t' -v k="$1" '{for (i = 1; i <= NF; i++) if (index($i, k "=") == 1) print substr($i, length(k) + 2)}'; }
running_rec="$(printf '%s' "$line" | cut -f2)"; result="$(field result)"; target="$(field prev)"; backup="$(field backup)"; sch="$(field schema)"
[ -n "$target" ] && [ "$target" != none ] || die "the last record has no previous release to go back to"
docker image inspect "$target" >/dev/null 2>&1 || die "target image $target is no longer on this host"
sb="${sch%%>*}"; sa="${sch##*>}"
changed=0; { [ "$sb" != "$sa" ] || [ "$sa" = unknown ]; } && changed=1
log "last record: $result of $running_rec; going back to $target (schema $sch, restore point ${backup:-none})"

if [ "$changed" -eq 1 ] && [ "$RESTORE" -eq 0 ]; then
    die "that action changed the schema ($sch); $target would refuse it. Use --restore --identity FILE (loses data written since), or fix forward."
fi
before_now="$(pg_psql -d "$PG_DB" -At -c 'select version_num from alembic_version' 2>/dev/null | head -1 || true)"
newbackup="$backup"
if [ "$RESTORE" -eq 1 ]; then
    [ -f "$IDENT" ] || die "--identity FILE is required"
    [ -n "$backup" ] && [ "$backup" != none ] && [ -d "$backup" ] || die "no usable restore point recorded ($backup)"
    newbackup="$("$HERE/backup.sh" --label pre-rollback | tail -1)" || die "could not take the safety backup of the current state; nothing changed"
    log "safety backup of the current state: $newbackup"
    "$HERE/restore.sh" live "$backup" --identity "$IDENT" --yes --image "$target"
else
    atlasctl apps stop "$BETA_APP" >/dev/null 2>&1 || true
fi
after_now="$(pg_psql -d "$PG_DB" -At -c 'select version_num from alembic_version' 2>/dev/null | head -1 || true)"
spec="$BETA_STATE/spec"; install -d -m 0750 "$spec"
"$HERE/render-spec.sh" "$target" > "$spec/atlas-beanlog-beta.json"
if atlasctl apps inspect "$BETA_APP" >/dev/null 2>&1; then atlasctl apps redeploy --file "$spec/atlas-beanlog-beta.json"
else atlasctl apps deploy --file "$spec/atlas-beanlog-beta.json"; fi
proxy_url="$(atlas_proxy_url)"
for _ in $(seq 1 30); do curl -fsS --max-time 5 -H "Host: $PUBLIC_HOST" "$proxy_url/health/ready" >/dev/null 2>&1 && break; sleep 2; done
curl -fsS --max-time 5 -H "Host: $PUBLIC_HOST" "$proxy_url/health/ready" >/dev/null || die "target release is not ready; see docs/beta/incident-response.md"
printf '%s\n' "$target" > "$BETA_STATE/current"; printf '%s\n' "$running_rec" > "$BETA_STATE/previous"
# prev = the image just left; backup = the state just before THIS rollback; schema = what this rollback did
printf '%s\t%s\tresult=ROLLBACK\tprev=%s\tbackup=%s\tschema=%s>%s\n' "$(date -u +%FT%TZ)" "$target" "$running_rec" "$newbackup" "${before_now:-unknown}" "${after_now:-unknown}" >> "$LOG"
log "rolled back to $target (schema ${before_now:-unknown} -> ${after_now:-unknown})"
