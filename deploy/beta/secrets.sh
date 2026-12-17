#!/usr/bin/env bash
# Generate and distribute the beta's secrets as root-only files (finding A-3, DB-1, DB-6).
#   secrets.sh init         create anything missing (idempotent; never overwrites a secret)
#   secrets.sh renew-cert   issue a new PostgreSQL server certificate from the existing private CA
#   secrets.sh rotate ROLE  new random password for app | owner | maint (ALTER ROLE through stdin, never argv; then
#                           redistribute). Restart the app afterwards when ROLE is app.
# Layout under /etc/beanlog/secrets (root:root 0700; per-container directories are root:10001 0750):
#   master/   *.pass    the one copy of every password (0600)
#   ca/       ca.key, ca.crt (CA key never leaves this directory)
#   app/      ca.crt, db-app.pass                           -> serving container, read-only at /secrets
#   migrate/  ca.crt, db-owner.pass, db-app.pass            -> one-shot migration container only
#   admin/    ca.crt, db-maint.pass                         -> one-shot operator container only
#   pg/       server.crt, server.key, pg-superuser.pass, pg_hba.conf   -> the PostgreSQL container only
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
need_root
umask 077

PG_UID_FILE="$BETA_STATE/pg-uid"
install -d -m 0700 "$BETA_ETC" "$SECRETS" "$SECRETS/master" "$SECRETS/ca"
install -d -m 0750 -g 10001 "$SECRETS/app" "$SECRETS/migrate" "$SECRETS/admin"
install -d -m 0700 "$SECRETS/pg"
install -d -m 0750 "$BETA_STATE"

gen_password() { [ -s "$SECRETS/master/$1.pass" ] || { openssl rand -hex 24 > "$SECRETS/master/$1.pass"; log "created master/$1.pass"; }; }

make_ca() {
    [ -s "$SECRETS/ca/ca.key" ] && return 0
    openssl ecparam -name prime256v1 -genkey -noout -out "$SECRETS/ca/ca.key"
    openssl req -x509 -new -key "$SECRETS/ca/ca.key" -sha256 -days 3650 -subj "/CN=BeanLog beta private CA" \
        -addext "basicConstraints=critical,CA:TRUE,pathlen:0" -addext "keyUsage=critical,keyCertSign,cRLSign" \
        -out "$SECRETS/ca/ca.crt"
    log "created private CA (10 years)"
}

make_server_cert() {
    local d="$SECRETS/pg" tmp; tmp="$(mktemp -d)"
    openssl ecparam -name prime256v1 -genkey -noout -out "$tmp/server.key"
    openssl req -new -key "$tmp/server.key" -subj "/CN=beanlog-pg" -out "$tmp/server.csr"
    printf 'subjectAltName=DNS:beanlog-pg\nbasicConstraints=CA:FALSE\nkeyUsage=digitalSignature\nextendedKeyUsage=serverAuth\n' > "$tmp/ext"
    openssl x509 -req -in "$tmp/server.csr" -CA "$SECRETS/ca/ca.crt" -CAkey "$SECRETS/ca/ca.key" -CAcreateserial \
        -CAserial "$tmp/ca.srl" -days 730 -sha256 -extfile "$tmp/ext" -out "$tmp/server.crt" 2>/dev/null
    install -m 0600 "$tmp/server.key" "$d/server.key"
    install -m 0644 "$tmp/server.crt" "$d/server.crt"
    rm -rf "$tmp"
    [ ! -s "$PG_UID_FILE" ] || chown "$(cat "$PG_UID_FILE")" "$d/server.key" "$d/server.crt"
    log "issued PostgreSQL server certificate (730 days, SAN beanlog-pg)"
}

distribute() {
    local app=10001
    cp "$SECRETS/ca/ca.crt" "$SECRETS/app/ca.crt"; cp "$SECRETS/ca/ca.crt" "$SECRETS/migrate/ca.crt"; cp "$SECRETS/ca/ca.crt" "$SECRETS/admin/ca.crt"
    cp "$SECRETS/master/pg-app.pass"   "$SECRETS/app/db-app.pass"
    cp "$SECRETS/master/pg-app.pass"   "$SECRETS/migrate/db-app.pass"
    cp "$SECRETS/master/pg-owner.pass" "$SECRETS/migrate/db-owner.pass"
    cp "$SECRETS/master/pg-maint.pass" "$SECRETS/admin/db-maint.pass"
    cp "$SECRETS/master/pg-superuser.pass" "$SECRETS/pg/pg-superuser.pass"
    cp "$HERE/postgres/pg_hba.conf" "$SECRETS/pg/pg_hba.conf"
    local d
    for d in app migrate admin; do
        chown -R "root:$app" "$SECRETS/$d"; chmod 0750 "$SECRETS/$d"; chmod 0440 "$SECRETS/$d"/*
    done
    if [ -s "$PG_UID_FILE" ]; then
        chown -R "$(cat "$PG_UID_FILE")" "$SECRETS/pg"
    fi
    chmod 0600 "$SECRETS/pg/server.key" "$SECRETS/pg/pg-superuser.pass"; chmod 0644 "$SECRETS/pg/server.crt" "$SECRETS/pg/pg_hba.conf"
}

case "${1:-init}" in
    init)
        for n in pg-superuser pg-owner pg-app pg-maint; do gen_password "$n"; done
        make_ca
        [ -s "$SECRETS/pg/server.crt" ] || make_server_cert
        distribute
        log "secrets ready under $SECRETS (names only; values are never printed)"
        ;;
    renew-cert)
        make_server_cert; distribute
        log "certificate replaced; restart PostgreSQL to load it: docker restart beanlog-pg"
        ;;
    rotate)
        role="${2:?usage: secrets.sh rotate app|owner|maint}"
        case "$role" in app|owner|maint) ;; *) die "role must be app, owner or maint";; esac
        load_config; docker_guard; acquire_lock
        docker exec "$PG_NAME" pg_isready -q -U postgres || die "PostgreSQL is not running"
        new="$(openssl rand -hex 24)"
        # the database changes first; the file only after it succeeded, so a failure never leaves a file nobody can log in with
        printf "ALTER ROLE beanlog_%s PASSWORD '%s';\n" "$role" "$new" | pg_psql -d postgres
        printf '%s\n' "$new" > "$SECRETS/master/pg-$role.pass.new"; mv "$SECRETS/master/pg-$role.pass.new" "$SECRETS/master/pg-$role.pass"
        distribute
        log "rotated beanlog_$role; $([ "$role" = app ] && echo "restart the app: atlas.sh apps restart $BETA_APP" || echo "no restart needed (used by one-shot containers only)")"
        ;;
    *) die "usage: secrets.sh init|renew-cert|rotate ROLE" ;;
esac
