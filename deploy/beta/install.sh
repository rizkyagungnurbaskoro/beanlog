#!/usr/bin/env bash
# Install the closed-beta host stack on a fresh Ubuntu 24.04 server (run as root, idempotent).
#   install.sh [--atlas-bin DIR] [--no-firewall]     everything up to "ready for the first deploy"
#   install.sh timers                                enable the backup and health timers (after the first deploy)
# It installs: Docker Engine (if absent), Atlas (binaries from --atlas-bin, controller as a systemd unit bound to
# 127.0.0.1 with a token), Caddy (TLS ingress), ufw + DOCKER-USER rules, log retention, and the directory layout.
# It creates no secret values beyond random ones on this host, and prints none. Source tree expected at /opt/beanlog.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
need_root
export DEBIAN_FRONTEND=noninteractive

if [ "${1:-}" = timers ]; then
    systemctl enable --now beanlog-backup.timer beanlog-healthcheck.timer
    systemctl list-timers 'beanlog-*' --no-pager
    exit 0
fi
ATLAS_BIN=""; FIREWALL=1
while [ $# -gt 0 ]; do case "$1" in
    --atlas-bin) ATLAS_BIN="$2"; shift 2;; --no-firewall) FIREWALL=0; shift;; *) die "unknown option $1";; esac; done

grep -qi '^ID=ubuntu' /etc/os-release || log "WARNING: written for Ubuntu 24.04 LTS; other distributions are untested"
install -d -m 0750 "$BETA_ETC"
if [ ! -r "$BETA_ETC/beta.env" ]; then
    install -m 0640 "$HERE/beta.env.example" "$BETA_ETC/beta.env"
    die "created $BETA_ETC/beta.env from the example: edit BETA_BASE_DOMAIN (and the rest), then run this again"
fi
load_config
[ "$BETA_BASE_DOMAIN" != beta.example.com ] || die "BETA_BASE_DOMAIN is still the example value"

log "1/9 packages"
apt-get update -qq
apt-get install -y -qq ca-certificates curl gnupg jq ufw age rsync openssl debian-keyring debian-archive-keyring apt-transport-https >/dev/null

log "2/9 Docker Engine"
if ! command -v docker >/dev/null; then
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" > /etc/apt/sources.list.d/docker.list
    apt-get update -qq
    apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin >/dev/null
fi
systemctl enable --now docker >/dev/null 2>&1 || true
docker_guard
major="$(docker version --format '{{.Server.Version}}' | cut -d. -f1)"
[ "$major" -ge 28 ] || die "Docker Engine $major is older than 28 (Atlas requirement)"
# Default log rotation for every container (Atlas and the PostgreSQL container also set it explicitly).
want='{"log-driver":"json-file","log-opts":{"max-size":"10m","max-file":"3"}}'
dj=/etc/docker/daemon.json; [ -s "$dj" ] || echo '{}' > "$dj"
if ! jq -e --argjson w "$want" '. as $c | ($w | to_entries | all(.key as $k | $c[$k] == $w[$k]))' "$dj" >/dev/null; then
    jq --argjson w "$want" '. + $w' "$dj" > "$dj.new" && mv "$dj.new" "$dj"
    systemctl restart docker; wait_for 60 "docker" docker info
    log "daemon.json updated (log rotation) and Docker restarted"
fi

log "3/9 log retention (journald)"
install -D -m 0644 "$HERE/journald-beanlog.conf" /etc/systemd/journald.conf.d/beanlog.conf
systemctl restart systemd-journald

log "4/9 Atlas user, directories, binaries"
getent passwd atlas >/dev/null || useradd --system --user-group --home-dir /var/lib/atlas --no-create-home --shell /usr/sbin/nologin atlas
usermod -aG docker atlas
install -d -m 0750 -o atlas -g atlas /var/lib/atlas
install -d -m 0750 /etc/atlas "$BETA_STATE"
if [ -n "$ATLAS_BIN" ]; then
    [ -x "$ATLAS_BIN/atlas" ] && [ -x "$ATLAS_BIN/atlas-controller" ] || die "$ATLAS_BIN must hold atlas and atlas-controller"
    [ ! -f "$ATLAS_BIN/SHA256SUMS" ] || ( cd "$ATLAS_BIN" && sha256sum -c --ignore-missing SHA256SUMS >/dev/null ) || die "Atlas checksum mismatch"
    install -m 0755 "$ATLAS_BIN/atlas" /usr/local/bin/atlas; install -m 0755 "$ATLAS_BIN/atlas-controller" /usr/local/bin/atlas-controller
