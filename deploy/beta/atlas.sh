#!/usr/bin/env bash
# Atlas CLI with the controller token and base domain loaded from the root-only files (never printed).
#   atlas.sh apps list | apps inspect beanlog | apps logs beanlog | apps stop beanlog | apps start beanlog
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
need_root; load_config; docker_guard
atlasctl "$@"
