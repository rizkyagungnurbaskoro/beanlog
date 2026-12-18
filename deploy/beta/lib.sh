#!/usr/bin/env bash
# Shared helpers for the closed-beta host scripts. Source it; do not run it.
# shellcheck shell=bash
set -euo pipefail

BETA_ETC="${BETA_ETC:-/etc/beanlog}"
BETA_STATE="${BETA_STATE:-/var/lib/beanlog}"
BETA_HOME="${BETA_HOME:-/opt/beanlog}"
SECRETS="$BETA_ETC/secrets"
ATLAS_ENV=/etc/atlas/controller.env

die() { printf '%s: %s\n' "$(basename "$0")" "$*" >&2; exit 1; }
log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*"; }
need_root() { [ "$(id -u)" -eq 0 ] || die "run as root (sudo)"; }

load_config() {
    [ -r "$BETA_ETC/beta.env" ] || die "missing $BETA_ETC/beta.env (copy deploy/beta/beta.env.example)"
    # shellcheck disable=SC1091
    set -a; . "$BETA_ETC/beta.env"; set +a
    BETA_APP="${BETA_APP:-beanlog}"
    : "${BETA_BASE_DOMAIN:?BETA_BASE_DOMAIN is not set}"
    BETA_TLS="${BETA_TLS:-acme}"
    BETA_TIMEZONE="${BETA_TIMEZONE:-Asia/Singapore}"
    BETA_PG_IMAGE="${BETA_PG_IMAGE-postgres:18-alpine@sha256:5a7b763f3942d5a6fb42d1d966db8b86de69dfb6ebe7a95670231bc110622a9d}"
    [[ "$BETA_PG_IMAGE" =~ ^[a-zA-Z0-9][a-zA-Z0-9._:/-]*@sha256:[0-9a-f]{64}$ ]] \
        || die "BETA_PG_IMAGE must pin an image with @sha256: followed by 64 lowercase hexadecimal digits"
    BETA_PG_MEMORY="${BETA_PG_MEMORY:-512m}"
    BETA_PG_CPUS="${BETA_PG_CPUS:-1.0}"
    BETA_APP_MEMORY_MB="${BETA_APP_MEMORY_MB:-384}"
    BETA_APP_CPUS="${BETA_APP_CPUS:-1.0}"
    BETA_NETWORK_SUBNET="${BETA_NETWORK_SUBNET:-10.89.0.0/24}"
    BETA_SSH_PORT="${BETA_SSH_PORT:-22}"
    BETA_BACKUP_DIR="${BETA_BACKUP_DIR:-/var/backups/beanlog}"
    BETA_BACKUP_RECIPIENTS="${BETA_BACKUP_RECIPIENTS:-$BETA_ETC/backup.recipients}"
    BETA_BACKUP_RSYNC_DEST="${BETA_BACKUP_RSYNC_DEST:-}"
    BETA_BACKUP_SSH_KEY="${BETA_BACKUP_SSH_KEY:-$SECRETS/backup_ssh_key}"
    BETA_ALERT_CMD="${BETA_ALERT_CMD:-}"
    PUBLIC_HOST="$BETA_APP.$BETA_BASE_DOMAIN"
    PG_NAME=beanlog-pg
    PG_DB=beanlog
    NETWORK=atlas-network
    VOL_DATA=beanlog-beta-data
    VOL_PG=beanlog-beta-pg
    VOL_SECRETS=beanlog-beta-secrets
    export PUBLIC_HOST
    case "$BETA_BASE_DOMAIN" in *[!a-z0-9.-]*|"") die "BETA_BASE_DOMAIN must be lowercase DNS labels";; esac
    case "$BETA_TLS" in
        acme) ;;
        internal) case "$BETA_BASE_DOMAIN" in *.localhost|localhost|*.test|test) ;; *) die "BETA_TLS=internal (Caddy's private CA, untrusted by browsers) is only for a *.localhost or *.test rehearsal domain";; esac ;;
        *) die "BETA_TLS must be acme or internal" ;;
    esac
    if [ -n "${BETA_ACME_EMAIL:-}" ]; then
        printf '%s' "$BETA_ACME_EMAIL" | grep -Eq '^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$' || die "BETA_ACME_EMAIL is not a plain e-mail address"
    fi
}

