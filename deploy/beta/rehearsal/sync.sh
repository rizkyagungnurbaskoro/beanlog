#!/usr/bin/env bash
# Mac side: copy the tracked source tree and the Atlas Linux binaries into the disposable Colima VM.
# Refuses anything but the atlas-test profile with the atlas.test.disposable=true daemon label (never Docker Desktop).
#   sync.sh ATLAS_BIN_DIR        e.g. a directory with atlas and atlas-controller built for linux/arm64
set -euo pipefail
PROFILE="${REHEARSAL_PROFILE:-atlas-test}"
ROOT="$(git rev-parse --show-toplevel)"
BIN="${1:?usage: sync.sh ATLAS_BIN_DIR}"
vm() { colima ssh -p "$PROFILE" -- "$@"; }
info="$(vm docker info --format '{{.Name}}|{{.OperatingSystem}}|{{json .Labels}}')"
case "$info" in *"Docker Desktop"*) echo "refusing: Docker Desktop" >&2; exit 1;; esac
[[ "$info" == *'atlas.test.disposable=true'* ]] || { echo "refusing: daemon lacks the atlas.test.disposable=true label" >&2; exit 1; }
# Keep local environment files and runtime data out of both release trees.
sources=(. ':(exclude,glob)**/.env*' ':(exclude)backend/data')
vm sudo rm -rf /opt/beanlog /opt/atlas-bin
vm sudo rm -rf /opt/beanlog-prev
vm sudo mkdir -p /opt/beanlog /opt/atlas-bin
( cd "$ROOT" && git ls-files -z -co --exclude-standard -- "${sources[@]}" | COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata --null -T - -cf - ) | vm sudo tar --warning=no-unknown-keyword -xf - -C /opt/beanlog
COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata -C "$BIN" -cf - . | vm sudo tar --warning=no-unknown-keyword -xf - -C /opt/atlas-bin
# Previous release (schema one step behind) for the forward-migration rehearsal: PREV_REF=<commit>
if [ -n "${PREV_REF:-}" ]; then
    vm sudo mkdir -p /opt/beanlog-prev
    git -C "$ROOT" archive "$PREV_REF" -- "${sources[@]}" | vm sudo tar --warning=no-unknown-keyword -xf - -C /opt/beanlog-prev
fi
vm sudo chmod -R go-w /opt/beanlog
vm sudo ls /opt/beanlog/deploy/beta | head -3
