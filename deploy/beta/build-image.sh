#!/usr/bin/env bash
# Build the BeanLog image on the server from the release source tree (no registry needed for the beta).
#   build-image.sh TAG [SOURCE_DIR]     TAG like beanlog:beta-20261217-a1b2c3d (never reuse, never "latest")
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"
need_root; docker_guard
TAG="${1:?usage: build-image.sh TAG [SOURCE_DIR]}"; SRC="${2:-$BETA_HOME}"
case "$TAG" in *:latest|latest) die "never use the latest tag";; beanlog:*) ;; *) die "tag must look like beanlog:<release>";; esac
docker image inspect "$TAG" >/dev/null 2>&1 && die "$TAG already exists; tags are never reused"
[ -f "$SRC/Dockerfile" ] && [ -f "$SRC/.dockerignore" ] || die "$SRC is not a BeanLog source tree"
docker build --pull=false -t "$TAG" "$SRC"
log "built $TAG ($(docker image inspect "$TAG" --format '{{.Id}}'))"
