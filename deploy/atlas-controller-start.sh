#!/bin/sh
# Start the Atlas controller at login, once Docker is ready, without duplicating a controller that is
# already running (a hand-started one keeps working; this exits 0 and launchd leaves it alone).
# Target of the launchd agent local.beanlog.atlas-controller (see deploy/install-ops.sh).
set -eu
export HOME=${HOME:?}
export PATH="/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin:$HOME/.docker/bin"
export DOCKER_HOST=${DOCKER_HOST:-unix://$HOME/.docker/run/docker.sock}
LOG=$HOME/.atlas/controller.log
say() { printf '%s controller-start: %s\n' "$(date '+%Y/%m/%d %H:%M:%S')" "$*" >> "$LOG"; }
i=0
until docker info >/dev/null 2>&1; do
  i=$((i+1)); [ $i -gt 120 ] && { say "Docker was not ready after 10 minutes; launchd will retry"; exit 1; }
  sleep 5
done
if lsof -nP -iTCP:9000 -sTCP:LISTEN >/dev/null 2>&1 || pgrep -x atlas-controller >/dev/null 2>&1; then
  say "a controller is already running; nothing to do"; exit 0
fi
[ -f "$HOME/.config/atlas/controller.env" ] || { say "missing ~/.config/atlas/controller.env"; exit 1; }
set -a; . "$HOME/.config/atlas/controller.env"; set +a
say "starting atlas-controller"
cd "$HOME"
exec "$HOME/.atlas/bin/atlas-controller" >> "$LOG" 2>&1
