#!/bin/sh
# Read-only health check of the connected alpha: Docker, Atlas app, volume, Core health on
# loopback and over the tailnet, anonymous access, Serve/Funnel and the loopback-only listeners.
#   deploy/core-status.sh
APP=beanlog-core
TS=/Applications/Tailscale.app/Contents/MacOS/Tailscale
ok() { printf '  ok    %s\n' "$1"; }; bad() { printf '  FAIL  %s\n' "$1"; FAILED=1; }
FAILED=0
docker info >/dev/null 2>&1 && ok "Docker is running" || { bad "Docker is not running (open Docker Desktop)"; exit 1; }
STATE=$(docker inspect "$APP" --format '{{.State.Status}} {{.State.Health.Status}}' 2>/dev/null || true)
[ "$STATE" = "running healthy" ] && ok "$APP container: $STATE" || bad "$APP container: ${STATE:-missing}"
VOL=$(docker inspect "$APP" --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' 2>/dev/null || true)
[ -n "$VOL" ] && ok "data volume: $VOL" || bad "no /data volume mounted"
[ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8012/health/ready)" = 200 ] && ok "loopback health 200" || bad "loopback health"
[ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8012/api/v1/coffees)" = 401 ] && ok "anonymous API request refused (401)" || bad "anonymous API is not 401"
if [ -x "$TS" ]; then
  HOST=$($TS status --json 2>/dev/null | python3 -c "import json,sys;print(json.load(sys.stdin)['Self']['DNSName'].rstrip('.'))" 2>/dev/null || true)
  if [ -n "$HOST" ]; then
    ok "Tailscale connected as $HOST"
    [ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 8 "https://$HOST/health/ready")" = 200 ] && ok "HTTPS health 200 (certificate verified)" || bad "HTTPS health over the tailnet"
    $TS serve status 2>/dev/null | grep -q "proxy http://127.0.0.1:8012" && ok "Serve points only at 127.0.0.1:8012" || bad "Serve is not configured for Core"
    $TS serve status 2>/dev/null | grep -qi "funnel on" && bad "FUNNEL IS ON (public)" || ok "Funnel is off"
  else bad "Tailscale is not connected"; fi
else bad "Tailscale app not found"; fi
OPEN=$(lsof -nP -iTCP -sTCP:LISTEN 2>/dev/null | grep -E ':(8012|8002|8080|9000) ' | grep -v '127.0.0.1:' || true)
[ -z "$OPEN" ] && ok "ports 8012/8002/8080/9000 listen on loopback only" || { bad "non-loopback listener:"; echo "$OPEN"; }
curl -s --max-time 3 http://127.0.0.1:9000/health | grep -qE '"ok"|unauthorized' && ok "Atlas controller up (management only; Core does not need it)" || echo "  note  Atlas controller is not running (start it to manage apps; Core still serves)"
docker exec "$APP" python -m app.identity.admin status 2>/dev/null | sed 's/^/  info  /'
LAST=$(ls -1d "$HOME"/beanlog-core-backups/scheduled/beanlog-* "$HOME"/beanlog-core-backups/beanlog-* 2>/dev/null | sed 's|.*/\(beanlog-[0-9T]*Z\)$|\1 &|' | sort | tail -1 | cut -d' ' -f2)
if [ -n "$LAST" ]; then
  echo "  info  latest backup: $LAST"
  AGE=$(( $(date +%s) - $(stat -f %m "$LAST") ))
  [ "$AGE" -lt 129600 ] && ok "newest backup is $((AGE/3600)) h old" || bad "newest backup is $((AGE/3600)) h old (over 36 h): check ~/Library/Logs/beanlog-core-backup.log"
else bad "no backup exists"; fi
for l in local.beanlog.backup local.beanlog.atlas-controller local.beanlog.keep-awake-on-ac; do
  launchctl print "gui/$(id -u)/$l" >/dev/null 2>&1 && ok "launchd agent $l loaded" || echo "  note  launchd agent $l is not installed (deploy/install-ops.sh install)"; done
[ "$FAILED" = 0 ] && echo "ALL CHECKS PASSED" || { echo "SOME CHECKS FAILED"; exit 1; }
