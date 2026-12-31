# BeanLog documentation

Find the documentation by reader and task. Status notes matter here: several files are proposals or historical records, not descriptions of a deployed public service. The [beta readiness ledger](beta-readiness.md) is the authoritative engineering record.

## Testers and friends

- [Invited beta guide](beta/friend-guide.md) — Account creation, Brew Bench/TestFlight setup, a first brew, beta limits and how to give feedback; the Mac phase-1 runbook instead onboards testers through the web app only.
- [Privacy notice and terms](beta/privacy-and-terms.md) — **Proposed** plain-language privacy and beta terms, with owner contact, hosting and retention placeholders still to resolve.
- [Personal alpha feedback template](personal-alpha-feedback.md) — A reusable format for recording bugs, friction, missing features, sync problems, brewing experience and useful analytics.
- [Ten-minute demo script](portfolio/demo-script.md) — A synthetic-data walkthrough for an interviewer, friend or reviewer, with preview setup and screenshot guidance; it was not run when written.

## Operators and hosting

- [Mac + Tailscale phase-1 runbook](beta/mac-tailnet-runbook.md) — **Proposed** hosting for up to six invited people on the owner's Mac using SQLite and tailnet-only Tailscale Serve, with invitations, backups, updates and explicit unverified steps.
- [Linux closed-beta operator runbook](beta/operator-runbook.md) — Install, operate, update, roll back, back up and restore the rehearsed 3–5-person VPS package, which pins PostgreSQL 18; real DNS, ACME, reboot and amd64 remain unverified.
- [Hosting options and provisioning](beta/hosting-options.md) — Indicative unverified provider prices, owner provisioning inputs, synthetic arm64 sizing measurements and the 158-check Linux rehearsal record.
- [Incident response](beta/incident-response.md) — Severity levels, triage and playbooks for outages, account compromise, breaches, leaked secrets, data loss, full disks and certificate problems on the Linux package.
- [Capacity and scaling](beta/capacity-and-scaling.md) — Recorded synthetic measurements and **Proposed** sizing, backup and growth guidance for 3–4 people, without claims based on real users or amd64.
- [Unverified items and owner steps](beta/unverified-and-owner-steps.md) — A dated checklist explaining blocked checks and giving owner commands; consult the newer ledger checkpoints before treating an item as still open.
- [Connected private alpha](connected-alpha.md) — The Phase 7E record of BeanLog Core on the owner's Mac, private Tailscale access, Brew Bench acceptance, backup/restore and proxy-trust decisions.
- [Personal alpha operations](personal-alpha.md) — The owner's Phase 7E.1 account onboarding, daily use, startup and power behaviour, launchd agents, backups and recovery procedures.
- [Atlas deployment guide](deployment.md) — Private-alpha Atlas specifications, startup gates, deployment and restore procedures, current image inputs, and a comparison with the separate Linux beta package; early Phase 6 status is historical.

## Developers and maintainers

- [Architecture](architecture.md) — Approved constraints, configuration, domain and API details, isolation and sync decisions, ADRs, and the Taste DNA assistant boundary.
- [Development](development.md) — Dependency locks, migrations, preview and frontend workflows, test tiers, backups, personal-data boundaries and agent-tooling notes.
- [Identity and workspaces](identity-and-workspaces.md) — The Phase 7A account, session and workspace model, enforcement layers, threat decisions and operator flows; its branch and deployment status is historical.
- [PostgreSQL](postgresql.md) — The current SQLite/PostgreSQL reference: versions, configuration, roles and RLS, identity functions, schema parity, imports, backup/restore and operational limits.
- [Sync and historical import](sync.md) — The Brew Bench sync-v1 contract for change feeds, typed operations, conflicts, offline brews, imports and recipe templates.
- [Beta account API contract](contracts/beta-account-api.md) — **Proposed**, implemented contract for recovery, email-bound invites, account deletion/export and production HTTP behaviour.
- [Sync-v1 OpenAPI document](contracts/sync-v1/openapi.json) — The generated machine-readable OpenAPI subset for the sync and import endpoints and their schemas.
- [Sync metadata fixture](contracts/sync-v1/meta.response.json) — An example contract-version response with feature flags, limits, server revision and recipe-template registry entries.
- [Bootstrap change-page fixture](contracts/sync-v1/changes.bootstrap-page.response.json) — An example bootstrap page containing coffee changes, a continuation cursor and `has_more: true`.
- [Incremental change-page fixture](contracts/sync-v1/changes.incremental.response.json) — An example completed incremental response with no changes and the next cursor.
- [Operations request fixture](contracts/sync-v1/operations.request.json) — A synthetic batch mixing brew completion, bag and coffee edits, invalid input and a missing dependency.
- [Operations response fixture](contracts/sync-v1/operations.response.json) — Example applied, stock-conflict, stale-revision, rejected and retry outcomes for the mixed operations request.
- [Operation replay fixture](contracts/sync-v1/operations.replay.response.json) — An example idempotent replay result for an already accepted `complete_brew` operation.
- [Five-star rating request fixture](contracts/sync-v1/operations.rating-5.request.json) — Synthetic operations that create, change and clear a brew's `rating_5` without converting it to the ten-point enjoyment scale.
- [Invalid-cursor error fixture](contracts/sync-v1/error.cursor_invalid.response.json) — The error body for a cursor that is not valid for the caller's workspace.
- [Expired-cursor error fixture](contracts/sync-v1/error.cursor_expired.response.json) — The epoch-change error telling a client to discard local sync state and bootstrap again.
- [Private AI engine contract v1](ai/engine-contract-v1.md) — **Proposed** HTTP/SSE boundary for a future private read-only explanation engine, not a claim of an implemented public service.
- [psycopg notice](third-party/psycopg.md) — Versions, LGPL terms, bundled native libraries and integrity hashes for the PostgreSQL driver packages.
- [Bundled font notice](third-party/fonts.md) — The pinned Archivo Fontsource package, SIL OFL 1.1 terms and where the licence is shipped.
- [Web Interface Guidelines licence](third-party/web-interface-guidelines.LICENSE) — The unmodified MIT licence for the vendored Vercel Labs guidelines snapshot.

