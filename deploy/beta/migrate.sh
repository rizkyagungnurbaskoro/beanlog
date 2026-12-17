#!/usr/bin/env bash
# Apply the schema of IMAGE with the owner role in a one-shot container (never in the serving container).
#   migrate.sh IMAGE [--confirmed-backup]
# Without --confirmed-backup an existing older schema is refused by the image's own preflight.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
need_root; load_config; docker_guard
IMAGE="${1:?usage: migrate.sh IMAGE [--confirmed-backup]}"
extra=()
[ "${2:-}" = "--confirmed-backup" ] && extra=(-e BEANLOG_MIGRATE_BACKUP=confirmed)
oneshot migrate "$IMAGE" -e BEANLOG_MIGRATE=1 "${extra[@]}" -- -m app.ops.preflight
