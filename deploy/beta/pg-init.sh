#!/usr/bin/env bash
# Create (idempotently) the private PostgreSQL for the beta: network, volumes, container, roles, database.
#   pg-init.sh IMAGE        IMAGE = the BeanLog image; it prints the database bootstrap SQL (app.ops.pg_roles).
#                           The roles are not taken from it: lib.sh (ensure_roles) creates or verifies all four on
#                           every run, so an older cluster gets beanlog_identity before the first migration that
#                           needs it, whichever IMAGE this script is given.
# - PostgreSQL runs as the plain container beanlog-pg on atlas-network ONLY: no published port, TLS with a
#   private CA, scram-sha-256, four roles (owner / identity / runtime / maintenance), fsync on.
# - Bind parameters are never written to the server log: tokens, password candidates and invite codes reach the
#   server as parameters (docs/postgresql.md section 3). A new container is created with that setting, and every
#   run refuses to continue while the container still logs them.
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
        -c log_parameter_max_length=0 -c log_parameter_max_length_on_error=0 \
        -c log_line_prefix='%m [%p] %u@%d ' >/dev/null
    log "started $PG_NAME ($BETA_PG_IMAGE)"
fi
wait_for 90 "PostgreSQL" docker exec "$PG_NAME" pg_isready -q -U postgres

# The flags above only reach a container this script created. One that predates them (or was started by hand) would
# still log the bind parameters of every statement slower than one second and of every failing one, so the value in
# effect is checked on every run and the script stops until the container has been created again.
for setting in log_parameter_max_length log_parameter_max_length_on_error; do
    value="$(pg_psql -d postgres -At -c "SHOW $setting")"
    [ "$value" = 0 ] || die "$PG_NAME logs statement parameters ($setting is $value, must be 0). With the app stopped: docker stop $PG_NAME && docker rm $PG_NAME, then run pg-init.sh again; the data volume $VOL_PG stays (operator-runbook.md, 'Image pinning')"
done

ensure_roles

# The database is created once, with the ownership and grants the image's app.ops.pg_roles defines. Its role
# statements are left out: ensure_roles has just made all four roles, with the attributes verified.
databases="$(pg_psql -d postgres -At -c "select count(*) from pg_database where datname = '$PG_DB'")"
if [ "$databases" = 0 ]; then
    log "creating database $PG_DB (ownership and grants from the image's app.ops.pg_roles)"
    docker run --rm --network none --user 10001:10001 --read-only --cap-drop ALL --entrypoint python "$IMAGE" \
        -m app.ops.pg_roles --database "$PG_DB" | grep -vE '^(CREATE ROLE |GRANT beanlog_[a-z_]+ TO )' | pg_psql -d postgres
else
    log "database $PG_DB already exists; not touched"
fi
log "PostgreSQL ready: $(docker exec "$PG_NAME" postgres --version)"
