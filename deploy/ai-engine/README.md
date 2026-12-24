# Private AI engine deployment preparation

This is a local-preparation template for the mock-only Go engine. It is not an
Atlas controller change or a deployable release. The current BeanLog beta Atlas
spec requires a host port; this service instead needs Atlas support for joining
the `beanlog-backend` private network with no host port or public ingress. The
template records that intended shape for owner review.

## Image and local verification

Build only through the disposable `atlas-test` daemon, for example:

```sh
docker --context colima-atlas-test build --platform linux/arm64 \
  -f ai-engine/Dockerfile -t beanlog-ai-engine:local ai-engine
```

The Dockerfile pins multi-architecture index digests for the Go build image
and the Distroless static runtime. The final image contains only the static
engine, a tiny file-to-environment entrypoint, a loopback readiness probe, and
the mock configuration. It runs as UID/GID 65532 with a read-only root
filesystem, no Linux capabilities, no published ports, and bounded resources.

For a local run, create an internal Docker network and attach the engine and a
temporary test client to it. The engine listens on `0.0.0.0:8090` inside that
network; do not use `-p` or publish the port. Its `/health/live` and
`/health/ready` endpoints are unauthenticated by the engine contract, but stay
reachable only to containers on the private network or from the engine's own
loopback namespace. The manifest's `readiness.path` gates service availability.

## Service token

The engine's existing contract reads `ENGINE_SERVICE_TOKEN`. The image entrypoint
supports `ENGINE_SERVICE_TOKEN_FILE`: mount the operator-managed service token
at `/run/secrets/engine-service-token` with read-only access and restrictive
permissions readable by the container user (UID/GID 65532, or an equivalent
owner/group grant). The entrypoint reads it, puts the value in `ENGINE_SERVICE_TOKEN`
for the engine process, removes the file-path variable, and never logs the
value. The manifest contains only the path and volume name, never a token.
For the local rehearsal use a synthetic token only; do not copy any live or
production secret.

## Failure, startup and rollback

The engine has no database or durable state. Its `/health/ready` route is the
startup gate; a failed or stopped container should remain unavailable to
BeanLog. The backend's existing sanitized `assistant_unavailable` response is
the expected user-facing behavior, with no fallback provider or new retry
path. The backend integration is in `backend/app/assistant` and its tests cover
that mapping; it has not been confirmed against a running engine.

For a future deployment, first start the candidate engine and wait for
`/health/ready` before changing BeanLog's private engine URL. If readiness
fails, leave BeanLog pointed at the previously healthy service. If a later
engine release fails, restore the last known-good image digest and service
spec, then wait for readiness again. Because the engine is stateless, rollback
does not restore data. No Atlas controller, ingress, TLS, production secret,
or live deployment is changed by this preparation.
