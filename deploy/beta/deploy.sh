#!/usr/bin/env bash
# Deploy (or redeploy) a BeanLog image. Order is fixed and every step that can lose data is gated:
#   1. backup gate     encrypted backup of the current state must succeed (finding DB-2); it is the rollback point
#   2. stop the app    one writer at a time; a failed run leaves the previous container stopped, never half-migrated
#   3. migrate         one-shot owner container, only with the backup confirmed (transactional; a failure changes nothing)
#   4. atlas deploy    secret-free spec rendered from /etc/beanlog/beta.env
#   5. verify          readiness through the Atlas proxy AND through HTTPS; records the release for rollback.sh
#   deploy.sh IMAGE [--skip-backup-first-install]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
need_root; load_config; docker_guard
IMAGE="${1:?usage: deploy.sh IMAGE}"
docker image inspect "$IMAGE" >/dev/null 2>&1 || die "image $IMAGE not found (build-image.sh)"
docker exec "$PG_NAME" pg_isready -q -U postgres || die "PostgreSQL is not running (pg-init.sh)"
atlasctl apps list >/dev/null || die "Atlas controller unreachable (systemctl status atlas-controller)"
sub="$(docker network inspect "$NETWORK" --format '{{range .IPAM.Config}}{{.Subnet}}{{end}}')"
[ "$sub" = "$BETA_NETWORK_SUBNET" ] || die "$NETWORK subnet $sub != $BETA_NETWORK_SUBNET: forwarded-address trust would be wrong"

rev() { pg_psql -d "$PG_DB" -At -c 'select version_num from alembic_version' 2>/dev/null | head -1 || true; }
exists=0; atlasctl apps inspect "$BETA_APP" >/dev/null 2>&1 && exists=1
before="$(rev)"; previous="$(current_image)"

# 1. backup gate
if [ "${2:-}" = "--skip-backup-first-install" ] && [ -z "$before" ]; then
    log "first install, empty database: no backup to take"; backup=none
else
    backup="$("$HERE/backup.sh" --label pre-deploy | tail -1)" || die "backup gate failed; nothing was changed"
    "$HERE/backup-verify.sh" "$backup" >/dev/null
fi
log "backup gate passed: $backup"

# 2. stop
restart_old() { [ "$exists" -eq 1 ] && atlasctl apps start "$BETA_APP" >/dev/null 2>&1 && log "previous container started again" || true; }
[ "$exists" -eq 1 ] && { atlasctl apps stop "$BETA_APP" >/dev/null; log "app stopped for the migration"; }

# 3. migrate
conf=(); [ -n "$before" ] && conf=(--confirmed-backup)
if ! "$HERE/migrate.sh" "$IMAGE" "${conf[@]}"; then
    restart_old; die "migration failed and was rolled back; schema still ${before:-empty}. Nothing else changed"
fi
after="$(rev)"

# 4. deploy
spec="$BETA_STATE/spec"; install -d -m 0750 "$spec"
"$HERE/render-spec.sh" "$IMAGE" > "$spec/atlas-beanlog-beta.json"
if [ "$exists" -eq 1 ]; then atlasctl apps redeploy --file "$spec/atlas-beanlog-beta.json"
else atlasctl apps deploy --file "$spec/atlas-beanlog-beta.json"; fi

# 5. verify through both hops
ok=0
for _ in $(seq 1 30); do
    if curl -fsS --max-time 5 -H "Host: $PUBLIC_HOST" http://127.0.0.1:8080/health/ready >/dev/null 2>&1; then ok=1; break; fi; sleep 2
done
[ "$ok" -eq 1 ] || { log "NOT READY through the Atlas proxy. Schema: ${before:-empty} -> $after."
    log "Rollback: $HERE/rollback.sh   (data restore needed if the schema changed)"; exit 1; }
if [ "$BETA_TLS" = internal ]; then CA=(--cacert "$(caddy_root_ca)"); else CA=(); fi
https_local "${CA[@]}" -f "https://$PUBLIC_HOST/health/ready" >/dev/null || { log "ready behind Atlas but HTTPS ingress failed (systemctl status caddy)"; exit 1; }

printf '%s\n' "$IMAGE" > "$BETA_STATE/current"
[ -z "$previous" ] || [ "$previous" = "$IMAGE" ] || printf '%s\n' "$previous" > "$BETA_STATE/previous"
printf '%s\t%s\tprev=%s\tbackup=%s\tschema=%s>%s\n' "$(date -u +%FT%TZ)" "$IMAGE" "${previous:-none}" "$backup" "${before:-empty}" "$after" >> "$BETA_STATE/releases.log"
log "deployed $IMAGE (schema ${before:-empty} -> $after). Health: https://$PUBLIC_HOST/health/ready"
