#!/usr/bin/env bash
# Runs INSIDE the disposable Linux VM as root (Colima atlas-test, Ubuntu 24.04). Stage by stage:
#   guest.sh prep|install|build|stack|verify|seed|spoof|backup|disaster|release|restart|measure|cleanup
# Every stage prints PASS/FAIL lines; the whole transcript is also appended to /var/log/beanlog-rehearsal.log.
# Uses a local-only name (*.localhost) and Caddy's internal CA: real ACME/DNS cannot be rehearsed here.
set -uo pipefail
B=/opt/beanlog/deploy/beta
export BETA_HOME=/opt/beanlog
HOST=beanlog.beta.localhost
CA=/var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt
WORK=/var/lib/beanlog-rehearsal; mkdir -p $WORK
IMG1=beanlog:rehearsal-1; IMG2=beanlog:rehearsal-2; IMG3=beanlog:rehearsal-3
FAILS=0
exec > >(tee -a /var/log/beanlog-rehearsal.log) 2>&1
say() { printf '\n== %s ==\n' "$*"; }
check() { local name="$1"; shift; if "$@" >/dev/null 2>&1; then echo "PASS $name"; else echo "FAIL $name"; FAILS=$((FAILS+1)); fi; }
check_out() { local name="$1" want="$2"; shift 2; local got; got="$("$@" 2>&1)"; if [ "$got" = "$want" ]; then echo "PASS $name ($got)"; else echo "FAIL $name: got '$got' want '$want'"; FAILS=$((FAILS+1)); fi; }
HTTPS() { curl -sS --max-time 20 --cacert $CA --resolve $HOST:443:127.0.0.1 "$@"; }
ethip() { ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p'; }
psqlq() { docker exec -i beanlog-pg psql -U postgres -d beanlog -At -c "$1"; }
guard() {
    export DOCKER_HOST=unix:///var/run/docker.sock
    info="$(docker info --format '{{.Name}}|{{.OperatingSystem}}|{{json .Labels}}')"
    case "$info" in *"Docker Desktop"*) echo "refusing: Docker Desktop"; exit 1;; esac
    [[ "$info" == *atlas.test.disposable=true* ]] || { echo "refusing: daemon not marked disposable"; exit 1; }
}
guard

# Reuse the configured PostgreSQL Alpine image for psql, wget and file helpers.
# Load in a subshell so lib.sh's errexit does not change stage failure accounting.
load_helper() {
    PG_HELPER="$(. "$B/lib.sh"; load_config; printf '%s' "$BETA_PG_IMAGE")" || exit 1
}
case "${1:-}" in prep|cleanup|all) ;; *) load_helper ;; esac

# Invite helper that works on both the old image (no --email flag) and the merged backend.
mkinvite() {   # mkinvite NOTE [EMAIL]  -> prints the code
    local out
    if [ -n "${2:-}" ]; then out="$(bash $B/ops.sh invite --email "$2" --days 1 --note "$1" 2>&1)"; else out="$(bash $B/ops.sh invite --any-email --days 1 --note "$1" 2>&1)"; fi
    case "$out" in *usage:*|*rror*) out="$(bash $B/ops.sh invite --days 1 --note "$1" 2>&1)";; esac
    echo "$out" | grep -oE '[A-Za-z0-9_-]{20,}' | tail -1
}

installed_packages() {
    dpkg-query -W -f='${Package} ${db:Status-Status}\n' | awk '$2 == "installed" {print $1}' | sort -u
}

stage_prep() {
    say prep
    # Keep the first baseline across retries, independent of other VM users.
    if [ ! -f "$WORK/packages-before" ]; then
        installed_packages > "$WORK/packages.tmp" && mv "$WORK/packages.tmp" "$WORK/packages-before" || exit 1
    fi
    # The shared test daemon must not be restarted again (it stopped another agent's container on the first run).
    # install.sh would restart Docker only to add log rotation; pre-add the keys WITHOUT restarting so it does not.
    python3 -I -c "import json;p='/etc/docker/daemon.json';d=json.load(open(p));d['log-driver']='json-file';d['log-opts']={'max-size':'10m','max-file':'3'};json.dump(d,open(p,'w'),indent=2)"
    mkdir -p /etc/beanlog
    cat > /etc/beanlog/beta.env <<ENV
BETA_BASE_DOMAIN=beta.localhost
BETA_APP=beanlog
BETA_TLS=internal
BETA_TIMEZONE=Asia/Singapore
$(grep '^BETA_PG_IMAGE=' $B/beta.env.example)
BETA_APP_MEMORY_MB=384
BETA_APP_CPUS=1.0
BETA_NETWORK_SUBNET=10.89.0.0/24
BETA_BACKUP_KEEP=14
BETA_BACKUP_RSYNC_DEST=/var/backups/beanlog-offsite/
ENV
    chmod 0640 /etc/beanlog/beta.env
    load_helper
}
stage_install() {
    say install
    mkdir -p /var/backups/beanlog-offsite
    bash $B/install.sh --atlas-bin /opt/atlas-bin || { echo "FAIL install"; exit 1; }
    # Lima artefact: this VM's DNS resolver is the VM's own address, so containers need INPUT access to port 53.
    # (Real VPS resolvers are external; see operator-runbook 'Troubleshooting: containers cannot resolve names'.)
    ufw allow from 172.16.0.0/12 to any port 53 >/dev/null; ufw allow from 10.89.0.0/24 to any port 53 >/dev/null
    command -v age-keygen >/dev/null && [ -s /root/rehearsal-age-key.txt ] || age-keygen -o /root/rehearsal-age-key.txt 2>/dev/null
    chmod 600 /root/rehearsal-age-key.txt
    # only the PUBLIC key goes to the server's recipient file (the private key stays outside it in a real install)
    grep '^# public key:' /root/rehearsal-age-key.txt | sed 's/^# public key: //' > /etc/beanlog/backup.recipients
    echo "recipients: $(wc -l < /etc/beanlog/backup.recipients) public key(s)"
}
stage_build() {
    say build
    local t0=$SECONDS
    # IMG1 = previous release (schema one step behind), IMG3 = this head
    docker image inspect $IMG1 >/dev/null 2>&1 || bash $B/build-image.sh $IMG1 /opt/beanlog-prev 2>&1 | tail -2
    docker image inspect $IMG3 >/dev/null 2>&1 || bash $B/build-image.sh $IMG3 2>&1 | tail -2
    echo "build seconds: $((SECONDS-t0))"
    docker image inspect $IMG3 --format 'image size bytes: {{.Size}}' 
}
stage_stack() {
    say "stack: postgres + first deploy"
    # Boot the previous release with its own three-role initialization.
    bash /opt/beanlog-prev/deploy/beta/pg-init.sh "$IMG1" || { echo "FAIL previous pg-init"; exit 1; }
    check_out "old cluster predates the identity role" 0 psqlq "SELECT count(*) FROM pg_roles WHERE rolname='beanlog_identity'"
    bash $B/deploy.sh $IMG1 --skip-backup-first-install || { echo "FAIL deploy"; exit 1; }
    # Retain the old volume and schema. Replace only the rehearsal PG container
    # to apply the new logging flags before the first forward migration.
    local old
    old="$(psqlq 'SELECT version_num FROM alembic_version')" || exit 1
    bash "$B/atlas.sh" apps stop beanlog >/dev/null || exit 1
    docker stop beanlog-pg >/dev/null && docker rm beanlog-pg >/dev/null || exit 1
    bash "$B/pg-init.sh" "$IMG3" || { echo "FAIL upgrade pg-init"; exit 1; }
    check_out "pg-init preserved the old schema" "$old" psqlq "SELECT version_num FROM alembic_version"
    check_out "old cluster gained the NOLOGIN identity role and membership" t psqlq \
        "SELECT NOT rolcanlogin AND pg_has_role('beanlog_owner',oid,'MEMBER') FROM pg_roles WHERE rolname='beanlog_identity'"
    bash "$B/atlas.sh" apps start beanlog >/dev/null || exit 1
    for _ in $(seq 1 30); do HTTPS -fsS https://$HOST/health/ready >/dev/null 2>&1 && break; sleep 2; done
    check "old application still ready after pg-init" HTTPS -f https://$HOST/health/ready
    bash $B/install.sh timers
}


