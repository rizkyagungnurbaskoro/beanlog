# BeanLog

A coffee journal and "Coffee OS" for specialty coffee enthusiasts: keep the beans you buy, brew them with versioned recipes, write
down what you taste, and learn from your own history. Each person's data lives in a private workspace behind an invite-only account.

**Status:** public v0.1 source release; the hosted product remains an invite-only closed beta and is not deployed publicly. The
authoritative record is the [beta readiness ledger](docs/beta-readiness.md); the current summary is at the top of
[docs/progress.md](docs/progress.md).

## Why it exists
Coffee notes usually end up scattered across apps and screenshots, and the numbers that matter (dose, water, grind, days off roast, what a
bag cost, how much is left) never meet the taste notes. BeanLog keeps them in one place so a brew can deduct exactly one dose from a bag
and a tasting can be compared with the recipe that produced it. Recommendations are **deterministic rules over your own data** and explain
their basis; there is no AI service and no paid dependency.

## What it does
| Area | What you can do |
|---|---|
| Library and Inventory | Roasters, coffees, photos, wishlist, purchased bags with an append-only stock ledger, freshness and low-stock signals |
| Brewing Lab | Equipment, immutable recipe versions, brew sessions with exactly-once stock deduction, reviews, experiments, comparisons |
| Sensory Journal and Exploration | Tastings, cupping sessions with blind mode, cafe visits with photos, side-by-side comparison |
| Intelligence | Taste profile, recommendations, brewing, spending, inventory and exploration summaries, each with its evidence |
| Accounts | Invite-only registration, device sessions, password and operator-assisted recovery, account export and deletion |
| Phone sync | A versioned sync contract for the Brew Bench iOS app: offline brews, idempotent operations, change feed ([docs/sync.md](docs/sync.md)) |

## Architecture
```mermaid
flowchart LR
  subgraph Clients
    SPA["React 19 SPA<br/>TypeScript, Vite"]
    IOS["Brew Bench (iOS)<br/>separate repository"]
  end
  subgraph Server["One Linux host (closed beta)"]
    CADDY["Caddy<br/>TLS, forwarded headers"]
    PROXY["Atlas proxy<br/>routes by host name"]
    API["BeanLog container<br/>FastAPI, one process<br/>serves the API and the SPA"]
    PG[("PostgreSQL 18<br/>row-level security<br/>four roles")]
    FILES[("Volume<br/>photos, feedback")]
    BK["Encrypted backups<br/>age, nightly, off-server copy"]
  end
  SPA -->|HTTPS| CADDY
  IOS -->|"sync contract v1"| CADDY
  CADDY --> PROXY --> API
  API --> PG
  API --> FILES
  PG -.-> BK
  FILES -.-> BK
```
SQLite remains the default for local development and the personal alpha; PostgreSQL is a second first-class backend selected by the
connection URL ([docs/postgresql.md](docs/postgresql.md)). Design decisions are recorded as ADRs in
[docs/architecture.md](docs/architecture.md); the closed-beta operations are in [docs/beta/operator-runbook.md](docs/beta/operator-runbook.md).

## Engineering notes
- **Isolation by construction:** every record belongs to a workspace; isolation is enforced by query filters, a SQL guard, database
  triggers and, on PostgreSQL, forced row-level security, with a cross-account test suite (78 routes in the multi-user acceptance run).
- **Exactly-once stock:** brews deduct from an append-only ledger through idempotency keys; corrections and voids are ledger entries.
- **Verified, not assumed:** the [ledger](docs/beta-readiness.md) records its gates: the full PostgreSQL 16 tier at 1537 passed / 270 skipped
  (checkpoint 4), browser acceptance 23/23, multi-user HTTP acceptance 112/112 on SQLite and PostgreSQL 16, and a 158-check Linux rehearsal of
  the deployment package (checkpoint 3). The backend suite on SQLite was last run on 2026-12-21: 1483 passed, 337 skipped. The same ledger lists what
  is **not** verified: amd64 images, PostgreSQL 15, and everything that needs a real server, domain and certificate.
- **Privacy:** photo metadata is stripped on upload, request bodies are capped, and backups are encrypted before they touch the disk.

## Stack
FastAPI · SQLAlchemy 2 · Alembic · SQLite and PostgreSQL · React 19 · TypeScript · Vite · Caddy · Atlas (self-hosted PaaS) · Docker

## Run locally
Use two terminals, both starting from the repository root.

**Terminal 1 — prepare the database and create the first account:**
```bash
cd backend
uv venv --seed --python 3.12 .venv
uv pip install --python .venv/bin/python --require-hashes -r requirements-dev.lock.txt
.venv/bin/python -m alembic upgrade head
.venv/bin/python -m app.identity.admin create-account --email you@example.com --name "You"
```
The account command prompts for the new password twice without echoing it. Registration is closed by default, so this operator command is the first-account bootstrap; no invite is needed for it.

**Terminal 1 — start the backend:**
```bash
.venv/bin/python -m uvicorn app.main:app --reload   # http://127.0.0.1:8000/health
```

**Terminal 2 — start the frontend:**
```bash
cd frontend
npm ci
npm run dev                                         # http://127.0.0.1:5173
```
Open http://127.0.0.1:5173 and sign in with the account created in terminal 1.

## Configuration and database
Defaults need no setup (SQLite at `backend/data/beanlog.db`, ignored by Git). To override, see `backend/.env.example`. Migrations and tests: [docs/development.md](docs/development.md).

## Docs
- [Architecture](docs/architecture.md) · [Development](docs/development.md) · [Roadmap](docs/roadmap.md)
- [Contributing](CONTRIBUTING.md) · [Security policy and private vulnerability reporting](SECURITY.md)
- Design: [directions](docs/design/directions.md) · [design system](docs/design/design-system.md) · [user flows](docs/design/user-flows.md)

## Licence
BeanLog is released under the [MIT License](LICENSE), copyright 2026 Rizky Agung Nurbaskoro. Third-party software and fonts keep their own
licences: see [docs/third-party/](docs/third-party/) and [frontend/public/third-party/NOTICES.md](frontend/public/third-party/NOTICES.md).
Publishing the source does not open the service: the hosted product is an invite-only closed beta.
