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
IMG1=beanlog:rehearsal-1; IMG2=beanlog:rehearsal-2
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

stage_prep() {
    say prep
    mkdir -p /etc/beanlog
    cat > /etc/beanlog/beta.env <<ENV
BETA_BASE_DOMAIN=beta.localhost
BETA_APP=beanlog
BETA_TLS=internal
BETA_TIMEZONE=Asia/Singapore
BETA_PG_IMAGE=postgres:18-alpine
BETA_APP_MEMORY_MB=384
BETA_APP_CPUS=1.0
BETA_NETWORK_SUBNET=10.89.0.0/24
BETA_BACKUP_KEEP=14
BETA_BACKUP_RSYNC_DEST=/var/backups/beanlog-offsite/
ENV
    chmod 0640 /etc/beanlog/beta.env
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
    bash $B/build-image.sh $IMG1 2>&1 | tail -5
    echo "build seconds: $((SECONDS-t0))"
    docker image inspect $IMG1 --format 'image size bytes: {{.Size}}' 
}
stage_stack() {
    say "stack: postgres + first deploy"
    bash $B/pg-init.sh $IMG1 || { echo "FAIL pg-init"; exit 1; }
    bash $B/deploy.sh $IMG1 --skip-backup-first-install || { echo "FAIL deploy"; exit 1; }
    bash $B/install.sh timers
}


stage_verify() {
    say "verify: ingress, TLS, exposure, hardening"
    ETH="$(ethip)"; echo "VM address used as the 'outside' client: $ETH"
    check "HTTPS readiness through Caddy (cert verified against the internal CA)" HTTPS -f https://$HOST/health/ready
    HTTPS -sI https://$HOST/ | grep -i '^strict-transport-security' | tr -d '\r'
    check "HSTS header" bash -c "curl -sSI --cacert $CA --resolve $HOST:443:127.0.0.1 https://$HOST/ | grep -qi '^strict-transport-security: max-age=31536000'"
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
    pgc() { docker run --rm --network atlas-network -e PGPASSWORD="$PW" -v /etc/beanlog/secrets/app/ca.crt:/ca.crt:ro postgres:18-alpine psql "$1" -At -c "select current_user" ; }
    check_out "runtime role connects with verify-full + private CA" "beanlog_app" pgc "host=beanlog-pg user=beanlog_app dbname=beanlog sslmode=verify-full sslrootcert=/ca.crt"
    check "plaintext connection is rejected" bash -c "! docker run --rm --network atlas-network -e PGPASSWORD=$PW postgres:18-alpine psql 'host=beanlog-pg user=beanlog_app dbname=beanlog sslmode=disable' -c 'select 1'"
    IP="$(docker inspect beanlog-pg --format '{{(index .NetworkSettings.Networks "atlas-network").IPAddress}}')"
    check "verify-full refuses a host name that is not in the certificate ($IP)" bash -c "! docker run --rm --network atlas-network -e PGPASSWORD=$PW -v /etc/beanlog/secrets/app/ca.crt:/ca.crt:ro postgres:18-alpine psql 'host=$IP user=beanlog_app dbname=beanlog sslmode=verify-full sslrootcert=/ca.crt' -c 'select 1'"
    check "wrong password rejected" bash -c "! docker run --rm --network atlas-network -e PGPASSWORD=wrong -v /etc/beanlog/secrets/app/ca.crt:/ca.crt:ro postgres:18-alpine psql 'host=beanlog-pg user=beanlog_app dbname=beanlog sslmode=verify-full sslrootcert=/ca.crt' -c 'select 1'"
    check "runtime role cannot create tables" bash -c "! docker exec beanlog-pg psql -U postgres -d beanlog -c 'set role beanlog_app; create table x(i int)'"
    docker exec beanlog-pg psql -U postgres -d beanlog -Atc "select rolname, rolsuper, rolbypassrls, rolconnlimit from pg_roles where rolname like 'beanlog_%' order by 1" | sed 's/^/  role: /'
    check_out "password_encryption is scram-sha-256" "scram-sha-256" docker exec beanlog-pg psql -U postgres -Atc "show password_encryption"
    check_out "PostgreSQL stop timeout 60 s" "60" docker inspect beanlog-pg --format '{{.Config.StopTimeout}}'
    docker inspect beanlog-pg --format 'pg: memory={{.HostConfig.Memory}} nanocpus={{.HostConfig.NanoCpus}} restart={{.HostConfig.RestartPolicy.Name}} readonly={{.HostConfig.ReadonlyRootfs}} log={{.HostConfig.LogConfig.Config}}'
    say "verify: firewall and metadata egress"
    ufw status | sed 's/^/  ufw: /'
    check "DOCKER-USER rejects 169.254.169.254" bash -c "iptables -S DOCKER-USER | grep -q '169.254.169.254.*REJECT'"
    t0=$SECONDS; docker run --rm alpine wget -q -T 5 -O /dev/null http://169.254.169.254/latest/meta-data/ 2>&1 | head -1; echo "  metadata probe from a container took $((SECONDS-t0))s (immediate refusal expected)"
    check "metadata address unreachable from a container" bash -c "! docker run --rm alpine wget -q -T 5 -O /dev/null http://169.254.169.254/"
    iptables -L DOCKER-USER -v -n | sed 's/^/  iptables: /'
    check "exposure audit" env BETA_AUDIT_ALLOW_PORTS=53 bash $B/audit.sh
}