# One beta operation at a time (deploy, rollback, restore, backup, migrate). Children of a locked script inherit
# BETA_LOCK_HELD and do not lock again. BETA_LOCK_WAIT=<seconds> waits (the backup timer does); default is to refuse.
BETA_LOCKFILE="${BETA_LOCKFILE:-/run/lock/beanlog-beta.lock}"
acquire_lock() {
    [ "${BETA_LOCK_HELD:-}" = 1 ] && return 0
    command -v flock >/dev/null || die "flock is missing (util-linux)"
    mkdir -p "$(dirname "$BETA_LOCKFILE")"
    exec 9>>"$BETA_LOCKFILE"
    local wait="${BETA_LOCK_WAIT:-0}"
    if [ "$wait" -gt 0 ]; then
        flock -w "$wait" 9 || die "another beta operation still holds $BETA_LOCKFILE after ${wait}s ($(cat "$BETA_LOCKFILE" 2>/dev/null | tail -1)); skipped"
    else
        flock -n 9 || die "another beta operation (deploy, rollback, restore, backup) is running: $(cat "$BETA_LOCKFILE" 2>/dev/null | tail -1). Wait for it to finish."
    fi
    : > "$BETA_LOCKFILE"; printf 'pid %s: %s since %s\n' "$$" "$(basename "$0")" "$(date -u +%FT%TZ)" >&9
    export BETA_LOCK_HELD=1
}

# The Docker daemon is the host's own (the default socket). Guard against a stray DOCKER_HOST/context.
docker_guard() {
    unset DOCKER_CONTEXT
    export DOCKER_HOST="${BETA_DOCKER_HOST:-unix:///var/run/docker.sock}"
}

# Atlas CLI with the controller token, never printed.
atlasctl() {
    ( set -a; . "$ATLAS_ENV"; set +a
      export ATLAS_HOME=/var/lib/atlas ATLAS_BASE_DOMAIN="$BETA_BASE_DOMAIN"
      exec /usr/local/bin/atlas "$@" )
}