fi
[ -x /usr/local/bin/atlas ] && [ -x /usr/local/bin/atlas-controller ] || die "Atlas binaries missing: build them (Atlas scripts/build.sh) and pass --atlas-bin DIR (DIR holds atlas and atlas-controller for this CPU)"
/usr/local/bin/atlas version

log "5/9 Atlas controller configuration (loopback only, token auth; the token never leaves this file)"
envf="$ATLAS_ENV"
[ -e "$envf" ] || { umask 077; : > "$envf"; }
chmod 0600 "$envf"; chown root:root "$envf"
grep -q '^ATLAS_API_TOKEN=.\{32,\}' "$envf" || { grep -v '^ATLAS_API_TOKEN=' "$envf" > "$envf.new" || true; printf 'ATLAS_API_TOKEN=%s\n' "$(openssl rand -hex 32)" >> "$envf.new"; mv "$envf.new" "$envf"; chmod 0600 "$envf"; }
setkv() { grep -v "^$1=" "$envf" > "$envf.new" || true; printf '%s=%s\n' "$1" "$2" >> "$envf.new"; mv "$envf.new" "$envf"; chmod 0600 "$envf"; }
setkv DOCKER_HOST unix:///var/run/docker.sock
setkv ATLAS_CONTROLLER_ADDR 127.0.0.1:9000
setkv ATLAS_BASE_DOMAIN "$BETA_BASE_DOMAIN"

log "6/9 private network, Atlas proxy, controller"
ensure_network
runuser -u atlas -- env ATLAS_HOME=/var/lib/atlas DOCKER_HOST=unix:///var/run/docker.sock ATLAS_BASE_DOMAIN="$BETA_BASE_DOMAIN" /usr/local/bin/atlas init
install -m 0644 "$HERE"/systemd/atlas-controller.service "$HERE"/systemd/beanlog-docker-user.service \
    "$HERE"/systemd/beanlog-backup.service "$HERE"/systemd/beanlog-backup.timer \
    "$HERE"/systemd/beanlog-healthcheck.service "$HERE"/systemd/beanlog-healthcheck.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now atlas-controller
wait_for 30 "atlas controller" atlasctl apps list
log "controller answers (apps: $(atlasctl apps list 2>&1 | wc -l) lines); unauthenticated request must be refused:"
code="$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:9000/apps)"; [ "$code" = 401 ] || die "controller answered $code without a token"

log "7/9 Caddy (TLS ingress)"
if ! command -v caddy >/dev/null; then
    curl -fsSL https://dl.cloudsmith.io/public/caddy/stable/gpg.key | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    curl -fsSL https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt -o /etc/apt/sources.list.d/caddy-stable.list
    chmod 0644 /usr/share/keyrings/caddy-stable-archive-keyring.gpg /etc/apt/sources.list.d/caddy-stable.list
    apt-get update -qq; apt-get install -y -qq caddy >/dev/null
fi
if [ "$BETA_TLS" = internal ]; then tls_line='	tls internal'; else tls_line=''; fi
if [ -n "${BETA_ACME_EMAIL:-}" ]; then email_line="	email $BETA_ACME_EMAIL"; else email_line=''; fi
proxy_addr="${ATLAS_PROXY_ADDR:-127.0.0.1:8080}"
sed -e "s|__HOST__|$PUBLIC_HOST|" -e "s|^__TLS_LINE__\$|$tls_line|" -e "s|^__EMAIL_LINE__\$|$email_line|" \
    -e "s|__ATLAS_PROXY_ADDR__|$proxy_addr|" "$HERE/caddy/Caddyfile.tmpl" > /etc/caddy/Caddyfile
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1 || { caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile; die "Caddyfile invalid"; }
install -D -m 0644 "$HERE/caddy/caddy-limits.conf" /etc/systemd/system/caddy.service.d/beanlog.conf
systemctl daemon-reload; systemctl enable caddy >/dev/null; systemctl restart caddy

log "8/9 directories"
install -d -m 0700 "${BETA_BACKUP_DIR:-/var/backups/beanlog}"
[ -s "$BETA_BACKUP_RECIPIENTS" ] || log "NOTE: $BETA_BACKUP_RECIPIENTS is missing: put your age PUBLIC key there before the first backup"

log "9/9 firewall"
if [ "$FIREWALL" -eq 1 ]; then "$HERE/firewall.sh" >/dev/null; log "ufw enabled (SSH $BETA_SSH_PORT, 80, 443) and DOCKER-USER rule installed"
else log "skipped (--no-firewall): run firewall.sh before exposing the server"; fi
log "install complete. Next: build-image.sh, pg-init.sh, deploy.sh (docs/beta/operator-runbook.md, 'First deployment')"