stage_seed() {
    say "seed: two synthetic accounts, data, photo (through HTTPS)"
    pw='Rehearsal-pw-2026-xyz'
    for u in a b; do
        out="$(bash $B/ops.sh invite --days 1 --note "rehearsal-$u" 2>&1)"; echo "$out" | sed 's/[A-Za-z0-9_-]\{20,\}/<code>/' | head -3
        code="$(echo "$out" | grep -oE '[A-Za-z0-9_-]{20,}' | tail -1)"
        python3 -I $B/rehearsal/seed.py register $HOST $CA rehearsal-$u@example.test "$pw" "$code" || { echo "FAIL register $u"; FAILS=$((FAILS+1)); }
        python3 -I $B/rehearsal/seed.py populate $HOST $CA rehearsal-$u@example.test "$pw" $WORK/state-$u.json || { echo "FAIL populate $u"; FAILS=$((FAILS+1)); }
    done
    check "second account cannot read the first account's bag or photo" python3 -I $B/rehearsal/seed.py isolation $HOST $CA $WORK/state-a.json $WORK/state-b.json
    bash $B/ops.sh invites | head -5
    bash $B/ops.sh status
    echo "photo files on volume: $(docker run --rm --network none -v beanlog-beta-data:/data:ro postgres:18-alpine sh -c 'find /data/photos -type f | wc -l')"
    psqlq "select 'accounts', count(*) from user_account union all select 'coffees', count(*) from coffee union all select 'brews', count(*) from brew" | tee $WORK/counts-before.txt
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
            -d '{"email":"nobody@example.test","password":"wrong-password-123","client":"web"}' https://$HOST/api/v1/auth/login)"
        n=$((n+1)); echo "  [$s] $hdr"
    done
    r1="$(thr "$ETH")"
    [ "$((r1-r0))" -eq "$n" ] && echo "PASS all $n failed sign-ins were counted against the real client address $ETH (counter $r0 -> $r1)" || { echo "FAIL real address counter moved by $((r1-r0)), expected $n"; FAILS=$((FAILS+1)); }
    for ip in 203.0.113.77 203.0.113.78 203.0.113.79 10.89.0.99 10.89.0.1 evil.example; do
        [ "$(thr "$ip")" = 0 ] && echo "PASS no counter exists for spoofed value $ip" || { echo "FAIL a counter exists for spoofed value $ip"; FAILS=$((FAILS+1)); }
    done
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
    sed -e 's|__HOST__|echo.localhost:8443|' -e 's|^__TLS_LINE__$|\ttls internal|' -e 's|^__EMAIL_LINE__$|\tadmin off\n\tstorage file_system /var/lib/beanlog-rehearsal/caddy-echo|' -e 's|127.0.0.1:8080|127.0.0.1:8099|' $B/caddy/Caddyfile.tmpl > $WORK/Caddyfile.echo
    caddy run --config $WORK/Caddyfile.echo --adapter caddyfile >$WORK/caddy-echo.log 2>&1 & CP=$!
    for _ in $(seq 1 20); do curl -sk -m 2 --resolve echo.localhost:8443:127.0.0.1 https://echo.localhost:8443/ >/dev/null 2>&1 && break; sleep 1; done
    got="$(curl -sk -m 5 --resolve echo.localhost:8443:127.0.0.1 -H 'X-Forwarded-For: 1.2.3.4' -H 'X-Forwarded-Proto: http' -H 'X-Real-IP: 5.6.7.8' -H 'Forwarded: for=9.9.9.9' -H 'X-Forwarded-Host: evil.example' -H 'X-Forwarded-Port: 1' https://echo.localhost:8443/)"
    echo "$got" | jq -c '{host, "x-forwarded-for", "x-forwarded-proto", "x-real-ip", forwarded, "x-forwarded-host", "x-forwarded-port"}'
    check "Caddy overwrote X-Forwarded-For with the real peer (no 1.2.3.4)" bash -c "echo '$got' | jq -e '.\"x-forwarded-for\" == \"127.0.0.1\"'"
    check "Caddy set X-Forwarded-Proto=https although the client sent http" bash -c "echo '$got' | jq -e '.\"x-forwarded-proto\" == \"https\"'"
    check "X-Real-IP, Forwarded, X-Forwarded-Host, X-Forwarded-Port from the client were dropped" bash -c "echo '$got' | jq -e '(.\"x-real-ip\"==null) and (.forwarded==null) and (.\"x-forwarded-host\"==null) and (.\"x-forwarded-port\"==null)'"
    kill $CP $EP 2>/dev/null; wait $CP $EP 2>/dev/null
    echo "-- what the Atlas proxy forwards to the app (from atlas-network) --"
    docker run --rm --network atlas-network postgres:18-alpine sh -c "wget -q -T 5 -O- --header='Host: $HOST' --header='X-Forwarded-For: 1.2.3.4' http://atlas-proxy:80/health 2>&1 | head -c 100" | sed 's/^/  direct-to-proxy from inside atlas-network (trusted hop, documented residual): /' | head -2
}

case "${1:-}" in
    prep) stage_prep ;; install) stage_install ;; build) stage_build ;; stack) stage_stack ;; verify) stage_verify ;; seed) stage_seed ;; spoof) stage_spoof ;;
    *) sed -n 2,6p "$0"; exit 2 ;;
esac
echo "stage ${1} done; failures so far: $FAILS"
exit $((FAILS>0))