# Atlas may bind its loopback proxy to a rehearsal-specific port. Read the
# non-secret setting from the same source for both Caddy and deploy probes.
atlas_proxy_addr() {
    local addr="${ATLAS_PROXY_ADDR:-}"
    if [ -z "$addr" ] && [ -r "$ATLAS_ENV" ]; then
        addr="$(sed -n 's/^ATLAS_PROXY_ADDR=//p' "$ATLAS_ENV" | tail -1)"
    fi
    addr="${addr:-127.0.0.1:8080}"

    local first="${addr:0:1}" last="${addr: -1}"
    if { [ "$first" = '"' ] && [ "$last" = '"' ]; } || { [ "$first" = "'" ] && [ "$last" = "'" ]; }; then
        addr="${addr:1:${#addr}-2}"
    fi

    local host port port_num
    if [[ "$addr" =~ ^127\.0\.0\.1:([0-9]{1,5})$ ]]; then
        host=127.0.0.1
    elif [[ "$addr" =~ ^\[::1\]:([0-9]{1,5})$ ]]; then
        host='[::1]'
    else
        die "ATLAS_PROXY_ADDR must use loopback 127.0.0.1 or [::1] and a numeric port from 1 to 65535"
    fi
    port="${BASH_REMATCH[1]}"
    port_num=$((10#$port))
    [ "$port_num" -ge 1 ] && [ "$port_num" -le 65535 ] \
        || die "ATLAS_PROXY_ADDR port must be between 1 and 65535"
    case "$port_num" in
        8012|9000|5432) die "ATLAS_PROXY_ADDR port $port_num is reserved" ;;
    esac
    printf '%s:%s' "$host" "$port_num"
}

atlas_proxy_url() {
    local a
    a="$(atlas_proxy_addr)" || exit 1
    printf 'http://%s' "$a"
}

current_image() { [ -s "$BETA_STATE/current" ] && cat "$BETA_STATE/current" || true; }

pg_psql() { docker exec -i "$PG_NAME" psql -U postgres -v ON_ERROR_STOP=1 -X -q "$@"; }

# The four roles of app.ops.pg_roles (docs/postgresql.md section 3), ensured on EVERY call: each is created when
# missing, then all four are verified against the attributes and the single membership the module defines. A role
# that exists with other attributes, or an extra membership, is reported and nothing is changed; an existing password
# is never replaced (secrets.sh rotate does that). Passwords travel as psql variables on stdin, never in argv, a file
# or the server log. pg-init.sh and restore.sh both call it, so a cluster created before beanlog_identity existed
# gets that role before the first migration or restore that needs it.
ensure_roles() {
    local r problems
    for r in owner app maint; do
        [ -s "$SECRETS/master/pg-$r.pass" ] || die "missing $SECRETS/master/pg-$r.pass (run pg-init.sh first)"
    done
    {
        for r in owner app maint; do printf "\\\\set beanlog_%s_password '%s'\n" "$r" "$(cat "$SECRETS/master/pg-$r.pass")"; done
        cat <<'SQL'
-- A CREATE ROLE statement carries its password as statement text, which log_parameter_max_length does not cover:
-- for the three statements below neither durations nor failing statements are logged.
SET log_min_duration_statement = -1;
SET log_min_error_statement = panic;
SELECT format('CREATE ROLE beanlog_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT PASSWORD %L', :'beanlog_owner_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'beanlog_owner')
\gexec
SELECT format('CREATE ROLE beanlog_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT PASSWORD %L', :'beanlog_app_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'beanlog_app')
\gexec
SELECT format('CREATE ROLE beanlog_maint LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION BYPASSRLS NOINHERIT PASSWORD %L', :'beanlog_maint_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'beanlog_maint')
\gexec
RESET log_min_duration_statement;
RESET log_min_error_statement;
SELECT 'CREATE ROLE beanlog_identity NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'beanlog_identity')
\gexec
SELECT 'GRANT beanlog_identity TO beanlog_owner'
WHERE NOT EXISTS (SELECT 1 FROM pg_auth_members m JOIN pg_roles g ON g.oid = m.roleid JOIN pg_roles s ON s.oid = m.member
                   WHERE g.rolname = 'beanlog_identity' AND s.rolname = 'beanlog_owner')
\gexec
ALTER ROLE beanlog_app CONNECTION LIMIT 20;
ALTER ROLE beanlog_owner CONNECTION LIMIT 5;
ALTER ROLE beanlog_maint CONNECTION LIMIT 5;
SQL
    } | pg_psql -d postgres
    problems="$(pg_psql -d postgres -At <<'SQL'
SELECT 'role ' || v.name || ' is missing'
  FROM (VALUES ('beanlog_owner'), ('beanlog_app'), ('beanlog_maint'), ('beanlog_identity')) v(name)
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles r WHERE r.rolname = v.name)
UNION ALL
SELECT 'role ' || rolname || ' has attributes app.ops.pg_roles does not define'
  FROM pg_roles
 WHERE rolname IN ('beanlog_owner', 'beanlog_app', 'beanlog_maint', 'beanlog_identity')
   AND (rolcanlogin <> (rolname <> 'beanlog_identity')
        OR rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolinherit
        OR rolbypassrls <> (rolname = 'beanlog_maint'))
UNION ALL
-- pg_roles shows every password as '********'; pg_authid (readable by the administrator running this) shows
-- whether one exists. Only that is reported, never the password itself.
SELECT 'role ' || rolname || ' has no password'
  FROM pg_authid
 WHERE rolname IN ('beanlog_owner', 'beanlog_app', 'beanlog_maint') AND rolpassword IS NULL
UNION ALL
SELECT pg_get_userbyid(m.member) || ' is a member of ' || pg_get_userbyid(m.roleid) || ', a membership app.ops.pg_roles does not grant'
  FROM pg_auth_members m
 WHERE (left(pg_get_userbyid(m.roleid), 8) = 'beanlog_' OR left(pg_get_userbyid(m.member), 8) = 'beanlog_')
   AND NOT (pg_get_userbyid(m.roleid) = 'beanlog_identity' AND pg_get_userbyid(m.member) = 'beanlog_owner' AND NOT m.admin_option)
UNION ALL
SELECT 'beanlog_owner is not a member of beanlog_identity'
 WHERE NOT EXISTS (SELECT 1 FROM pg_auth_members m JOIN pg_roles g ON g.oid = m.roleid JOIN pg_roles s ON s.oid = m.member
                    WHERE g.rolname = 'beanlog_identity' AND s.rolname = 'beanlog_owner')
SQL
    )"
    [ -z "$problems" ] || die "database roles differ from app.ops.pg_roles (docs/postgresql.md section 3); nothing was changed: $(printf '%s; ' "$problems")"
    log "roles ready: beanlog_owner, beanlog_identity, beanlog_app, beanlog_maint (attributes and membership as in app.ops.pg_roles)"
}

url_runtime() { printf 'postgresql+psycopg://beanlog_app@%s:5432/%s?sslmode=verify-full&sslrootcert=/secrets/ca.crt' "$PG_NAME" "${1:-$PG_DB}"; }
url_owner()   { printf 'postgresql+psycopg://beanlog_owner@%s:5432/%s?sslmode=verify-full&sslrootcert=/secrets/ca.crt' "$PG_NAME" "${1:-$PG_DB}"; }
url_maint()   { printf 'postgresql+psycopg://beanlog_maint@%s:5432/%s?sslmode=verify-full&sslrootcert=/secrets/ca.crt' "$PG_NAME" "${1:-$PG_DB}"; }

# One-shot BeanLog container with privileged credentials (migration or operator tools), kept out of
# the serving container (finding DB-5). Usage: oneshot ROLE IMAGE [-i] [-e K=V ...] -- python-args...
# ROLE selects the secrets directory mounted read-only at /secrets: migrate | admin.
oneshot() {
    local role="$1" image="$2"; shift 2
    local flags=() envs=() db="$PG_DB" data_vol="$VOL_DATA"
    while [ $# -gt 0 ]; do
        case "$1" in
            -i) flags+=(-i); shift ;;
            -e) envs+=(-e "$2"); shift 2 ;;
            --db) db="$2"; shift 2 ;;
            --data-volume) data_vol="$2"; shift 2 ;;
            --) shift; break ;;
            *) die "oneshot: bad argument $1" ;;
        esac
    done
    case "$role" in
        migrate) envs+=(-e "BEANLOG_MIGRATION_DATABASE_URL=$(url_owner "$db")"
                        -e BEANLOG_MIGRATION_DATABASE_PASSWORD_FILE=/secrets/db-owner.pass
                        -e "BEANLOG_DATABASE_URL=$(url_runtime "$db")"
                        -e BEANLOG_DATABASE_PASSWORD_FILE=/secrets/db-app.pass) ;;
        admin)   envs+=(-e "BEANLOG_ADMIN_DATABASE_URL=$(url_maint "$db")"
                        -e BEANLOG_ADMIN_DATABASE_PASSWORD_FILE=/secrets/db-maint.pass
                        -e "BEANLOG_DATABASE_URL=$(url_runtime "$db")") ;;
        *) die "oneshot: unknown role $role" ;;
    esac
    docker run --rm "${flags[@]}" --network "$NETWORK" --user 10001:10001 \
        --read-only --tmpfs /tmp:rw,size=64m --cap-drop ALL --security-opt no-new-privileges \
        --memory 256m --pids-limit 128 --log-driver none \
        -v "$data_vol:/data" -v "$SECRETS/$role:/secrets:ro" \
        -e BEANLOG_ENV=production -e BEANLOG_DATA_DIR=/data -e "BEANLOG_TIMEZONE=$BETA_TIMEZONE" \
        -e "BEANLOG_PUBLIC_BASE_URL=https://$PUBLIC_HOST" -e "BEANLOG_FORWARDED_ALLOW_IPS=$BETA_NETWORK_SUBNET" \
        -e "BEANLOG_ALLOWED_HOSTS=$PUBLIC_HOST" \
        "${envs[@]}" --entrypoint python "$image" "$@"
}