## Design

- [Visual direction](design/directions.md) — The decided Phase 3E “specimen drawer” rationale, semantic separation and avoided patterns; later type and colour decisions are superseded by the design system.
- [Design system](design/design-system.md) — The implemented “shelf” redesign, its CSS source of truth, tokens, typography, themes, components and page-level behaviour.
- [User flows](design/user-flows.md) — **Proposed**, research-unvalidated concept flows and acceptance examples for adding coffee, brewing, browsing, comparing, tasting and insights.

## QA and acceptance

- [Beta acceptance setup](qa/beta-acceptance.md) — Commands and isolation requirements for the multi-user HTTP and production-mode browser suites, including the scratch Playwright installation.
- [Shared browser authentication helper](qa/auth.mjs) — Loads synthetic credentials and signs Node requests or browser contexts into the real auth endpoints for acceptance suites.
- [Private-alpha UI acceptance](qa/alpha-ui-acceptance.mjs) — A pre-authentication, fictional-data Atlas proxy browser check for routes, rendering, overflow, console errors and failed requests; not part of CI.
- [Brewing Lab acceptance](qa/brewing-lab-acceptance.mjs) — Twenty Phase 4 browser journeys plus console, network, error-state and layout checks against isolated seeded data.
- [Sensory Journal acceptance](qa/sensory-acceptance.mjs) — Twenty-seven Phase 5 journeys covering tastings, cupping and exploration, with synthetic uploads and browser diagnostics.
- [Coffee Intelligence acceptance](qa/intelligence-acceptance.mjs) — Browser checks for the Phase 6 intelligence pages, filters, derived values, errors, inventory effects and layout.
- [Identity and workspace acceptance](qa/identity-acceptance.mjs) — Two-account browser checks for sign-in, sessions, workspace isolation and revocation on an isolated preview.
- [Sync and import acceptance](qa/sync-acceptance.mjs) — End-to-end HTTP sync plus browser journeys for historical import and stock-conflict review using synthetic Brew Bench data.
- [Beta browser acceptance](qa/beta-browser-acceptance.mjs) — Production-mode HTTPS checks for headers and CSP, invites, recovery, export, feedback and account deletion with synthetic accounts.

## Project history and agent notes

- [Progress](progress.md) — The current public-release summary followed by phase-by-phase implementation decisions, verification results and known limitations.
- [Beta readiness ledger](beta-readiness.md) — The authoritative living register of findings, residuals, owner gates and dated checkpoints, including owner-reported results not rerun by agents.
- [Roadmap](roadmap.md) — The phase roadmap and historical status table; use `progress.md` and the ledger for later implementation and current beta state.
- [Agent handover](agent-handover.md) — Recovered engineering decisions, environment facts, concurrency controls and the 2026-12-18 release-freeze task queue.
- [Phase B AI handover](ai/phase-b-handover.md) — Branch heads, reported test and security-review evidence, mock-only preview steps and remaining integration work for the separate assistant branches.
- [Git attribution audit](git-attribution-audit.md) — A read-only 2026-12-11 inventory of historical author, committer and trailer identities across BeanLog, Brew Bench and Atlas; no cleanup was taken.
- [Public repository scan](beta/public-repo-scan.md) — Publication-hygiene evidence, owner licence and privacy decisions, retained caveats and the public v0.1 release outcome.
- [Product convergence proposal](product-convergence.md) — The historical BeanLog/Brew Bench backend recommendation, domain mapping and staged cut-over proposal; nothing in it was implemented when written.
- [PostgreSQL readiness plan](postgresql-readiness.md) — The original Phase 7B migration plan and open questions, explicitly superseded by `postgresql.md` and ADR-11.
- [Atlas readiness assessment](atlas-readiness.md) — The original read-only deployment-gap assessment, explicitly superseded by `deployment.md` after the 2026-12-09 alpha work.
