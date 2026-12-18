#!/usr/bin/env bash
# Deploy (or redeploy) a BeanLog image. Order is fixed and every step that can lose data is gated:
#   1. stop the app    one writer at a time, and nothing can be written between the backup and the migration
#                      (costs about 10-30 s of downtime; the alternative, backing up first, leaves a window of lost writes)
#   2. backup gate     an encrypted backup of the current state must succeed (finding DB-2); it is the rollback point
#   3. migrate         one-shot owner container, only with the backup confirmed (transactional; a failure changes nothing)
#   4. atlas deploy    secret-free spec rendered from /etc/beanlog/beta.env
#   5. verify          readiness through the Atlas proxy AND through HTTPS; records the release for rollback.sh
# Every outcome after step 1 is appended to /var/lib/beanlog/releases.log (ok or FAILED, with the gate backup and the
# schema before>after), so rollback.sh always acts on what really happened, including set -e exits.
#   deploy.sh IMAGE [--skip-backup-first-install]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
need_root; load_config; docker_guard
acquire_lock
IMAGE="${1:?usage: deploy.sh IMAGE}"
docker image inspect "$IMAGE" >/dev/null 2>&1 || die "image $IMAGE not found (build-image.sh)"
docker exec "$PG_NAME" pg_isready -q -U postgres || die "PostgreSQL is not running (pg-init.sh)"
atlasctl apps list >/dev/null || die "Atlas controller unreachable (systemctl status atlas-controller)"
sub="$(docker network inspect "$NETWORK" --format '{{range .IPAM.Config}}{{.Subnet}}{{end}}')"
[ "$sub" = "$BETA_NETWORK_SUBNET" ] || die "$NETWORK subnet $sub != $BETA_NETWORK_SUBNET: forwarded-address trust would be wrong"

rev() { pg_psql -d "$PG_DB" -At -c 'select version_num from alembic_version' 2>/dev/null | head -1 || true; }
exists=0; atlasctl apps inspect "$BETA_APP" >/dev/null 2>&1 && exists=1
before="$(rev)"; previous="$(current_image)"; backup=none; phase=pre
record() {   # record RESULT SCHEMA_AFTER
    printf '%s\t%s\tresult=%s\tprev=%s\tbackup=%s\tschema=%s>%s\n' "$(date -u +%FT%TZ)" "$IMAGE" "$1" "${previous:-none}" "$backup" "${before:-empty}" "${2:-empty}" >> "$BETA_STATE/releases.log"
}
on_exit() {
    local rc=$?; trap - EXIT
    if [ "$rc" -ne 0 ] && [ "$phase" != pre ]; then
        local now; now="$(rev)"; now="${now:-unknown}"
        record FAILED "$now"
        log "FAILED in phase '$phase' (schema ${before:-empty} -> $now); recorded in releases.log with backup $backup"
        # Before the schema could change the old container can simply come back.
        if [ "$phase" = stopped ] || [ "$phase" = gated ] || { [ "$phase" = migrating ] && [ "$now" = "${before:-empty}" ]; }; then
            { [ "$exists" -eq 1 ] && atlasctl apps start "$BETA_APP" >/dev/null 2>&1 && log "previous container started again"; } || true
        fi
        log "Next: $HERE/rollback.sh$([ "$now" != "${before:-empty}" ] && echo ' --restore --identity KEY (the schema changed)')"
    fi
    exit "$rc"
}
trap on_exit EXIT

# 1. stop
if [ "$exists" -eq 1 ]; then atlasctl apps stop "$BETA_APP" >/dev/null; phase=stopped; log "app stopped (no writes from here on)"; else phase=stopped; fi

# 2. backup gate
if [ "${2:-}" = "--skip-backup-first-install" ] && [ -z "$before" ]; then
    log "first install, empty database: no backup to take"
else
    gate="$("$HERE/backup.sh" --label pre-deploy | tail -1)" || die "backup gate failed; the schema was not touched"
    "$HERE/backup-verify.sh" "$gate" >/dev/null || die "the gate backup does not verify"
    backup="$gate"
fi
phase=gated; log "backup gate passed: $backup"

# 3. migrate
conf=(); [ -n "$before" ] && conf=(--confirmed-backup)
phase=migrating
"$HERE/migrate.sh" "$IMAGE" "${conf[@]}" || die "migration failed and was rolled back; schema still ${before:-empty}"
after="$(rev)"; phase=migrated

# 4. deploy
spec="$BETA_STATE/spec"; install -d -m 0750 "$spec"
"$HERE/render-spec.sh" "$IMAGE" > "$spec/atlas-beanlog-beta.json"
if [ "$exists" -eq 1 ]; then atlasctl apps redeploy --file "$spec/atlas-beanlog-beta.json"
else atlasctl apps deploy --file "$spec/atlas-beanlog-beta.json"; fi
phase=deployed

# 5. verify through both hops
ok=0
proxy_url="$(atlas_proxy_url)"
for _ in $(seq 1 30); do
    if curl -fsS --max-time 5 -H "Host: $PUBLIC_HOST" "$proxy_url/health/ready" >/dev/null 2>&1; then ok=1; break; fi; sleep 2
done
[ "$ok" -eq 1 ] || die "NOT READY through the Atlas proxy (schema ${before:-empty} -> $after)"
if [ "$BETA_TLS" = internal ]; then CA=(--cacert "$(caddy_root_ca)"); else CA=(); fi
https_local "${CA[@]}" -f "https://$PUBLIC_HOST/health/ready" >/dev/null || die "ready behind Atlas but the HTTPS ingress failed (systemctl status caddy)"

printf '%s\n' "$IMAGE" > "$BETA_STATE/current"
[ -z "$previous" ] || [ "$previous" = "$IMAGE" ] || printf '%s\n' "$previous" > "$BETA_STATE/previous"
record ok "$after"
trap - EXIT
log "deployed $IMAGE (schema ${before:-empty} -> $after). Health: https://$PUBLIC_HOST/health/ready"
