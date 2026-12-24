# BeanLog AI engine (mock milestone)

This is a standalone Go module implementing `../docs/ai/engine-contract-v1.md`.
BeanLog's Python backend calls it only when `BEANLOG_AI_ENGINE_URL` and
`BEANLOG_AI_ENGINE_SERVICE_TOKEN` are set (unset by default). Only a deterministic mock
provider is available; the executable refuses any other configured provider
and makes no external network calls.

Copy `config.yaml.example` to a local config file and set the service token in
`ENGINE_SERVICE_TOKEN`. Do not put credentials in YAML. Start locally with:

```sh
ENGINE_SERVICE_TOKEN='local-development-token' go run ./cmd/engine -config config.yaml
```

The default listener is `127.0.0.1:8090`. The service token is required for
turn creation, tool results, and cancellation. Health endpoints are
unauthenticated. In deployment, keep the service private and mount the token
from secret configuration. Identical turn replays are retained in memory for
10 minutes; this milestone does not persist turns across process restarts.

Automated tests use Go's loopback-only `httptest` server and do not bind a
public or fixed port.
