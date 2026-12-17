#!/usr/bin/env bash
# Host firewall (finding A-9). Idempotent.
#   ufw: default deny inbound; allow SSH (rate limited), 80, 443.
#   DOCKER-USER (separate systemd unit, beanlog-docker-user.service): traffic FORWARDED from containers to the cloud metadata
#   address 169.254.169.254 (instance credentials) is rejected. It does not filter traffic to the host itself or
#   between containers; those are covered by loopback-only bindings and ufw.
# ufw does not filter Docker-published ports; that is why nothing is published beyond loopback (audit.sh checks it).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
need_root; load_config
command -v ufw >/dev/null || die "ufw is not installed"
ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null
ufw limit "$BETA_SSH_PORT/tcp" >/dev/null
ufw allow 80/tcp >/dev/null
ufw allow 443/tcp >/dev/null
ufw --force enable >/dev/null
systemctl daemon-reload
systemctl enable --now beanlog-docker-user.service
ufw status verbose
iptables -S DOCKER-USER
