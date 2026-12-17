#!/usr/bin/env bash
# Create (idempotently) the private PostgreSQL for the beta: network, volumes, container, roles, database.
#   pg-init.sh IMAGE        IMAGE = the BeanLog image (it prints the role/database bootstrap SQL)
# - PostgreSQL runs as the plain container beanlog-pg on atlas-network ONLY: no published port, TLS with a
#   private CA, scram-sha-256, three separate roles (owner / runtime / maintenance), fsync on.
# - It is deliberately not an Atlas app (finding A-4: Atlas has no database type and no stop timeout);
#   Docker's restart policy brings it back after a reboot, --stop-timeout 60 lets it checkpoint (A-5).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
need_root; load_config; docker_guard
IMAGE="${1:?usage: pg-init.sh BEANLOG_IMAGE}"
docker image inspect "$IMAGE" >/dev/null || die "image $IMAGE not found (build-image.sh first)"

ensure_data_volume() {
    docker volume inspect "$VOL_DATA" >/dev/null 2>&1 \
        || docker volume create --label atlas.managed=true --label "atlas.app=$BETA_APP" "$VOL_DATA" >/dev/null
    docker run --rm --network none --user 0:0 --cap-drop ALL --cap-add CHOWN --cap-add FOWNER --cap-add DAC_OVERRIDE \
        -v "$VOL_DATA:/data" --entrypoint sh "$BETA_PG_IMAGE" -c 'chown 10001:10001 /data && chmod 0750 /data'
}

ensure_secrets_volume() {
    docker volume inspect "$VOL_SECRETS" >/dev/null 2>&1 || docker volume create --driver local \
        --opt type=none --opt o=bind --opt "device=$SECRETS/app" \
        --label atlas.managed=true --label "atlas.app=$BETA_APP" "$VOL_SECRETS" >/dev/null
}

ensure_network
docker image inspect "$BETA_PG_IMAGE" >/dev/null 2>&1 || docker pull -q "$BETA_PG_IMAGE" >/dev/null
mkdir -p "$BETA_STATE"
docker run --rm --entrypoint id "$BETA_PG_IMAGE" -u postgres > "$BETA_STATE/pg-uid"
"$HERE/secrets.sh" init
ensure_data_volume
ensure_secrets_volume
docker volume inspect "$VOL_PG" >/dev/null 2>&1 || docker volume create --label beanlog.role=pg "$VOL_PG" >/dev/null

if ! docker inspect "$PG_NAME" >/dev/null 2>&1; then
    docker run -d --name "$PG_NAME" --network "$NETWORK" --restart unless-stopped \
        --label beanlog.role=pg --stop-timeout 60 \
        --memory "$BETA_PG_MEMORY" --memory-swap "$BETA_PG_MEMORY" --cpus "$BETA_PG_CPUS" --pids-limit 200 \
        --read-only --tmpfs /tmp:rw,size=64m --tmpfs /run/postgresql:rw,size=8m \
        --cap-drop ALL --cap-add CHOWN --cap-add SETUID --cap-add SETGID --cap-add FOWNER --cap-add DAC_OVERRIDE \
        --security-opt no-new-privileges \
        --log-driver json-file --log-opt max-size=10m --log-opt max-file=3 \
        --health-cmd 'pg_isready -q -U postgres' --health-interval 10s --health-timeout 5s --health-retries 5 --health-start-period 20s \
        -e POSTGRES_PASSWORD_FILE=/pgsecrets/pg-superuser.pass \
        -e POSTGRES_INITDB_ARGS='--encoding=UTF8 --locale=C.UTF-8 --auth-host=scram-sha-256 --auth-local=trust' \
        -v "$VOL_PG:/var/lib/postgresql" -v "$SECRETS/pg:/pgsecrets:ro" \
        "$BETA_PG_IMAGE" postgres \
        -c hba_file=/pgsecrets/pg_hba.conf \
        -c listen_addresses='*' -c ssl=on -c ssl_cert_file=/pgsecrets/server.crt -c ssl_key_file=/pgsecrets/server.key \
        -c ssl_min_protocol_version=TLSv1.2 -c password_encryption=scram-sha-256 \
        -c max_connections=40 -c shared_buffers=128MB -c effective_cache_size=256MB -c work_mem=4MB -c maintenance_work_mem=64MB \
        -c idle_in_transaction_session_timeout=60000 -c log_checkpoints=on -c log_min_duration_statement=1000 \
        -c log_line_prefix='%m [%p] %u@%d ' >/dev/null
    log "started $PG_NAME ($BETA_PG_IMAGE)"
fi
wait_for 90 "PostgreSQL" docker exec "$PG_NAME" pg_isready -q -U postgres

if [ "$(pg_psql -d postgres -At -c "select count(*) from pg_roles where rolname='beanlog_owner'")" = 0 ]; then
    log "bootstrapping roles and database (passwords go through stdin, never argv)"
    {
        for r in owner app maint; do printf "\\\\set beanlog_%s_password '%s'\n" "$r" "$(cat "$SECRETS/master/pg-$r.pass")"; done
        docker run --rm --network none --user 10001:10001 --read-only --cap-drop ALL --entrypoint python "$IMAGE" \
            -m app.ops.pg_roles --database "$PG_DB"
        cat <<'SQL'
\connect postgres
ALTER ROLE beanlog_app CONNECTION LIMIT 20;
ALTER ROLE beanlog_owner CONNECTION LIMIT 5;
ALTER ROLE beanlog_maint CONNECTION LIMIT 5;
SQL
    } | pg_psql -d postgres
else
    log "roles already exist; bootstrap skipped"
fi
log "PostgreSQL ready: $(docker exec "$PG_NAME" postgres --version)"
