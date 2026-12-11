#!/bin/sh
# Refuse to redeploy a BeanLog Core spec that would mount a different volume than the running
# container uses. After a restore the live app runs on the *restored* volume; a committed spec
# that still names the old one would quietly roll the data back (the old volume is intact).
#   deploy/core-redeploy-check.sh SPEC.json [APP_NAME]
set -eu
[ $# -ge 1 ] || { echo "usage: $0 SPEC.json [APP_NAME]" >&2; exit 2; }
SPEC=$1
APP=${2:-$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['name'])" "$SPEC")}
WANT=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['volumes'][0]['name'])" "$SPEC")
HAVE=$(docker inspect "$APP" --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' 2>/dev/null || true)
if [ -z "$HAVE" ]; then echo "core-redeploy-check: $APP is not running; nothing to compare (first deployment)"; exit 0; fi
if [ "$WANT" != "$HAVE" ]; then
  echo "REFUSING: $SPEC mounts volume '$WANT' but the running $APP uses '$HAVE'." >&2
  echo "Update the spec's volumes[0].name to '$HAVE' (or confirm you really want to switch volumes)." >&2
  exit 1
fi
echo "core-redeploy-check: $APP and $SPEC both use volume $HAVE"