stage_verify() {
    say "verify: ingress, TLS, exposure, hardening"
    ETH="$(ethip)"; echo "VM address used as the 'outside' client: $ETH"
    check "HTTPS readiness through Caddy (cert verified against the internal CA)" HTTPS -f https://$HOST/health/ready
    HTTPS -sI https://$HOST/ | grep -i '^strict-transport-security' | tr -d '\r'
    check "HSTS header" bash -c "curl -sSI --cacert $CA --resolve $HOST:443:127.0.0.1 https://$HOST/ | grep -qi '^strict-transport-security: max-age=15552000'"
    check "X-Content-Type-Options, X-Frame-Options" bash -c "curl -sSI --cacert $CA --resolve $HOST:443:127.0.0.1 https://$HOST/ | grep -qi '^x-frame-options: DENY'"
    code="$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' --resolve $HOST:80:$ETH http://$HOST/health/ready)"
    [[ "$code" == "308 https://$HOST/health/ready" ]] && echo "PASS HTTP -> HTTPS redirect ($code)" || { echo "FAIL redirect: $code"; FAILS=$((FAILS+1)); }
    check "unknown host name gets no certificate/app (SNI other.localhost)" bash -c "! curl -sS -m 5 -k --resolve other.localhost:443:127.0.0.1 https://other.localhost/ 2>/dev/null | grep -q ."
    for p in 8080 9000 8012 5432; do
        check "port $p refused on $ETH (not reachable from outside)" bash -c "! curl -s -m 3 -o /dev/null http://$ETH:$p/"
    done
    check "controller refuses a request without the token (401)" bash -c "[ \"\$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:9000/apps)\" = 401 ]"
    check "controller accepts the token" bash -c "source <(sed 's/^/export /' /etc/atlas/controller.env); [ \"\$(curl -s -o /dev/null -w '%{http_code}' -H \"Authorization: Bearer \$ATLAS_API_TOKEN\" http://127.0.0.1:9000/apps)\" = 200 ]"
    check_out "controller binds loopback only" "127.0.0.1:9000" bash -c "ss -ltn | awk '\$4 ~ /:9000\$/ {print \$4}'"
    check_out "BeanLog runs as non-root 10001" "10001:10001" docker inspect beanlog --format '{{.Config.User}}'
    docker inspect beanlog --format 'memory={{.HostConfig.Memory}} nanocpus={{.HostConfig.NanoCpus}} restart={{.HostConfig.RestartPolicy.Name}} logging={{.HostConfig.LogConfig.Config}} mounts={{range .Mounts}}{{.Name}}:{{.Destination}}:rw={{.RW}} {{end}}'
    check "BeanLog restart policy unless-stopped" bash -c "[ \"\$(docker inspect beanlog --format '{{.HostConfig.RestartPolicy.Name}}')\" = unless-stopped ]"
    check "secrets volume mounted read-only" bash -c "docker inspect beanlog --format '{{range .Mounts}}{{if eq .Destination \"/secrets\"}}{{.RW}}{{end}}{{end}}' | grep -qx false"
    for f in pg-app pg-owner pg-maint pg-superuser; do
        check "$f password value absent from docker inspect of beanlog, beanlog-pg, atlas-proxy" bash -c "! (docker inspect beanlog beanlog-pg atlas-proxy | grep -qF \"\$(cat /etc/beanlog/secrets/master/$f.pass)\")"
    done
    check "app spec in Atlas holds no secret value (only a *_FILE path)" bash -c "! grep -qiE 'password\"?: *\"[^/]' /var/lib/beanlog/spec/atlas-beanlog-beta.json"
    check "no BEANLOG_MIGRATION/ADMIN variables in the serving container" bash -c "! docker inspect beanlog --format '{{range .Config.Env}}{{println .}}{{end}}' | grep -qE 'MIGRAT|ADMIN|SUPERUSER'"
    docker inspect beanlog --format '{{range .Config.Env}}{{println .}}{{end}}' | grep -E 'BEANLOG_(DATABASE|FORWARDED|ALLOWED|REGISTRATION)' | sed 's/^/  env: /'
    say "verify: PostgreSQL"
    check "PostgreSQL has no published port" bash -c "[ -z \"\$(docker port beanlog-pg)\" ]"
    PW="$(cat /etc/beanlog/secrets/master/pg-app.pass)"
    pgc() { docker run --rm --network atlas-network -e PGPASSWORD="$PW" -v /etc/beanlog/secrets/app/ca.crt:/ca.crt:ro "$PG_HELPER" psql "$1" -At -c "select current_user" ; }
    check_out "runtime role connects with verify-full + private CA" "beanlog_app" pgc "host=beanlog-pg user=beanlog_app dbname=beanlog sslmode=verify-full sslrootcert=/ca.crt"
    check "plaintext connection is rejected" bash -c "! docker run --rm --network atlas-network -e PGPASSWORD=$PW $PG_HELPER psql 'host=beanlog-pg user=beanlog_app dbname=beanlog sslmode=disable' -c 'select 1'"
    IP="$(docker inspect beanlog-pg --format '{{(index .NetworkSettings.Networks "atlas-network").IPAddress}}')"
    check "verify-full refuses a host name that is not in the certificate ($IP)" bash -c "! docker run --rm --network atlas-network -e PGPASSWORD=$PW -v /etc/beanlog/secrets/app/ca.crt:/ca.crt:ro $PG_HELPER psql 'host=$IP user=beanlog_app dbname=beanlog sslmode=verify-full sslrootcert=/ca.crt' -c 'select 1'"
    check "wrong password rejected" bash -c "! docker run --rm --network atlas-network -e PGPASSWORD=wrong -v /etc/beanlog/secrets/app/ca.crt:/ca.crt:ro $PG_HELPER psql 'host=beanlog-pg user=beanlog_app dbname=beanlog sslmode=verify-full sslrootcert=/ca.crt' -c 'select 1'"
    check "runtime role cannot create tables" bash -c "! docker exec beanlog-pg psql -U postgres -d beanlog -c 'set role beanlog_app; create table x(i int)'"
    docker exec beanlog-pg psql -U postgres -d beanlog -Atc "select rolname, rolsuper, rolbypassrls, rolconnlimit from pg_roles where rolname like 'beanlog_%' order by 1" | sed 's/^/  role: /'
    for setting in log_parameter_max_length log_parameter_max_length_on_error; do
        check_out "$setting disables parameter logging" 0 psqlq "SHOW $setting"
    done
    check_out "password_encryption is scram-sha-256" "scram-sha-256" docker exec beanlog-pg psql -U postgres -Atc "show password_encryption"
    check_out "PostgreSQL stop timeout 60 s" "60" docker inspect beanlog-pg --format '{{.Config.StopTimeout}}'
    docker inspect beanlog-pg --format 'pg: memory={{.HostConfig.Memory}} nanocpus={{.HostConfig.NanoCpus}} restart={{.HostConfig.RestartPolicy.Name}} readonly={{.HostConfig.ReadonlyRootfs}} log={{.HostConfig.LogConfig.Config}}'
    say "verify: firewall and metadata egress"
    ufw status | sed 's/^/  ufw: /'
    check "DOCKER-USER rejects 169.254.169.254" bash -c "iptables -S DOCKER-USER | grep -q '169.254.169.254.*REJECT'"
    t0=$SECONDS; docker run --rm "$PG_HELPER" wget -q -T 5 -O /dev/null http://169.254.169.254/latest/meta-data/ 2>&1 | head -1; echo "  metadata probe from a container took $((SECONDS-t0))s (immediate refusal expected)"
    check "metadata address unreachable from a container" bash -c "! docker run --rm $PG_HELPER wget -q -T 5 -O /dev/null http://169.254.169.254/"
    iptables -L DOCKER-USER -v -n | sed 's/^/  iptables: /'
    check "exposure audit" env BETA_AUDIT_ALLOW_PORTS=53 bash $B/audit.sh
}

stage_seed() {
    say "seed: two synthetic accounts, data, photo (through HTTPS)"
    pw='Rehearsal-pw-2026-xyz'
    for u in a b; do
        code="$(mkinvite "rehearsal-$u" rehearsal-$u@example.test)"; echo "  invite code issued (${#code} chars, not printed)"
        python3 -I $B/rehearsal/seed.py register $HOST $CA rehearsal-$u@example.test "$pw" "$code" || echo "  (register not created: the account may already exist from an earlier run)"
        python3 -I $B/rehearsal/seed.py populate $HOST $CA rehearsal-$u@example.test "$pw" $WORK/state-$u.json || { echo "FAIL populate $u"; FAILS=$((FAILS+1)); }
    done
    check "second account cannot read the first account's bag or photo" python3 -I $B/rehearsal/seed.py isolation $HOST $CA $WORK/state-a.json $WORK/state-b.json
    bash $B/ops.sh invites | head -5
    bash $B/ops.sh status
    echo "photo files on volume: $(docker run --rm --network none -v beanlog-beta-data:/data:ro "$PG_HELPER" sh -c 'find /data/photos -type f | wc -l')"
    psqlq "select string_agg(relname||'='||n_live_tup, ' ' order by relname) from pg_stat_user_tables where n_live_tup>0" | tee $WORK/counts-before.txt
}

