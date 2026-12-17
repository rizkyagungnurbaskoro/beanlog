#!/usr/bin/env bash
# Health monitor for the beta host; run by beanlog-healthcheck.timer every 5 minutes, or by hand.
# Prints one OK/FAIL/WARN line per check. Alerts (journal + optional BETA_ALERT_CMD) only after two consecutive
# failing runs, and once more on recovery, so a short redeploy does not page anyone.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
need_root; load_config; docker_guard
fails=(); warns=()
ok() { echo "OK   $1"; }
fail() { echo "FAIL $1"; fails+=("$1"); }
warn() { echo "WARN $1"; warns+=("$1"); }

CA=(); [ "$BETA_TLS" = internal ] && CA=(--cacert "$(caddy_root_ca)")
if out="$(https_local "${CA[@]}" -f "https://$PUBLIC_HOST/health/ready" 2>&1)"; then ok "https readiness ($out)"; else fail "https readiness: $(echo "$out" | head -c 120)"; fi

state() { docker inspect -f "$2" "$1" 2>/dev/null || echo missing; }
for c in "$BETA_APP" atlas-proxy "$PG_NAME"; do
    s="$(state "$c" '{{.State.Status}}')"; [ "$s" = running ] && ok "container $c running" || fail "container $c is $s"
    rc="$(state "$c" '{{.RestartCount}}')"; [ "$rc" = missing ] || [ "$rc" -le 5 ] || warn "container $c restarted $rc times"
    oom="$(state "$c" '{{.State.OOMKilled}}')"; [ "$oom" != true ] || fail "container $c was OOM-killed"
done
h="$(state "$PG_NAME" '{{.State.Health.Status}}')"; [ "$h" = healthy ] && ok "postgres healthy" || fail "postgres health $h"
systemctl is-active --quiet atlas-controller && ok "atlas-controller active" || warn "atlas-controller not active (app keeps serving; atlas commands unavailable)"
systemctl is-active --quiet caddy && ok "caddy active" || fail "caddy not active"

for p in / /var/lib/docker; do
    u="$(df --output=pcent "$p" 2>/dev/null | tail -1 | tr -dc 0-9)"
    [ -z "$u" ] || { [ "$u" -lt 85 ] && ok "disk $p ${u}%" || fail "disk $p ${u}% full"; }
done
avail="$(awk '/MemAvailable/{a=$2}/MemTotal/{t=$2}END{printf "%d", a*100/t}' /proc/meminfo)"
[ "$avail" -ge 8 ] && ok "memory available ${avail}%" || warn "memory available only ${avail}%"

age_of() { [ -s "$1" ] && echo $(( ($(date +%s) - $(cat "$1")) / 3600 )) || echo 9999; }
b="$(age_of "$BETA_STATE/last-backup-epoch")"; [ "$b" -le 36 ] && ok "last backup ${b}h ago" || fail "last backup ${b}h ago (limit 36h)"
if [ -n "$BETA_BACKUP_RSYNC_DEST" ]; then o="$(age_of "$BETA_STATE/last-offsite-epoch")"; [ "$o" -le 36 ] && ok "off-server copy ${o}h ago" || fail "off-server copy ${o}h ago"; fi
d="$(age_of "$BETA_STATE/last-drill-epoch")"; [ "$d" -le 840 ] && ok "last restore drill ${d}h ago" || warn "no restore drill in 35 days"

if [ "$BETA_TLS" = internal ]; then ok "public certificate check skipped (Caddy internal CA issues 12-hour certificates and renews them itself)"
elif echo | openssl s_client -connect 127.0.0.1:443 -servername "$PUBLIC_HOST" 2>/dev/null | openssl x509 -noout -checkend $((14*86400)) >/dev/null 2>&1; then ok "public certificate valid > 14 days"; else fail "public certificate expires within 14 days or is unreadable"; fi
openssl x509 -in "$SECRETS/pg/server.crt" -noout -checkend $((30*86400)) >/dev/null 2>&1 && ok "postgres certificate valid > 30 days" || warn "postgres certificate expires within 30 days (secrets.sh renew-cert)"
"$HERE/audit.sh" -q >/dev/null 2>&1 && ok "exposure audit" || fail "exposure audit (run audit.sh)"

prev="$(cat "$BETA_STATE/health.fails" 2>/dev/null || echo 0)"
if [ "${#fails[@]}" -gt 0 ]; then
    n=$((prev + 1)); echo "$n" > "$BETA_STATE/health.fails"
    [ "$n" -eq 2 ] && alert "beanlog beta UNHEALTHY: ${fails[*]}"
    exit 1
fi
echo 0 > "$BETA_STATE/health.fails"
[ "$prev" -ge 2 ] && alert "beanlog beta recovered"
[ "${#warns[@]}" -gt 0 ] && logger -t beanlog-beta -p user.warning -- "warnings: ${warns[*]}"
exit 0
