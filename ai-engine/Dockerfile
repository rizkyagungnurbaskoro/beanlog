# Multi-platform index pins, matching the BeanLog production image convention.
FROM golang:1.27.5-bookworm@sha256:d4287285014a0f2664e06158c254c19ac707abbdc2120e66cf6a5b6b6d29ed8f AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . ./
ARG TARGETARCH=arm64
RUN CGO_ENABLED=0 GOOS=linux GOARCH=${TARGETARCH} go build -trimpath -ldflags='-s -w' -o /out/engine ./cmd/engine \
    && CGO_ENABLED=0 GOOS=linux GOARCH=${TARGETARCH} go build -trimpath -ldflags='-s -w' -o /out/secret-entrypoint ./cmd/secret-entrypoint \
    && CGO_ENABLED=0 GOOS=linux GOARCH=${TARGETARCH} go build -trimpath -ldflags='-s -w' -o /out/healthcheck ./cmd/healthcheck

FROM gcr.io/distroless/static-debian12:nonroot@sha256:afa5c872c891853ca7fcf1f12c3edb23f7eeef36189728842dd51042ff57f7ab
COPY --from=build --chown=65532:65532 /out/engine /engine
COPY --from=build --chown=65532:65532 /out/secret-entrypoint /secret-entrypoint
COPY --from=build --chown=65532:65532 /out/healthcheck /healthcheck
COPY --chown=65532:65532 config-atlas.yaml.example /etc/beanlog-ai/config.yaml
USER 65532:65532
WORKDIR /
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 CMD ["/healthcheck"]
ENTRYPOINT ["/secret-entrypoint", "/engine", "-config", "/etc/beanlog-ai/config.yaml"]
