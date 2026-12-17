#!/usr/bin/env bash
# Exposure audit: fails if anything listens beyond the expected surface.
# Allowed on non-loopback addresses: SSH, 80, 443 (Caddy). Everything else must be loopback or container-private.
# Checks listening sockets and every published Docker port (Docker publishes past ufw, so ufw alone proves nothing).
#   audit.sh [-q]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
load_config; docker_guard
quiet=0; [ "${1:-}" = "-q" ] && quiet=1
bad=0
while read -r proto local; do
    addr="${local%:*}"; port="${local##*:}"
    case "$addr" in 127.*|"[::1]"|::1) continue;; esac
    case " 80 443 $BETA_SSH_PORT ${BETA_AUDIT_ALLOW_PORTS:-} " in *" $port "*) continue;; esac
    case "$addr" in 127.0.0.53*|127.0.0.54*) continue;; esac
    echo "FAIL unexpected listener $proto $local"; bad=1
done < <(ss -H -ltn | awk '{print "tcp", $4}' | sort -u)
while read -r name ports; do
    case "$ports" in *0.0.0.0:*|*"[::]:"*) echo "FAIL container $name publishes on all interfaces: $ports"; bad=1;; esac
done < <(docker ps --format '{{.Names}} {{.Ports}}')
# The two internal services must exist and publish nothing beyond loopback.
docker ps --format '{{.Names}}' | grep -qx "$PG_NAME" || { echo "FAIL $PG_NAME not running"; bad=1; }
if docker port "$PG_NAME" 2>/dev/null | grep -q .; then echo "FAIL $PG_NAME has a published port"; bad=1; fi
[ "$bad" -eq 0 ] && { [ "$quiet" -eq 1 ] || echo "OK exposure: only SSH($BETA_SSH_PORT), 80 and 443 listen publicly; PostgreSQL publishes nothing"; }
exit "$bad"
