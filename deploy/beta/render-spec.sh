#!/usr/bin/env bash
# Render the secret-free Atlas spec for IMAGE into stdout (values come from /etc/beanlog/beta.env only).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
load_config
IMAGE="${1:?usage: render-spec.sh IMAGE}"
jq --arg image "$IMAGE" --arg app "$BETA_APP" --arg url "$(url_runtime)" --arg tz "$BETA_TIMEZONE" \
   --arg host "$PUBLIC_HOST" --arg subnet "$BETA_NETWORK_SUBNET" \
   --argjson mem "$BETA_APP_MEMORY_MB" --argjson cpus "$BETA_APP_CPUS" '
   .name=$app | .image=$image | .memory_mb=$mem | .cpus=$cpus
   | .env.BEANLOG_DATABASE_URL=$url | .env.BEANLOG_TIMEZONE=$tz
   | .env.BEANLOG_ALLOWED_HOSTS=$host | .env.BEANLOG_PUBLIC_BASE_URL=("https://" + $host) | .env.BEANLOG_FORWARDED_ALLOW_IPS=$subnet' "$HERE/atlas-beanlog-beta.json"
