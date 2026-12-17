#!/usr/bin/env bash
# Print the current multi-arch index digests of the base images and the PostgreSQL image, ready to paste.
# Needs network and a Docker daemon with buildx. It changes nothing: review, edit Dockerfile / beta.env, rebuild,
# rehearse (deploy/beta/rehearsal), commit. Digest of the INDEX (not one platform) so amd64 and arm64 both resolve.
set -euo pipefail
for ref in node:24-alpine python:3.12-slim-bookworm "${1:-postgres:18-alpine}"; do
    d="$(docker buildx imagetools inspect "$ref" | awk '/^Digest:/{print $2; exit}')"
    printf '%s@%s\n' "$ref" "$d"
done