# Wait until a command succeeds: wait_for SECONDS DESCRIPTION cmd...
wait_for() {
    local n="$1" what="$2"; shift 2
    local i
    for ((i = 0; i < n; i++)); do "$@" >/dev/null 2>&1 && return 0; sleep 1; done
    die "timed out waiting for $what"
}

alert() {
    logger -t beanlog-beta -p user.err -- "$*" || true
    [ -z "${BETA_ALERT_CMD:-}" ] || "$BETA_ALERT_CMD" "$*" || true
}

# HTTPS through the real ingress without DNS: connects to this host, keeps the public name for SNI/Host.
https_local() { curl -sS --max-time 15 --resolve "$PUBLIC_HOST:443:127.0.0.1" "$@"; }
caddy_root_ca() { echo /var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt; }

ensure_network() {
    if docker network inspect "$NETWORK" >/dev/null 2>&1; then
        local have; have="$(docker network inspect "$NETWORK" --format '{{range .IPAM.Config}}{{.Subnet}}{{end}}')"
        [ "$have" = "$BETA_NETWORK_SUBNET" ] || die "$NETWORK has subnet $have, expected $BETA_NETWORK_SUBNET (BEANLOG_FORWARDED_ALLOW_IPS trusts exactly that)"
    else
        docker network create --driver bridge --subnet "$BETA_NETWORK_SUBNET" --label atlas.managed=true "$NETWORK" >/dev/null
        log "created $NETWORK ($BETA_NETWORK_SUBNET)"
    fi
}