stage_spoof() {
    say "spoof: client-supplied forwarding headers must not change the scheme or the failure-counter address"
    ETH="$(ethip)"
    sha() { printf '%s' "$1" | sha256sum | cut -d' ' -f1; }
    thr() { psqlq "select coalesce(sum(failures),0) from auth_throttle where scope='login_client' and key_hash='$(sha "$1")'"; }
    r0="$(thr "$ETH")"; echo "failures recorded for the real client address $ETH before: $r0"
    n=0
    for hdr in "X-Forwarded-For: 203.0.113.77" "X-Forwarded-For: 10.89.0.99, 10.89.0.1" "X-Real-IP: 203.0.113.78" "Forwarded: for=203.0.113.79;proto=http" "X-Forwarded-Proto: http" "X-Forwarded-Host: evil.example"; do
        s="$(curl -s -o /dev/null -w '%{http_code}' --cacert $CA --resolve $HOST:443:$ETH -H "$hdr" -H 'Content-Type: application/json' -H 'X-BeanLog-CSRF: 1' \
            -d "{\"email\":\"nobody-$RANDOM-$n@example.test\",\"password\":\"wrong-password-123\",\"client\":\"web\"}" https://$HOST/api/v1/auth/login)"
        n=$((n+1)); echo "  [$s] $hdr"
    done
    r1="$(thr "$ETH")"
    [ "$((r1-r0))" -eq "$n" ] && echo "PASS all $n failed sign-ins, each carrying a different spoofed header, were counted against ONE key: the real client address $ETH ($r0 -> $r1)" || { echo "FAIL real address counter moved by $((r1-r0)), expected $n"; FAILS=$((FAILS+1)); }
    for ip in 203.0.113.77 203.0.113.78 203.0.113.79 10.89.0.99 10.89.0.1 evil.example; do
        [ "$(thr "$ip")" = 0 ] && echo "PASS no counter exists for spoofed value $ip" || { echo "FAIL a counter exists for spoofed value $ip"; FAILS=$((FAILS+1)); }
    done
    psqlq "delete from auth_throttle where scope='login_client' and key_hash='$(sha "$ETH")'" >/dev/null
    echo "-- upstream view: same Caddyfile template, upstream replaced by an echo server --"
    cat > $WORK/echo.py <<'PY'
import http.server, json
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        b = json.dumps({k.lower(): v for k, v in self.headers.items()}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", 8099), H).serve_forever()
PY
    python3 -I $WORK/echo.py & EP=$!
    sed -e 's|__HOST__|echo.localhost|' -e 's|^__TLS_LINE__$|\ttls internal|' -e 's|^__EMAIL_LINE__$|\tadmin off\n\tskip_install_trust\n\thttp_port 8081\n\thttps_port 8443\n\tstorage file_system /var/lib/beanlog-rehearsal/caddy-echo|' -e 's|__ATLAS_PROXY_ADDR__|127.0.0.1:8099|' $B/caddy/Caddyfile.tmpl > $WORK/Caddyfile.echo
    caddy run --config $WORK/Caddyfile.echo --adapter caddyfile >$WORK/caddy-echo.log 2>&1 & CP=$!
    for _ in $(seq 1 20); do curl -sk -m 2 --resolve echo.localhost:8443:127.0.0.1 https://echo.localhost:8443/ >/dev/null 2>&1 && break; sleep 1; done
    got="$(curl -sk -m 5 --resolve echo.localhost:8443:127.0.0.1 -H 'X-Forwarded-For: 1.2.3.4' -H 'X-Forwarded-Proto: http' -H 'X-Real-IP: 5.6.7.8' -H 'Forwarded: for=9.9.9.9' -H 'X-Forwarded-Host: evil.example' -H 'X-Forwarded-Port: 1' https://echo.localhost:8443/)"
    echo "$got" | jq -c '{host, "x-forwarded-for", "x-forwarded-proto", "x-real-ip", forwarded, "x-forwarded-host", "x-forwarded-port"}'
    check "Caddy overwrote X-Forwarded-For with the real peer (no 1.2.3.4)" bash -c "echo '$got' | jq -e '.\"x-forwarded-for\" == \"127.0.0.1\"'"
    check "Caddy set X-Forwarded-Proto=https although the client sent http" bash -c "echo '$got' | jq -e '.\"x-forwarded-proto\" == \"https\"'"
    check "X-Real-IP, Forwarded, X-Forwarded-Host, X-Forwarded-Port from the client were dropped" bash -c "echo '$got' | jq -e '(.\"x-real-ip\"==null) and (.forwarded==null) and (.\"x-forwarded-host\"==null) and (.\"x-forwarded-port\"==null)'"
    kill $CP $EP 2>/dev/null; wait $CP $EP 2>/dev/null
    echo "-- what the Atlas proxy forwards to the app (from atlas-network) --"
    docker run --rm --network atlas-network "$PG_HELPER" sh -c "wget -q -T 5 -O- --header='Host: $HOST' --header='X-Forwarded-For: 1.2.3.4' http://atlas-proxy:80/health 2>&1 | head -c 100" | sed 's/^/  direct-to-proxy from inside atlas-network (trusted hop, documented residual): /' | head -2
}

stage_backup() {
    say "backup: encrypted, off-server copy, verify, restore drill"
    local out dir
    out="$(bash $B/backup.sh --label base 2>&1)"; echo "$out" | tail -4; dir="$(echo "$out" | tail -1)"
    echo "$dir" > $WORK/backup-dir
    ls -la "$dir" | sed 's/^/  /'
    check "backup-verify (checksums, age headers, metadata) without the private key" bash $B/backup-verify.sh "$dir"
    jq -c '{created_utc, schema_revision, app_image, files, tables: (.table_counts|length), coffee: .table_counts.coffee, user_account: .table_counts.user_account}' "$dir/metadata.json"
    check "no plaintext: a known e-mail and a known password hash prefix are absent from the dump file" bash -c "! grep -aq 'rehearsal-a@example.test' $dir/db.dump.age && ! grep -aq 'argon2' $dir/db.dump.age"
    check "a wrong age key cannot decrypt" bash -c "age-keygen -o /tmp/wrongkey.txt >/dev/null 2>&1; ! age -d -i /tmp/wrongkey.txt $dir/db.dump.age >/dev/null 2>&1; rm -f /tmp/wrongkey.txt"
    check "off-server copy exists (rsync destination)" test -s /var/backups/beanlog-offsite/$(basename $dir)/db.dump.age
    check "recipient file holds only public keys" bash -c "! grep -q 'AGE-SECRET-KEY' /etc/beanlog/backup.recipients"
    check "no private key under /etc/beanlog or /var/backups" bash -c "! grep -rqs 'AGE-SECRET-KEY' /etc/beanlog /var/backups/beanlog /var/lib/beanlog"
    bash $B/restore.sh drill "$dir" --identity /root/rehearsal-age-key.txt 2>&1 | sed 's/^/  /'
    [ "${PIPESTATUS[0]}" = 0 ] && echo "PASS restore drill" || { echo "FAIL restore drill"; FAILS=$((FAILS+1)); }
    check "drill left nothing behind (no scratch database or volume)" bash -c "[ \"\$(docker exec beanlog-pg psql -U postgres -Atc \"select count(*) from pg_database where datname like 'beanlog_drill%'\")\" = 0 ] && [ -z \"\$(docker volume ls -q --filter label=beanlog.drill=1)\" ]"
    say "health monitor"
    BETA_AUDIT_ALLOW_PORTS=53 bash $B/healthcheck.sh | sed 's/^/  /'
    [ "${PIPESTATUS[0]}" = 0 ] && echo "PASS healthcheck" || { echo "FAIL healthcheck"; FAILS=$((FAILS+1)); }
}

stage_disaster() {
    say "disaster: backup -> destroy EVERYTHING (app, database, volumes, secrets) -> restore on the 'new' server"
    dir="$(bash $B/backup.sh --label disaster | tail -1)"; echo "disaster backup: $dir"
    psqlq "select count(*) from user_account" > $WORK/n-users; psqlq "select count(*) from coffee" > $WORK/n-coffee; psqlq "select count(*) from coffee_bag" > $WORK/n-bags
    docker run --rm --network none -v beanlog-beta-data:/data:ro "$PG_HELPER" sh -c 'find /data/photos -type f | sort | xargs sha256sum | sha256sum' > $WORK/photos-before
    echo "before: users=$(cat $WORK/n-users) coffees=$(cat $WORK/n-coffee) bags=$(cat $WORK/n-bags) photos-digest=$(cut -c1-16 $WORK/photos-before)"
    echo "-- DESTROY --"
    source <(sed 's/^/export /' /etc/atlas/controller.env)
    ( set -a; . /etc/atlas/controller.env; set +a; export ATLAS_HOME=/var/lib/atlas; /usr/local/bin/atlas apps stop beanlog; /usr/local/bin/atlas apps delete beanlog --yes ) 2>&1 | tail -3
    docker rm -f beanlog-pg >/dev/null
    docker volume rm beanlog-beta-pg beanlog-beta-data beanlog-beta-secrets >/dev/null
    rm -rf /etc/beanlog/secrets /var/lib/beanlog/current /var/lib/beanlog/previous
    docker ps -a --format '  remaining: {{.Names}}'; docker volume ls -q | sed 's/^/  volume: /'
    check "destroyed: no database container, no app, no BeanLog volumes" bash -c "! docker ps -a --format '{{.Names}}' | grep -qE '^(beanlog|beanlog-pg)$' && ! docker volume ls -q | grep -q '^beanlog-beta'"
    echo "-- RESTORE --"
    bash $B/pg-init.sh $IMG1 2>&1 | tail -3
    bash $B/restore.sh live "$dir" --identity /root/rehearsal-age-key.txt --yes --image $IMG1 2>&1 | sed 's/^/  /' | tail -12
    echo $IMG1 > /var/lib/beanlog/current
    bash $B/deploy.sh $IMG1 2>&1 | tail -4
    echo "after:  users=$(psqlq 'select count(*) from user_account') coffees=$(psqlq 'select count(*) from coffee') bags=$(psqlq 'select count(*) from coffee_bag')"
    [ "$(psqlq 'select count(*) from user_account')" = "$(cat $WORK/n-users)" ] && [ "$(psqlq 'select count(*) from coffee')" = "$(cat $WORK/n-coffee)" ] && [ "$(psqlq 'select count(*) from coffee_bag')" = "$(cat $WORK/n-bags)" ] && echo "PASS row counts identical after restore" || { echo "FAIL counts differ"; FAILS=$((FAILS+1)); }
    docker run --rm --network none -v beanlog-beta-data:/data:ro "$PG_HELPER" sh -c 'find /data/photos -type f | sort | xargs sha256sum | sha256sum' > $WORK/photos-after
    cmp -s $WORK/photos-before $WORK/photos-after && echo "PASS photo files byte-identical (digest of all file hashes equal)" || { echo "FAIL photo digest differs"; FAILS=$((FAILS+1)); }
    for u in a b; do
        python3 -I $B/rehearsal/seed.py verify $HOST $CA $WORK/state-$u.json && echo "PASS account $u signs in with its old password; inventory and photo bytes unchanged" || { echo "FAIL verify $u"; FAILS=$((FAILS+1)); }
    done
    check "restore revoked every previous session (live sessions = only those created by the verify sign-ins)" bash -c "[ \"\$(docker exec beanlog-pg psql -U postgres -d beanlog -Atc \"select count(*) from auth_session where revoked_at is null and created_at < now() - interval '30 seconds'\")\" = 0 ]"
}

stage_release() {
    say "release: second image, redeploy keeps data, rollback, schema-change refusal"
    docker image inspect $IMG2 >/dev/null 2>&1 && echo "image $IMG2 already built" || bash $B/build-image.sh $IMG2 /opt/beanlog-prev 2>&1 | tail -1
    bash $B/deploy.sh $IMG2 2>&1 | tail -3
    check_out "current release is $IMG2" "$IMG2" cat /var/lib/beanlog/current
    check_out "previous release recorded" "$IMG1" cat /var/lib/beanlog/previous
    for u in a b; do python3 -I $B/rehearsal/seed.py verify $HOST $CA $WORK/state-$u.json && echo "PASS data intact after redeploy ($u)" || { echo "FAIL redeploy data $u"; FAILS=$((FAILS+1)); }; done
    echo "-- rollback (code only; the schema did not change) --"
    bash $B/rollback.sh 2>&1 | tail -3
    check_out "rolled back to $IMG1" "$IMG1" cat /var/lib/beanlog/current
    check_out "running container uses $IMG1" "$IMG1" docker inspect beanlog --format '{{.Config.Image}}'
    for u in a b; do python3 -I $B/rehearsal/seed.py verify $HOST $CA $WORK/state-$u.json && echo "PASS data intact after rollback ($u)" || { echo "FAIL rollback data $u"; FAILS=$((FAILS+1)); }; done
    echo "-- a schema-changing release must refuse a code-only rollback (simulated release-log line) --"
    cp /var/lib/beanlog/releases.log $WORK/releases.log.bak; cp /var/lib/beanlog/previous $WORK/previous.bak; cp /var/lib/beanlog/current $WORK/current.bak
    printf '%s\t%s\tprev=%s\tbackup=%s\tschema=%s\n' "$(date -u +%FT%TZ)" $IMG2 $IMG1 "$(cat /var/lib/beanlog/last-backup)" "aaaa>bbbb" >> /var/lib/beanlog/releases.log
    echo $IMG2 > /var/lib/beanlog/current; echo $IMG1 > /var/lib/beanlog/previous
    out="$(bash $B/rollback.sh 2>&1)"; rc=$?; echo "$out" | tail -2 | sed 's/^/  /'
    [ $rc -ne 0 ] && echo "$out" | grep -q 'changed the schema' && echo "PASS code-only rollback refused after a schema change" || { echo "FAIL refusal not enforced"; FAILS=$((FAILS+1)); }
    echo "-- rollback WITH data restore: a write made after the pre-deploy backup must be undone --"
    mkinvite written-after-backup >/dev/null
    n1="$(psqlq 'select count(*) from registration_invite')"
    bash $B/rollback.sh --restore --identity /root/rehearsal-age-key.txt 2>&1 | grep -E "restore complete|rolled back|row counts" | sed 's/^/  /'
    n2="$(psqlq 'select count(*) from registration_invite')"
    [ "$n2" = "$((n1-1))" ] && echo "PASS data restored to the pre-deploy backup (invites $n1 -> $n2; the later write is gone)" || { echo "FAIL restore rollback ($n1 -> $n2)"; FAILS=$((FAILS+1)); }
    for u in a b; do python3 -I $B/rehearsal/seed.py verify $HOST $CA $WORK/state-$u.json && echo "PASS account $u intact after restore-rollback" || { echo "FAIL $u after restore-rollback"; FAILS=$((FAILS+1)); }; done
    cp $WORK/releases.log.bak /var/lib/beanlog/releases.log; cp $WORK/previous.bak /var/lib/beanlog/previous; cp $WORK/current.bak /var/lib/beanlog/current
    echo "-- release log --"; cat /var/lib/beanlog/releases.log | sed 's/^/  /'
}

stage_ops() {
    say "ops: operator commands (invite, recovery, export, delete) against PostgreSQL"
    pw='Rehearsal-pw-2026-xyz'; E=rehearsal-c@example.test
    code="$(mkinvite rehearsal-c $E)"
    python3 -I $B/rehearsal/seed.py register $HOST $CA $E "$pw" "$code" >/dev/null && python3 -I $B/rehearsal/seed.py populate $HOST $CA $E "$pw" $WORK/state-c.json >/dev/null && echo "PASS account c created and populated"
    python3 -I $B/rehearsal/seed.py feedback $HOST $CA $E "$pw" && echo "  feedback with screenshot submitted by $E"
    mkinvite to-revoke >/dev/null; last="$(bash $B/ops.sh invites | tail -1 | awk '{print $1}')"
    bash $B/ops.sh revoke-invite "$last" | sed 's/^/  /'; bash $B/ops.sh invites | tail -2 | sed 's/^/  /'
    check "revoked invite is listed as revoked" bash -c "bash $B/ops.sh invites | tail -1 | grep -q revoked"
    echo "-- lockout and unlock --"
    for i in 1 2 3 4 5; do HTTPS -s -o /dev/null -H 'Content-Type: application/json' -H 'X-BeanLog-CSRF: 1' -d "{\"email\":\"$E\",\"password\":\"wrong-password-$i-xxxxx\",\"client\":\"web\"}" https://$HOST/api/v1/auth/login; done
    code="$(HTTPS -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -H 'X-BeanLog-CSRF: 1' -d "{\"email\":\"$E\",\"password\":\"$pw\",\"client\":\"web\"}" https://$HOST/api/v1/auth/login)"
    echo "  sign-in with the right password after 5 failures: HTTP $code (429 = locked)"
    bash $B/ops.sh unlock $E | sed 's/^/  /'
    code="$(HTTPS -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -H 'X-BeanLog-CSRF: 1' -d "{\"email\":\"$E\",\"password\":\"$pw\",\"client\":\"web\"}" https://$HOST/api/v1/auth/login)"
    [ "$code" = 200 ] && echo "PASS unlock-account restored sign-in (HTTP $code)" || { echo "FAIL still locked ($code)"; FAILS=$((FAILS+1)); }
    echo "-- reset password through the hidden prompt (pty) --"
    printf 'New-temp-password-2026\nNew-temp-password-2026\n' | script -qec "bash $B/ops.sh reset-password $E" /dev/null | tail -2 | sed 's/^/  /'
    code="$(HTTPS -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -H 'X-BeanLog-CSRF: 1' -d "{\"email\":\"$E\",\"password\":\"New-temp-password-2026\",\"client\":\"web\"}" https://$HOST/api/v1/auth/login)"
    [ "$code" = 200 ] && echo "PASS sign-in works with the operator-set temporary password" || { echo "FAIL temp password ($code)"; FAILS=$((FAILS+1)); }
    check "the password never appeared in a process argument list or docker inspect" bash -c "! docker inspect beanlog | grep -q New-temp-password"
    echo "-- operator-issued recovery token (no e-mail is ever sent) --"
    tok="$(bash $B/ops.sh recovery $E --minutes 30 2>&1 | grep -oE 'blrc_[A-Za-z0-9_-]+' | head -1)"
    [ -n "$tok" ] && echo "  token issued (${#tok} chars, not printed)"
    code="$(HTTPS -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -H 'X-BeanLog-CSRF: 1' -d "{\"token\":\"$tok\",\"new_password\":\"Recovered-pw-2026-abc\"}" https://$HOST/api/v1/auth/recovery/redeem)"
    code2="$(HTTPS -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -H 'X-BeanLog-CSRF: 1' -d "{\"token\":\"$tok\",\"new_password\":\"Another-pw-2026-abc\"}" https://$HOST/api/v1/auth/recovery/redeem)"
    code3="$(HTTPS -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -H 'X-BeanLog-CSRF: 1' -d "{\"email\":\"$E\",\"password\":\"Recovered-pw-2026-abc\",\"client\":\"web\"}" https://$HOST/api/v1/auth/login)"
    [ "$code" = 204 ] && [ "$code2" = 403 ] && [ "$code3" = 200 ] && echo "PASS recovery token redeemed once (204), reuse refused (403), sign-in with the new password works (200)" || { echo "FAIL recovery ($code $code2 $code3)"; FAILS=$((FAILS+1)); }
    echo "-- export and delete --"
    bash $B/ops.sh export $E 2>&1 | tail -3 | sed 's/^/  /'
    d="$(ls -d /var/backups/beanlog/exports/rehearsal-c* | head -1)"; ls -la "$d" | head -8 | sed 's/^/  /'; find "$d" -type f | head -5 | sed 's/^/  file: /'
    check "export directory is mode 0700 and holds files" bash -c "[ \"\$(stat -c %a $d)\" = 700 ] && [ \$(find $d -type f | wc -l) -gt 0 ]"
    check "the export includes the account's feedback entry and its screenshot" bash -c "jq -e '(.feedback|length)==1' $d/export.json >/dev/null && [ \$(find $d/feedback -type f | wc -l) -ge 1 ]"
    n0="$(psqlq 'select count(*) from user_account')"; c0="$(psqlq 'select count(*) from coffee')"
    printf '%s\n' "$E" | bash $B/ops.sh delete $E 2>&1 | tail -6 | sed 's/^/  /'
    n1="$(psqlq 'select count(*) from user_account')"; c1="$(psqlq 'select count(*) from coffee')"
    echo "  accounts $n0 -> $n1, coffees $c0 -> $c1"
    check "deleting the account removed its feedback" bash -c "! bash $B/ops.sh feedback | grep -q 'rehearsal feedback'"
    [ "$n1" = "$((n0-1))" ] && echo "PASS account deleted on PostgreSQL" || { echo "FAIL account not deleted"; FAILS=$((FAILS+1)); }
    for u in a b; do python3 -I $B/rehearsal/seed.py verify $HOST $CA $WORK/state-$u.json >/dev/null && echo "PASS account $u untouched by the deletion" || { echo "FAIL $u damaged by delete"; FAILS=$((FAILS+1)); }; done
    bash $B/ops.sh admin-rm-export "$(basename $d)" && rm -rf "$d"
}

stage_schema() {
    say "schema: a REAL schema-changing release (previous release on the previous schema -> this head with its newer migrations)"
    old="$(psqlq 'select version_num from alembic_version')"; echo "schema before: $old (image $(cat /var/lib/beanlog/current))"
    bash $B/deploy.sh $IMG3 2>&1 | grep -E "backup gate|migrat|Running upgrade|preflight|deployed|ready|NOT" | sed 's/^/  /'
    new="$(psqlq 'select version_num from alembic_version')"; echo "schema after: $new"
    [ "$old" != "$new" ] && echo "PASS the release changed the schema ($old -> $new) behind a verified pre-migration backup" || { echo "FAIL schema unchanged"; FAILS=$((FAILS+1)); }
    for u in a b; do python3 -I $B/rehearsal/seed.py verify $HOST $CA $WORK/state-$u.json && echo "PASS data intact after the migration ($u)" || { echo "FAIL $u after migration"; FAILS=$((FAILS+1)); }; done
    echo "-- production HTTP behaviour as seen through Caddy --"
    HTTPS -sI https://$HOST/ | tr -d '\r' | grep -iE '^(strict-transport|x-frame|x-content-type|content-security|referrer|permissions|server|via)' | sed 's/^/  /'
    check "HSTS appears exactly once" bash -c "[ \$(curl -sSI --cacert $CA --resolve $HOST:443:127.0.0.1 https://$HOST/ | grep -ci '^strict-transport-security') = 1 ]"
    check "X-Frame-Options appears exactly once" bash -c "[ \$(curl -sSI --cacert $CA --resolve $HOST:443:127.0.0.1 https://$HOST/ | grep -ci '^x-frame-options') = 1 ]"
    check_out "/openapi.json is not served in production" "404" bash -c "curl -s -o /dev/null -w '%{http_code}' --cacert $CA --resolve $HOST:443:127.0.0.1 https://$HOST/openapi.json"
    check "no preflight warning about forwarded addresses or public URL in the app log" bash -c "! docker logs beanlog 2>&1 | grep -qiE 'preflight: warning'"
    docker logs beanlog 2>&1 | grep -iE 'preflight' | head -3 | sed 's/^/  log: /'
    check "serving process environment holds no migration/maintenance variable" bash -c "! tr '\0' '\n' < /proc/\$(docker inspect -f '{{.State.Pid}}' beanlog)/environ | grep -qE 'MIGRAT|ADMIN_DATABASE'"
    echo "-- code-only rollback must now be refused (really changed schema) --"
    out="$(bash $B/rollback.sh 2>&1)"; rc=$?; echo "$out" | tail -1 | sed 's/^/  /'
    [ $rc -ne 0 ] && echo "$out" | grep -q 'changed the schema' && echo "PASS refused" || { echo "FAIL not refused"; FAILS=$((FAILS+1)); }
    echo "-- rollback with restore of the pre-migration backup, then roll forward again --"
    mkinvite after-migration >/dev/null
    bash $B/rollback.sh --restore --identity /root/rehearsal-age-key.txt 2>&1 | grep -E "restore complete|rolled back" | sed 's/^/  /'
    back="$(psqlq 'select version_num from alembic_version')"
    [ "$back" = "$old" ] && echo "PASS schema is back at $back on $(docker inspect beanlog --format '{{.Config.Image}}')" || { echo "FAIL schema $back"; FAILS=$((FAILS+1)); }
    for u in a b; do python3 -I $B/rehearsal/seed.py verify $HOST $CA $WORK/state-$u.json >/dev/null && echo "PASS data intact after restore-rollback ($u)" || { echo "FAIL $u"; FAILS=$((FAILS+1)); }; done
    bash $B/deploy.sh $IMG3 2>&1 | grep -E "deployed" | sed 's/^/  /'
    check_out "rolled forward again to the new schema" "$new" psqlq 'select version_num from alembic_version'
}

stage_http() {
    say "http: body limits through Caddy (no content type, no Content-Length, over the proxy limit)"
    c() { curl -s -o /dev/null -w '%{http_code}' --cacert $CA --resolve $HOST:443:127.0.0.1 "$@"; }
    code="$(head -c 100000 /dev/zero | c -X POST -H 'Content-Type:' -H 'X-BeanLog-CSRF: 1' --data-binary @- https://$HOST/api/v1/auth/login)"
    [ "$code" = 413 ] && echo "PASS 100 KB body, no content type, to /auth/login: $code (cap 16 KiB)" || { echo "FAIL oversized auth body: $code"; FAILS=$((FAILS+1)); }
    code="$(head -c 400000 /dev/zero | c -X POST -H 'Content-Type:' -H 'X-BeanLog-CSRF: 1' --data-binary @- https://$HOST/api/v1/coffees)"
    [ "$code" = 413 ] && echo "PASS 400 KB body, no content type, to a JSON route: $code (cap 256 KiB)" || { echo "FAIL oversized JSON body: $code"; FAILS=$((FAILS+1)); }
    code="$(head -c 100000 /dev/zero | c -X POST -H 'Content-Type:' -H 'Transfer-Encoding: chunked' -H 'X-BeanLog-CSRF: 1' --data-binary @- https://$HOST/api/v1/auth/login)"
    [ "$code" = 413 ] && echo "PASS 100 KB chunked body without Content-Length: $code" || { echo "FAIL chunked oversized: $code"; FAILS=$((FAILS+1)); }
    code="$(head -c 14000000 /dev/zero | c -X POST -H 'Content-Type: image/png' -H 'X-BeanLog-CSRF: 1' --data-binary @- https://$HOST/api/v1/coffees/1/photos)"
    [ "$code" = 413 ] && echo "PASS 14 MB body (over the 12 MB ingress ceiling): $code" || { echo "FAIL 14 MB body: $code"; FAILS=$((FAILS+1)); }
    code="$(printf '{"email":"a@b.test","password":"x"}' | c -X POST -H 'Content-Type:' -H 'X-BeanLog-CSRF: 1' --data-binary @- https://$HOST/api/v1/auth/login)"
    echo "  small body without content type: $code (informational; not 413)"
    check "app still healthy after the oversized requests" HTTPS -f https://$HOST/health/ready
}

stage_scrub() {
    say "scrub: the entrypoint's runtime_env step removes privileged variables from the serving process"
    n=beanlog-scrubtest-$(date +%s)
    docker run -d --name $n --network none -e BEANLOG_MIGRATE=1 -e BEANLOG_MIGRATE_BACKUP=confirmed -e BEANLOG_MIGRATION_DATABASE_URL=postgresql+psycopg://x@h/d \
        -e BEANLOG_ADMIN_DATABASE_PASSWORD_FILE=/x -e BEANLOG_KEEP=yes --entrypoint sh $IMG3 -c 'eval "$(python -m app.ops.runtime_env)"; exec sleep 60' >/dev/null
    sleep 2
    pid="$(docker inspect -f '{{.State.Pid}}' $n)"
    check "after exec, /proc/<pid>/environ of the serving process holds no migration or maintenance variable" bash -c "! tr '\0' '\n' < /proc/$pid/environ | grep -qE 'MIGRAT|ADMIN_DATABASE'"
    check "an unrelated BEANLOG_ variable survives" bash -c "tr '\0' '\n' < /proc/$pid/environ | grep -q BEANLOG_KEEP=yes"
    check "docker inspect still lists the configured values (hence the separate one-shot containers)" bash -c "docker inspect $n | grep -q BEANLOG_MIGRATE_BACKUP"
    docker rm -f $n >/dev/null
    check "the real serving container's configuration holds none of them at all" bash -c "! docker inspect beanlog | grep -qE 'MIGRATION_DATABASE|ADMIN_DATABASE|BEANLOG_MIGRATE'"
}

stage_forward() {
    say "forward: migrate a RESTORED old-schema backup forward, then a fresh install straight to head"
    # Take a clean backup at HEAD, and a separate negative fixture with a
    # postgres-owned domain. The next step intentionally restores old data.
    local clean foreign out rc
    clean="$(bash "$B/backup.sh" --label identity-clean | tail -1)" || exit 1
    check "identity-preserving restore drill at head" bash "$B/restore.sh" drill "$clean" --identity /root/rehearsal-age-key.txt
    psqlq "CREATE DOMAIN public.rehearsal_foreign_owner AS integer" >/dev/null || exit 1
    foreign="$(bash "$B/backup.sh" --label foreign-owner | tail -1)" || exit 1
    psqlq "DROP DOMAIN public.rehearsal_foreign_owner" >/dev/null || exit 1
    out="$(bash "$B/restore.sh" drill "$foreign" --identity /root/rehearsal-age-key.txt 2>&1)"; rc=$?
    if [ "$rc" -ne 0 ] && [[ "$out" == *"rehearsal_foreign_owner is owned by postgres"* && "$out" != *"DRILL OK"* ]]; then
        echo "PASS restore drill refused a foreign owner"
    else
        echo "FAIL foreign ownership check (rc=$rc)"; FAILS=$((FAILS+1))
    fi
    # The previous release cannot validate the new revision. A failed
    # pg_post_restore must leave the app stopped and report no success.
    out="$(bash "$B/restore.sh" live "$clean" --identity /root/rehearsal-age-key.txt --yes --image "$IMG1" 2>&1)"; rc=$?
    if [ "$rc" -ne 0 ] && [[ "$out" == *"pg_post_restore FAILED"* && "$out" != *"restore complete"* ]]; then
        echo "PASS failed pg_post_restore returned nonzero without reporting restore complete"
    else
        echo "FAIL failed post-restore verification (rc=$rc)"; FAILS=$((FAILS+1))
    fi
    check_out "failed restore left the application stopped" false docker inspect beanlog --format '{{.State.Running}}'
    old="$(jq -r .schema_revision $(cat $WORK/backup-dir)/metadata.json)"; echo "old-schema backup: $(cat $WORK/backup-dir) (schema $old)"
    bash $B/restore.sh live "$(cat $WORK/backup-dir)" --identity /root/rehearsal-age-key.txt --yes --image $IMG1 2>&1 | grep -E "restore complete|row counts" | sed 's/^/  /'
    check_out "database restored at the old schema" "$old" psqlq 'select version_num from alembic_version'
    bash $B/deploy.sh $IMG3 2>&1 | grep -E "backup gate|Running upgrade|deployed|NOT" | sed 's/^/  /'
    new="$(psqlq 'select version_num from alembic_version')"
    [ "$new" != "$old" ] && echo "PASS restored backup migrated forward $old -> $new" || { echo "FAIL not migrated"; FAILS=$((FAILS+1)); }
    for u in a b; do python3 -I $B/rehearsal/seed.py verify $HOST $CA $WORK/state-$u.json >/dev/null && echo "PASS account $u intact after migrate-forward of a restored backup" || { echo "FAIL $u"; FAILS=$((FAILS+1)); }; done
    echo "-- fresh server: destroy everything, install straight to head --"
    ( set -a; . /etc/atlas/controller.env; set +a; export ATLAS_HOME=/var/lib/atlas; /usr/local/bin/atlas apps stop beanlog; /usr/local/bin/atlas apps delete beanlog --yes ) >/dev/null 2>&1
    docker rm -f beanlog-pg >/dev/null; docker volume rm beanlog-beta-pg beanlog-beta-data beanlog-beta-secrets >/dev/null; rm -rf /etc/beanlog/secrets /var/lib/beanlog/current /var/lib/beanlog/previous
    bash $B/pg-init.sh $IMG3 2>&1 | tail -1
    bash $B/deploy.sh $IMG3 --skip-backup-first-install 2>&1 | grep -E "deployed|NOT" | sed 's/^/  /'
    check_out "fresh install is at the same head" "$new" psqlq 'select version_num from alembic_version'
    check "fresh install ready over HTTPS" HTTPS -f https://$HOST/health/ready
}

lastline() { tail -1 /var/lib/beanlog/releases.log; }
fld() { lastline | awk -F'\t' -v k="$1" '{for (i=1;i<=NF;i++) if (index($i,k"=")==1) print substr($i,length(k)+2)}'; }
ninv() { psqlq 'select count(*) from registration_invite'; }
rev_now() { psqlq 'select version_num from alembic_version'; }

stage_failpaths() {
    say "failpaths: failed deploys are recorded; rollback acts on the record; rollback of a rollback goes the other way"
    S1="$(rev_now)"; echo "start: image $(cat /var/lib/beanlog/current), schema $S1"
    echo "-- A: the backup gate fails after the app was stopped (no recipient) --"
    mv /etc/beanlog/backup.recipients /etc/beanlog/backup.recipients.off
    bash $B/deploy.sh $IMG3 >$WORK/fa.out 2>&1; rc=$?; mv /etc/beanlog/backup.recipients.off /etc/beanlog/backup.recipients
    tail -3 $WORK/fa.out | sed 's/^/  /'
    [ $rc -ne 0 ] && [ "$(fld result)" = FAILED ] && [ "$(fld schema)" = "$S1>$S1" ] && echo "PASS gate failure recorded as FAILED with the schema unchanged ($(fld schema))" || { echo "FAIL gate-failure record: rc=$rc $(lastline)"; FAILS=$((FAILS+1)); }
    for _ in $(seq 1 20); do HTTPS -fsS https://$HOST/health/ready >/dev/null 2>&1 && break; sleep 2; done
    check "the previous container was started again automatically" HTTPS -f https://$HOST/health/ready
    echo "-- B: N fails AFTER the migration (Atlas rejects the spec: cpus 9) --"
    n0="$(ninv)"
    cp /etc/beanlog/beta.env $WORK/beta.env.good; echo 'BETA_APP_CPUS=9' >> /etc/beanlog/beta.env
    bash $B/deploy.sh $IMG3 >$WORK/fb.out 2>&1; rc=$?; cp $WORK/beta.env.good /etc/beanlog/beta.env
    tail -4 $WORK/fb.out | sed 's/^/  /'
    B2="$(fld backup)"; echo "  record: $(lastline)"
    [ $rc -ne 0 ] && [ "$(fld result)" = FAILED ] && [ "$(fld prev)" = "$IMG1" ] && [ "$(fld schema)" = "$S1>$(rev_now)" ] && [ "$(rev_now)" != "$S1" ] \
        && echo "PASS failure after migration recorded: FAILED, prev=$IMG1, gate backup $(basename $B2), schema $(fld schema)" || { echo "FAIL post-migration record"; FAILS=$((FAILS+1)); }
    case "$B2" in *pre-deploy) echo "PASS the recorded restore point is the gate backup of N (pre-deploy)";; *) echo "FAIL restore point is $B2"; FAILS=$((FAILS+1));; esac
    out="$(bash $B/rollback.sh 2>&1)"; rc=$?
    [ $rc -ne 0 ] && echo "$out" | grep -q 'changed the schema' && echo "PASS code-only rollback refused after the failed migration" || { echo "FAIL not refused"; FAILS=$((FAILS+1)); }
    echo "-- C: write after B2, then rollback --restore returns to B2 and N-1 --"
    mkinvite w-after-b2 >/dev/null; n1="$(ninv)"
    bash $B/rollback.sh --restore --identity /root/rehearsal-age-key.txt 2>&1 | grep -E "last record|safety backup|restore complete|rolled back" | sed 's/^/  /'
    [ "$(rev_now)" = "$S1" ] && [ "$(docker inspect beanlog --format '{{.Config.Image}}')" = "$IMG1" ] && [ "$(ninv)" = "$n0" ] \
        && echo "PASS ended on N-1 ($IMG1) at schema $S1 with the post-B2 write gone (invites $n1 -> $n0)" || { echo "FAIL restore rollback: schema $(rev_now) invites $(ninv) (want $n0)"; FAILS=$((FAILS+1)); }
    [ "$(fld result)" = ROLLBACK ] && [ "$(fld prev)" = "$IMG3" ] && case "$(fld backup)" in *pre-rollback) true;; *) false;; esac \
        && echo "PASS ROLLBACK recorded: prev=$IMG3 (the image just left), backup=safety backup ($(basename $(fld backup))), schema $(fld schema)" || { echo "FAIL rollback record: $(lastline)"; FAILS=$((FAILS+1)); }
    for u in a b; do python3 -I $B/rehearsal/seed.py verify $HOST $CA $WORK/state-$u.json >/dev/null && echo "PASS account $u intact after the restore rollback" || { echo "FAIL $u"; FAILS=$((FAILS+1)); }; done
    echo "-- D: rollback of the rollback goes forward again, with the data from just before the first rollback --"
    bash $B/rollback.sh --restore --identity /root/rehearsal-age-key.txt 2>&1 | grep -E "last record|rolled back" | sed 's/^/  /'
    [ "$(docker inspect beanlog --format '{{.Config.Image}}')" = "$IMG3" ] && [ "$(rev_now)" != "$S1" ] && [ "$(ninv)" = "$n1" ] \
        && echo "PASS forward again: image $IMG3, schema $(rev_now), the write made after B2 is back (invites $n1)" || { echo "FAIL rollback of a rollback: $(docker inspect beanlog --format '{{.Config.Image}}') $(rev_now) $(ninv)"; FAILS=$((FAILS+1)); }
    echo "-- E: and once more back to N-1 (restores the second safety backup) --"
    bash $B/rollback.sh --restore --identity /root/rehearsal-age-key.txt 2>&1 | grep -E "rolled back" | sed 's/^/  /'
    [ "$(docker inspect beanlog --format '{{.Config.Image}}')" = "$IMG1" ] && [ "$(rev_now)" = "$S1" ] && [ "$(ninv)" = "$n0" ] && echo "PASS back on $IMG1 at $S1 (invites $n0)" || { echo "FAIL third flip"; FAILS=$((FAILS+1)); }
    echo "-- F: a code-only failure is rolled back code-only (cpus 9 on the SAME schema) --"
    echo 'BETA_APP_CPUS=9' >> /etc/beanlog/beta.env
    bash $B/deploy.sh $IMG2 >$WORK/ff.out 2>&1; rc=$?; cp $WORK/beta.env.good /etc/beanlog/beta.env
    [ $rc -ne 0 ] && [ "$(fld result)" = FAILED ] && [ "$(fld schema)" = "$S1>$S1" ] && echo "PASS same-schema failure recorded ($(fld schema))" || { echo "FAIL F record $(lastline)"; FAILS=$((FAILS+1)); }
    bash $B/rollback.sh 2>&1 | grep -E "rolled back" | sed 's/^/  /'
    [ "$(docker inspect beanlog --format '{{.Config.Image}}')" = "$IMG1" ] && echo "PASS code-only rollback to $IMG1 worked" || { echo "FAIL code-only rollback"; FAILS=$((FAILS+1)); }
    for u in a b; do python3 -I $B/rehearsal/seed.py verify $HOST $CA $WORK/state-$u.json >/dev/null && echo "PASS account $u intact" || { echo "FAIL $u"; FAILS=$((FAILS+1)); }; done
}

stage_concurrent() {
    say "concurrent: writes during the backup must not break the recorded counts; the drill still passes"
    # an independent writer: one auto-committing insert every 30 ms into a table the app also uses (own session, own transactions)
    printf "insert into auth_throttle(scope,key_hash,window_started_at,failures) values ('churn', md5(random()::text)||md5(random()::text), now(), 1);\n\\watch i=0.03 c=900\n" \
        | docker exec -i beanlog-pg psql -U postgres -d beanlog -q -X >/dev/null 2>&1 &
    CH=$!
    sleep 1
    echo 1 > $WORK/a-live; a0="$(psqlq 'select count(*) from auth_throttle')"
    for i in 1 2 3; do
        dir="$(bash $B/backup.sh --label concurrent$i 2>&1 | tail -1)"
        rec="$(jq '.table_counts.auth_throttle' $dir/metadata.json)"; live="$(psqlq 'select count(*) from auth_throttle')"
        echo "  backup $i: recorded auth_throttle=$rec, live now=$live (writes continued during the backup)"; [ "$live" -gt "$rec" ] || echo 0 > $WORK/a-live
        bash $B/restore.sh drill "$dir" --identity /root/rehearsal-age-key.txt 2>&1 | grep -E "DRILL|MISMATCH|differs|FAILED" | sed 's/^/    /'
        [ "${PIPESTATUS[0]}" = 0 ] && echo "PASS drill $i equals the recorded counts with writers active" || { echo "FAIL drill $i"; FAILS=$((FAILS+1)); }
    done
    wait $CH 2>/dev/null
    psqlq "delete from auth_throttle where scope='churn'" >/dev/null
    a1="$(psqlq 'select count(*) from auth_throttle')"; [ "$(cat $WORK/a-live 2>/dev/null || echo 1)" -gt 0 ] && echo "PASS the writers really ran (live rows exceeded the recorded counts in every round)" || { echo "FAIL no concurrent writes happened"; FAILS=$((FAILS+1)); }
}

stage_retention() {
    say "retention: labelled backups are never pruned and do not count; unlabelled ones follow daily/weekly/monthly"
    R=/var/backups/beanlog; ref="$(ls -1d $R/beanlog-*Z-concurrent1 | head -1)"
    inc="$(bash $B/backup.sh --label incident 2>&1 | tail -1)"; echo "incident backup: $(basename $inc)"
    for d in $(seq 2 60); do
        ts="$(date -u -d "-$d days" +%Y%m%dT030000Z)"; cp -a "$ref" "$R/beanlog-$ts"
    done
    echo "  created 59 synthetic daily backups (copies of a real one) over 60 days; plain dirs now: $(ls -1d $R/beanlog-*Z | wc -l)"
    bash $B/backup.sh 2>&1 | grep -c '^retention: delete' | sed 's/^/  deleted by this run: /'
    plain="$(ls -1d $R/beanlog-*Z | wc -l)"; echo "  plain dirs after: $plain"
    [ "$plain" -le 14 ] && [ "$plain" -ge 8 ] && echo "PASS unlabelled backups thinned to the daily/weekly/monthly set ($plain kept, bound 7+4+3)" || { echo "FAIL plain count $plain"; FAILS=$((FAILS+1)); }
    [ -d "$inc" ] && echo "PASS the incident-labelled backup survived" || { echo "FAIL incident backup pruned"; FAILS=$((FAILS+1)); }
    [ "$(ls -1d $R/beanlog-*-concurrent* | wc -l)" = 3 ] && echo "PASS all labelled concurrent* backups survived" || { echo "FAIL labelled pruned"; FAILS=$((FAILS+1)); }
    new="$(ls -1d $R/beanlog-*Z | tail -1)"; [ "$(date -u -d "@$(cat /var/lib/beanlog/last-backup-epoch)" +%Y%m%d)" = "$(basename $new | cut -c9-16)" ] && echo "PASS the newest backup was kept"
    for d in $(seq 2 60); do rm -rf "$R/beanlog-$(date -u -d "-$d days" +%Y%m%dT030000Z)"; done
    for i in 1 2 3; do rm -rf $R/beanlog-*-concurrent$i; done
    check "backup-verify with the identity proves decryptability" bash $B/backup-verify.sh "$inc" --identity /root/rehearsal-age-key.txt
    check "backup-verify rejects a wrong identity" bash -c "age-keygen -o /tmp/wk.txt >/dev/null 2>&1; ! bash $B/backup-verify.sh $inc --identity /tmp/wk.txt >/dev/null 2>&1; rm -f /tmp/wk.txt"
}

stage_locking() {
    say "locking: one beta operation at a time"
    L=/run/lock/beanlog-beta.lock
    ( flock 9; sleep 12 ) 9>>$L & HP=$!
    sleep 1
    out="$(bash $B/deploy.sh $IMG1 2>&1)"; rc=$?; echo "$out" | tail -1 | sed 's/^/  deploy: /'
    [ $rc -ne 0 ] && echo "$out" | grep -q 'another beta operation' && echo "PASS deploy refuses while the lock is held" || { echo "FAIL deploy not refused"; FAILS=$((FAILS+1)); }
    for c in "backup.sh" "rollback.sh" "restore.sh drill /var/backups/beanlog/x --identity /root/rehearsal-age-key.txt" "migrate.sh $IMG1"; do :; done
    out="$(bash $B/rollback.sh 2>&1)"; rc=$?; [ $rc -ne 0 ] && echo "$out" | grep -q 'another beta operation' && echo "PASS rollback refuses while the lock is held" || { echo "FAIL rollback"; FAILS=$((FAILS+1)); }
    out="$(bash $B/backup.sh --label locktest 2>&1)"; rc=$?; [ $rc -ne 0 ] && echo "$out" | grep -q 'another beta operation' && echo "PASS an interactive backup refuses while the lock is held" || { echo "FAIL backup"; FAILS=$((FAILS+1)); }
    t0=$SECONDS; out="$(BETA_LOCK_WAIT=60 bash $B/backup.sh --label locktest 2>&1)"; rc=$?; dt=$((SECONDS-t0))
    [ $rc -eq 0 ] && [ $dt -ge 8 ] && echo "PASS the timer-style backup (BETA_LOCK_WAIT) waited ${dt}s for the lock and then succeeded" || { echo "FAIL waiting backup rc=$rc dt=$dt"; FAILS=$((FAILS+1)); }
    wait $HP 2>/dev/null
    check "lock is free again and a deploy-style lock can be taken" bash -c "source $B/lib.sh; BETA_LOCK_HELD=; acquire_lock"
    rm -rf /var/backups/beanlog/beanlog-*-locktest
    out="$(bash $B/restore.sh drill /nonexistent --identity /root/rehearsal-age-key.txt 2>&1)"; echo "$out" | tail -1 | sed 's/^/  /'
    grep -q 'BETA_LOCK_WAIT' /etc/systemd/system/beanlog-backup.service && echo "PASS the backup unit waits up to 20 minutes for the lock"
}

stage_validate() {
    say "validate: configuration guards"
    export BETA_ETC=/tmp/beta-etc-test; mkdir -p $BETA_ETC
    t() { printf 'BETA_BASE_DOMAIN=%s\nBETA_TLS=%s\nBETA_ACME_EMAIL="%s"\n' "$1" "$2" "$3" > $BETA_ETC/beta.env; ( source $B/lib.sh; load_config ) >/dev/null 2>&1; }
    t beta.example.com internal "" && { echo "FAIL internal TLS accepted for a public domain"; FAILS=$((FAILS+1)); } || echo "PASS BETA_TLS=internal refused for beta.example.com"
    t beta.localhost internal "" && echo "PASS BETA_TLS=internal accepted for *.localhost" || { echo "FAIL localhost refused"; FAILS=$((FAILS+1)); }
    t beta.example.com acme "not an email" && { echo "FAIL bad ACME e-mail accepted"; FAILS=$((FAILS+1)); } || echo "PASS invalid BETA_ACME_EMAIL refused"
    t beta.example.com acme "ops@example.com" && echo "PASS valid ACME e-mail accepted" || { echo "FAIL good e-mail refused"; FAILS=$((FAILS+1)); }
    t beta.example.com wrong "" && { echo "FAIL unknown TLS mode accepted"; FAILS=$((FAILS+1)); } || echo "PASS unknown BETA_TLS refused"
    printf 'BETA_BASE_DOMAIN=beta.localhost\nBETA_PG_IMAGE=postgres:18-alpine\n' > "$BETA_ETC/beta.env"
    if ( source "$B/lib.sh"; load_config ) >/dev/null 2>&1; then
        echo "FAIL floating PostgreSQL image accepted"; FAILS=$((FAILS+1))
    else
        echo "PASS floating PostgreSQL image refused"
    fi
    unset BETA_ETC; rm -rf /tmp/beta-etc-test
    echo "-- audit.sh sees a non-loopback publish and a UDP listener --"
    n=beanlog-audit-probe-$$; docker run -d --name $n -p 192.168.5.1:18080:8080 --entrypoint sleep "$PG_HELPER" 60 >/dev/null
    BETA_AUDIT_ALLOW_PORTS=53 bash $B/audit.sh 2>&1 | grep FAIL | sed 's/^/  /'
    BETA_AUDIT_ALLOW_PORTS=53 bash $B/audit.sh >/dev/null 2>&1 && { echo "FAIL audit missed a publish on a specific non-loopback IP"; FAILS=$((FAILS+1)); } || echo "PASS audit flags a publish on a specific non-loopback IP"
    # The PostgreSQL helper declares a data volume even when it only runs sleep.
    docker rm -fv "$n" >/dev/null
    python3 -I -c "import socket,time;s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.bind(('0.0.0.0',19999));time.sleep(6)" & UP=$!
    sleep 1; out="$(BETA_AUDIT_ALLOW_PORTS=53 bash $B/audit.sh 2>&1)"; echo "$out" | grep -q 'UDP listener' && echo "PASS audit flags a UDP listener" || { echo "FAIL UDP not flagged"; FAILS=$((FAILS+1)); }
    kill $UP 2>/dev/null; wait $UP 2>/dev/null
    BETA_AUDIT_ALLOW_PORTS=53 bash $B/audit.sh >/dev/null 2>&1 && echo "PASS audit clean again" || { echo "FAIL audit not clean afterwards"; FAILS=$((FAILS+1)); }
}

stage_rotate() {
    say "rotate: database role passwords rotate through stdin and the stack keeps working"
    old="$(cat /etc/beanlog/secrets/master/pg-app.pass)"
    bash $B/secrets.sh rotate app 2>&1 | tail -1 | sed 's/^/  /'
    [ "$(cat /etc/beanlog/secrets/master/pg-app.pass)" != "$old" ] && echo "PASS master file changed" || { echo "FAIL password unchanged"; FAILS=$((FAILS+1)); }
    check "the old app password is refused by PostgreSQL" bash -c "! docker run --rm --network atlas-network -e PGPASSWORD=$old -v /etc/beanlog/secrets/app/ca.crt:/ca.crt:ro $PG_HELPER psql 'host=beanlog-pg user=beanlog_app dbname=beanlog sslmode=verify-full sslrootcert=/ca.crt' -c 'select 1'"
    ( set -a; . /etc/atlas/controller.env; set +a; export ATLAS_HOME=/var/lib/atlas; /usr/local/bin/atlas apps restart beanlog >/dev/null 2>&1 )
    for _ in $(seq 1 30); do HTTPS -fsS https://$HOST/health/ready >/dev/null 2>&1 && break; sleep 2; done
    check "app is ready with the rotated password (secrets volume re-read on restart)" HTTPS -f https://$HOST/health/ready
    check "no argument list or docker inspect shows the new password" bash -c "! docker inspect beanlog beanlog-pg | grep -qF \"$(cat /etc/beanlog/secrets/master/pg-app.pass)\""
    bash $B/secrets.sh rotate maint 2>&1 | tail -1 | sed 's/^/  /'
    check "ops.sh works with the rotated maintenance password" bash $B/ops.sh status
    bash $B/secrets.sh rotate owner 2>&1 | tail -1 | sed 's/^/  /'
    check "migrate.sh works with the rotated owner password" bash $B/migrate.sh $(cat /var/lib/beanlog/current) --confirmed-backup
}

stage_restart() {
    say "restart: containers recover on their own (restart policy), controller and Caddy restart cleanly"
    echo "(the Docker daemon itself is NOT restarted here: the daemon is shared with other test work)"
    # A crash is simulated by SIGKILL on the container's main process from the host. (`docker kill` and `docker stop`
    # count as deliberate stops and the unless-stopped policy then leaves the container down; see the runbook.)
    kill -9 "$(docker inspect -f '{{.State.Pid}}' beanlog)" "$(docker inspect -f '{{.State.Pid}}' beanlog-pg)"
    for _ in $(seq 1 60); do HTTPS -fsS https://$HOST/health/ready >/dev/null 2>&1 && break; sleep 2; done
    check "after a SIGKILL of the app and PostgreSQL processes the stack is ready again without intervention" HTTPS -f https://$HOST/health/ready
    docker inspect beanlog beanlog-pg --format '  {{.Name}} restarts={{.RestartCount}} status={{.State.Status}}'
    systemctl restart atlas-controller; sleep 3
    check "controller restart leaves the app serving and the controller answering" bash -c "curl -fsS --cacert $CA --resolve $HOST:443:127.0.0.1 https://$HOST/health/ready >/dev/null && source /opt/beanlog/deploy/beta/lib.sh && BETA_STATE=/var/lib/beanlog; load_config; atlasctl apps list >/dev/null"
    systemctl restart caddy; sleep 3
    check "Caddy restart: HTTPS back, same certificate authority" HTTPS -f https://$HOST/health/ready
}

stage_measure() {
    say "measure: resources of the running beta stack (idle, then under light load)"
    echo "-- idle --"
    docker stats --no-stream --format '  {{.Name}}: mem {{.MemUsage}} ({{.MemPerc}}) cpu {{.CPUPerc}}' beanlog beanlog-pg atlas-proxy
    for u in caddy atlas-controller; do echo "  $u: $(systemctl show $u -p MemoryCurrent --value | awk '{printf "%.1f MiB", $1/1048576}')"; done
    free -m | sed 's/^/  /'
    echo "-- load: 300 authenticated reads + 20 photo reads + 10 sign-ins, 4 in parallel --"
    cat > $WORK/load.py <<'PY'
import json, sys, time, concurrent.futures as cf
sys.path.insert(0, "/opt/beanlog/deploy/beta/rehearsal")
import importlib.util
spec = importlib.util.spec_from_file_location("seed", "/opt/beanlog/deploy/beta/rehearsal/seed.py")
src = open("/opt/beanlog/deploy/beta/rehearsal/seed.py").read().replace("\nmain()\n", "\n")
ns = {}; exec(compile(src, "seed", "exec"), ns)
host, ca = sys.argv[1], sys.argv[2]
st = json.load(open(sys.argv[3]))
tok = ns["login"](host, ca, st["email"], st["password"])
def read(i):
    s, _ = ns["call"](host, ca, "GET", f"/api/v1/bags/{st['bag_id']}", token=tok); return s
def photo(i):
    s, b = ns["call"](host, ca, "GET", f"/api/v1/photos/{st['photo_id']}/file", token=tok); return s
def signin(i):
    try: ns["login"](host, ca, st["email"], st["password"]); return 200
    except AssertionError: return 0
t0 = time.time(); res = []
with cf.ThreadPoolExecutor(4) as ex:
    res += list(ex.map(read, range(300))); res += list(ex.map(photo, range(20))); res += list(ex.map(signin, range(10)))
print("requests", len(res), "ok", sum(1 for r in res if r == 200), "seconds %.1f" % (time.time() - t0))
PY
    ( for _ in $(seq 1 12); do docker stats --no-stream --format '{{.Name}} {{.MemUsage}} {{.CPUPerc}}' beanlog beanlog-pg atlas-proxy; sleep 1; done > $WORK/stats-load.txt ) &
    SP=$!
    python3 -I $WORK/load.py $HOST $CA $WORK/state-a.json; wait $SP
    echo "-- peak samples during load (highest memory and CPU seen per container) --"
    awk '{n=$1; split($2,m,"MiB"); mem=m[1]+0; cpu=$5+0; if(mem>M[n])M[n]=mem; if(cpu>C[n])C[n]=cpu} END{for(n in M) printf "  %s: peak mem %.1f MiB, peak cpu %.1f%%\n", n, M[n], C[n]}' $WORK/stats-load.txt
    echo "-- disk --"
    docker system df --format '  {{.Type}}: {{.Size}} (reclaimable {{.Reclaimable}})'
    df -h / | sed 's/^/  /'
    docker volume ls -q | grep '^beanlog' | while read -r v; do echo "  volume $v: $(docker run --rm --network none -v $v:/v:ro "$PG_HELPER" du -sk /v 2>/dev/null | cut -f1) KiB"; done
}

stage_cleanup() {
    say "cleanup: remove everything this rehearsal installed (CLEAN_KEEP_IMAGES=1 keeps the built images and Docker build cache)"
    systemctl disable --now beanlog-backup.timer beanlog-healthcheck.timer atlas-controller caddy beanlog-docker-user.service 2>&1 | grep -v Removed | sed 's/^/  /' || true
    ( set -a; . /etc/atlas/controller.env 2>/dev/null; set +a; export ATLAS_HOME=/var/lib/atlas
      /usr/local/bin/atlas apps stop beanlog >/dev/null 2>&1; /usr/local/bin/atlas apps delete beanlog --yes >/dev/null 2>&1 ) || true
    docker rm -f beanlog beanlog-pg atlas-proxy >/dev/null 2>&1 || true
    docker network rm atlas-network >/dev/null 2>&1 || true
    docker volume rm beanlog-beta-data beanlog-beta-pg beanlog-beta-secrets >/dev/null 2>&1 || true
    docker volume ls -q --filter label=beanlog.drill=1 | xargs -r docker volume rm >/dev/null 2>&1 || true
    if [ "${CLEAN_KEEP_IMAGES:-0}" != 1 ]; then docker rmi beanlog:rehearsal-1 beanlog:rehearsal-2 beanlog:rehearsal-3 >/dev/null 2>&1 || true; fi
    ufw --force disable >/dev/null 2>&1 || true; ufw --force reset >/dev/null 2>&1 || true
    iptables -D DOCKER-USER -d 169.254.169.254/32 -j REJECT 2>/dev/null || true
    rm -f /etc/systemd/system/atlas-controller.service /etc/systemd/system/beanlog-*.service /etc/systemd/system/beanlog-*.timer
    rm -rf /etc/systemd/system/caddy.service.d /etc/systemd/journald.conf.d/beanlog.conf
    # Only undo packages this install added. dpkg refuses to remove dependencies
    # still in use instead of scheduling additional packages for removal.
    if [ -s "$WORK/packages-before" ]; then
        local pkg added=()
        for pkg in caddy ufw age rsync jq libjq1 libonig5 libpopt0 debian-keyring debian-archive-keyring apt-transport-https; do
            if ! grep -Fxq "$pkg" "$WORK/packages-before" && [ "$(dpkg-query -W -f='${db:Status-Status}' "$pkg" 2>/dev/null)" = installed ]; then
                added+=("$pkg")
            fi
        done
        if [ "${#added[@]}" -gt 0 ]; then
            check "removed packages added by the rehearsal" env DEBIAN_FRONTEND=noninteractive dpkg --purge "${added[@]}"
        fi
        echo "  packages differing from before: $(comm -3 "$WORK/packages-before" <(installed_packages) | tr '\n' ' ')"
    fi
    rm -f /etc/apt/sources.list.d/caddy-stable.list /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    rm -rf /var/lib/caddy /etc/caddy /usr/local/share/ca-certificates/Caddy* 
    getent passwd atlas >/dev/null && userdel atlas; getent group atlas >/dev/null && groupdel atlas || true
    rm -rf /var/lib/atlas /etc/atlas /etc/beanlog /var/lib/beanlog /var/backups/beanlog /var/backups/beanlog-offsite /var/lib/beanlog-rehearsal
    rm -f /usr/local/bin/atlas /usr/local/bin/atlas-controller /root/rehearsal-age-key.txt
    # daemon.json: drop the two log keys the installer added (no daemon restart: the daemon is shared)
    if [ "${CLEAN_KEEP_IMAGES:-0}" != 1 ] && command -v python3 >/dev/null; then
        python3 -I -c "import json;p='/etc/docker/daemon.json';d=json.load(open(p));d.pop('log-driver',None);d.pop('log-opts',None);json.dump(d,open(p,'w'),indent=2)"
    fi
    systemctl daemon-reload; systemctl restart systemd-journald
    if [ "${CLEAN_KEEP_IMAGES:-0}" != 1 ]; then rm -rf /opt/beanlog /opt/atlas-bin; fi
    echo "-- state after cleanup --"
    docker ps -a --format '  container: {{.Names}} {{.Status}}'; docker network ls --format '  network: {{.Name}}'; docker volume ls -q | sed 's/^/  volume: /'
    iptables -S | md5sum | sed 's/^/  iptables md5: /'; getent passwd atlas caddy | sed 's/^/  user: /'
}
stage_all() {
    for s in prep install build stack verify seed spoof backup disaster release failpaths schema concurrent retention locking validate ops rotate http scrub restart measure forward; do "stage_$s" || true; done
    say "TOTAL FAILURES: $FAILS"
}

case "${1:-}" in
    prep) stage_prep ;; install) stage_install ;; build) stage_build ;; stack) stage_stack ;; verify) stage_verify ;; seed) stage_seed ;; spoof) stage_spoof ;; backup) stage_backup ;; disaster) stage_disaster ;; release) stage_release ;; restart) stage_restart ;; measure) stage_measure ;; rotate) stage_rotate ;; failpaths) stage_failpaths ;; concurrent) stage_concurrent ;; retention) stage_retention ;; locking) stage_locking ;; validate) stage_validate ;; http) stage_http ;; scrub) stage_scrub ;; forward) stage_forward ;; cleanup) stage_cleanup ;; all) stage_all ;; ops) stage_ops ;; schema) stage_schema ;;
    *) sed -n 2,6p "$0"; exit 2 ;;
esac
echo "stage ${1} done; failures so far: $FAILS"
exit $((FAILS>0))
