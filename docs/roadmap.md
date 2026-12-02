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
| 7 | Platform: Docker, persistent volume, CI, private Atlas alpha (see `docs/atlas-readiness.md`); public auth/tenancy later | Planned |

Order of phases 3–6 is **Proposed**; owner may re-prioritise.
