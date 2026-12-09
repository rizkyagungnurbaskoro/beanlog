# Roadmap

| Phase | Scope | Status |
|---|---|---|
| 1 | Engineering bootstrap: Claude Code agents/skills/rules, docs, cleanup | Done (merged to main) |
| 2 | Database foundation: config, SQLAlchemy engine/session, Alembic, test harness | Done (merged to main, `d7018f9`) |
| 3B | Coffee catalog API: roasters, coffees, roaster tasting notes, favorites, wishlist, archive, search/filter/sort/pagination | Done (merged to main, `7f25b8d`) |
| 3C | Purchased bags, append-only inventory ledger, lifecycle, idempotency, freshness, money | Done (merged to main, `fa50a01`) |
| 3D | Coffee photography | Done (merged to main, `2ce6689`) |
| 3E | Visual identity and design system | Done (merged to main, `5cfdf13`) |
| 3F | Functional frontend: Overview, Library, Inventory, Roasters, Wishlist | Done (merged to main, `5cfdf13`) |
| 3G | Integration, browser verification, preview data, local launch | Done (merged to main, `5cfdf13`) |
| 4 | Brewing Lab: equipment, versioned recipes, brew sessions with exactly-once inventory deduction, reviews, experiments, recommendations, comparisons | Done (merged to main) |
| 5 | Sensory Journal (brew reviews + independent tastings), cupping sessions with blind mode, exploration visits with photos, coffee comparison and descriptive summaries | Done (merged to main) |
| 6 | Coffee Intelligence: overview, Taste DNA, recommendations, brewing, spending, inventory and exploration intelligence (ADR-9) | Done (merged to main) |
| 7 (platform) | Docker, persistent volume, private Atlas alpha (`docs/deployment.md`); CI later | Alpha deployed 2026-12-09 (localhost only) |
| 7A | Core identity and workspaces: accounts, device sessions, workspace ownership of every record, public ids, sign-in UI, isolation tests (ADR-10, `docs/identity-and-workspaces.md`) | Implemented on `feat/identity-workspaces`; alpha not upgraded |
| 7B | PostgreSQL production readiness: second first-class backend, roles + RLS, parity, locking, concurrency tests, SQLite→PostgreSQL import, backup/restore (ADR-11, `docs/postgresql.md`) | Implemented on `feat/postgresql-readiness`; alpha and Atlas unchanged |
| 7C | Authoritative sync contract and historical Brew Bench import: change feed with cursors, typed idempotent mobile operations, offline brews with explicit stock-conflict resolution, atomic idempotent import with provenance, recipe-template contract, desktop import/conflict UI (ADR-12, `docs/sync.md`) | Implemented on `feat/sync-import`; Brew Bench, Vapor and the alpha unchanged |
| 7D | Mobile client adoption of the contract (Brew Bench local store, durable outbox), per the owner | Not started |
| 8+ | Private connectivity, cut-over, mobile feature allocation (`docs/product-convergence.md` §9) | Not started |

Order of phases 3–6 is **Proposed**; owner may re-prioritise.
