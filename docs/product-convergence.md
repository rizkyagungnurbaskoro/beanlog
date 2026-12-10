# BeanLog × Brew Bench — Product Convergence Proposal

> **Status: PROPOSAL. Nothing in this document is implemented.** No Brew Bench
> code, data, bundle identifier or backend was changed to produce it. It is the
> input to an owner review. Phase 7 (mobile integration) must not start until that
> review is complete.

Evidence base: BeanLog `main` at 7169d51 (`backend/app/*`), and the local Brew Bench
checkout at `~/brew-bench` (branch `feature/kitchen-ux-dial-in`, commit 8bf76a9),
read-only. File references below are to those trees. "Verified" means read in source;
"Proposed" means design.

## 1. Verified starting points

### Brew Bench (iOS 17, SwiftUI + SwiftData, Vapor 4, shared `BrewShared` DTO package)

| Area | Verified fact | Source |
|---|---|---|
| Local models | `Bean`, `Brew`, `FavoriteRecipe` (+ gear and catalog cache models). UUID ids, `updatedAt`, `deletedAt`, `needsSync` flags | `iOS/BrewBench/Data/StoredModels.swift` |
| Bean fields | name, short, roaster (free text), roast (`light`/`medium` for the engine), `roastDate`, notes, recipeIDs; optional catalog detail (origin, process, variety, altitude, `roastLevel`) kept outside `BeanDTO` and synced through `/v1/catalog/custom` | same |
| Brew fields | recipeID (string), dose, ratio, clicks, seconds, beanID?, beanName snapshot, rating, tags, note; gear ids/names, water temp, dial-in summary and actual yield are **local only** (not in `BrewDTO`) | same |
| Sync | `POST /v1/sync` sends dirty rows plus `since`; server applies a row if `dto.updatedAt > existing.updatedAt` (client clock), returns rows with `serverUpdatedAt >= since`. Soft delete via `deletedAt`. Max 1000 items per type | `Sync/SyncService.swift`, `Server/.../SyncController.swift` |
| Auth | email + bcrypt password, random 32-byte bearer token (SHA-256 hashed at rest, 90 days, no refresh or rotation), in-memory login limiter, account deletion. App stores token in Keychain (`AfterFirstUnlock`); server URL in UserDefaults, default `http://localhost:8080`; ATS only allows local networking | `AuthController.swift`, `Tokens.swift`, `Data/AppState.swift`, `Info.plist` |
| Server schema | Fluent migrations: users, user_tokens, beans, brews, favorites (+ catalog tables) | `Server/.../Migrations.swift` |
| Recipe engine | One `engine.js` (770 lines) run in JavaScriptCore; three identical copies (engine/, Server/Resources, iOS Resources) guarded by a CI diff; 96 golden cases in `engine/golden.json` checked by `engine/test.js` and `EngineTests.swift`. App can **download a newer script** from `GET /v1/engine` and adopts it if `version` is higher and a health check passes | `Engine/RecipeEngine.swift`, `EngineController.swift` |
| UI | Five tabs: Home, Recipes, Beans, Learn, Journal; neobrutalist `NB` design system; Indonesian copy | `RootView.swift`, `Design/NB.swift` |
| Tests | Swift: Shared (2 files), Server (2), iOS (6: engine, data, dial-in, gear, catalog, timeline); JS golden test; CI runs all | `.github/workflows/ci.yml` |

### BeanLog (FastAPI + SQLAlchemy + SQLite, single user)

| Area | Verified fact |
|---|---|
| Identity | Integer autoincrement ids (`sqlite_autoincrement`, never reused); **no user model, no authentication** |
| Coffee vs bag | `coffee` (identity: roaster, origin, process, variety, roast level, favorite, ratings) is separate from `coffee_bag` (weight in integer mg, purchase/roast/open dates, price in minor units) |
| Ledger | `inventory_event` append-only: purchase/consumption/discard/cancellation/adjustment/correction, sign checks, one purchase per bag, corrections link to the corrected event |
| Idempotency | `Idempotency-Key` header on stock-changing calls; request hash match replays the original response; mismatch is 422 |
| Brew consumption | `brew_session.consumption_event_id` is UNIQUE; status draft ⇔ no event; `bag_id` required; planned vs actual dose/water/temp/grind; complete, correct-dose, void, review endpoints |
| Recipes | `recipe` → immutable `recipe_version` (dose_mg, water_mg, temp, grind text, grinder) → `recipe_step`; preferred recipe per coffee |
| Sensory | `tasting.context` distinguishes contexts; cupping sessions can be blind until `revealed_at` (documented as a personal aid, not a secure protocol) |

## 2. Backend decision

### Options

| | A. BeanLog Core (FastAPI) becomes the authoritative backend | B. Keep the Vapor backend for mobile, add a BeanLog connector | C. Two backends, no integration |
|---|---|---|---|
| Inventory invariants | One ledger, one deduction path | Two stores, reconciliation jobs, drift risk | Not applicable |
| Offline brew → stock | Native (server applies the operation exactly once) | Needs a cross-service saga | Never deducts |
| Auth and tenancy | Must be **built** (BeanLog has none) | Exists in Vapor, would still need a BeanLog identity bridge | Exists in Vapor |
| Effort | High (auth, multi-tenancy, sync API) | Medium, but permanent dual maintenance | None |
| Operational surface | One service on Atlas | Two services | Two services |
| Risk to current mobile use | Controlled by keeping Vapor as the live backend until cut-over | Low | None |
| Engineering coherence | Single schema vocabulary (Python) | Swift + Python domain duplicated | n/a |

### Recommendation

**Adopt A as the target, reached incrementally, and keep Vapor serving the current
app until a staged cut-over.** The deciding facts are that exactly-once deduction
and the ledger live in BeanLog and are the product's most valuable invariants, and
that Brew Bench's server is thin (five tables, LWW sync). Moving its data model into
BeanLog is cheaper than teaching Vapor the ledger. The cost that must be paid is
real: BeanLog has no users, no authentication and no tenant isolation, so those
come first (Phase 1) and gate everything else. If the owner prefers not to take
on multi-user BeanLog, the fallback is B scoped to "completed brews and stock
snapshots", which gives up automatic deduction on mobile.

Multi-tenancy decision (owner, §10): either add `workspace_id` to every BeanLog
table (shared SQLite or Postgres), or run one SQLite file per workspace behind a
router. Per-workspace files keep the ledger's `BEGIN IMMEDIATE` serialization simple
and make export/delete trivial; row-level `workspace_id` scales better. Proposal:
per-workspace SQLite for the first public cohort, with the API layer written against a
`WorkspaceContext` so the storage choice can change.

## 3. Domain mapping

Brew Bench ids are UUIDs; BeanLog ids are integers that are "externally referenced"
and never reused. Proposal: BeanLog keeps its integer primary keys internally and
gains a nullable-unique **`public_id` (UUIDv7) column** on every synced entity. The API
speaks `public_id` to mobile. Imported rows keep the Brew Bench UUID as `public_id`,
so existing references (`beanID`, favorites, journal) survive unchanged.

| Concept | Brew Bench | BeanLog | Mapping and gaps |
|---|---|---|---|
| Coffee identity | `Bean` (name, short, roaster text, roast, notes, optional catalog detail) | `coffee` + `roaster` | Bean → `coffee` (+ one `coffee_bag` if the owner opts to create stock, see §5). `short` is a display field kept in `source_values`. Roaster text → find-or-create `roaster` by normalized name, original string preserved |
| Physical bag | none (a Bean is both identity and "the bag"); only `roastDate` | `coffee_bag` (weight mg, dates, price) | Mobile has no weight or price. Bag creation on mobile is a new, explicit flow; imports **never invent weights** |
| Roaster | free text on Bean | `roaster` table | Normalize, dedupe by case-folded name, keep raw text |
| Roast date | `Bean.roastDate: Date?` (DTO carries a string) | `coffee_bag.roast_date` (date text) | Belongs on the bag; for imports create a bag-less coffee and store the date in `source_values`, or a zero-stock "legacy" bag only if the owner approves |
| Roast level | `roast` light/medium (engine input) + `roastLevel` 5-step | `coffee.roast_level` | Map `roastLevel`; keep the engine's two-value `roast` as a derived/source field |
| Recipes | Engine-defined recipe ids (strings), not user data; user data are Brews that reference `recipeID` | `recipe` → `recipe_version` → `recipe_step` (user data, versioned) | Different concept. Engine recipes become **built-in, read-only recipe templates** (id + `engine_version`); an "adapted run" is stored on the brew, and a user may "save as recipe" to create a BeanLog recipe version |
| Recipe versions | none | immutable `recipe_version` | New for mobile; sessions reference `recipe_version_id` |
| Grinder | `GearItem` (grinder/dripper, catalog spec), brew stores `grinderID` locally, `clicks` | `equipment`; `recipe_version.grind_setting` is text | grinder → `equipment`; `clicks` → `grind_setting` text ("22 clicks"), original integer kept in `source_values` |
| Brew history | `Brew` (dose g double, ratio, clicks, seconds, rating, tags, note, brewedAt) | `brew_session` (+ `brew_review`) | Historical import creates **completed, non-deducting** sessions (§5). Dose g → `dose_mg` (round, keep original). `ratio` → `water_mg`. Rating + tags + note → `brew_review` |
| Ratings / tasting notes | `rating` 0–5, `tags` (taste titles), `note` | `brew_review`, `tasting` (context), `coffee_tasting_note` | Map to a **brew-context** tasting/review, never to cupping. Context distinction preserved |
| Favorites | `FavoriteRecipe(recipeID)` | `coffee.is_favorite`, `coffee_preferred_recipe` | Different subject (recipe vs coffee). Keep recipe favorites as a mobile preference in a new `user_preference` table; do not overload `coffee.is_favorite` |
| Preferences | UserDefaults (server URL, units, onboarding) | none | New `user_preference` key/value (versioned), per workspace |
| Catalog entries | `/v1/catalog/*` custom items | none | Out of scope for the first cut; stays on Vapor until cut-over, then a `catalog_item` table |

### Provenance for imports (proposed)

A `import_batch` table (source system, source app version, UUID, started/finished,
operator, counts) and a per-entity `source_record` table: `(entity_type, entity_id,
source_system, source_id, source_values JSON, batch_id, imported_at)`. Original
values (free-text roaster, `short`, integer clicks, double dose, engine `roast`, tags)
are kept verbatim in `source_values`; normalized columns are derived and can be
recomputed. Re-running an import is idempotent on `(source_system, source_id)`.

## 4. Existing mobile data preservation

1. The app keeps working against Vapor and its SwiftData store untouched until the owner
   opts in; no bundle-identifier change.
2. Before any migration the app produces a **local export** (JSON, schema-versioned) and
   the server produces `GET /v1/export` (exists today) as a second copy.
3. Import is **server-side from the export**, dry-run first, report, then commit in one
   transaction per entity group, recorded in `import_batch`.
4. SwiftData is never rewritten in place. The new sync layer uses a new store file;
   the old store is read once to seed it and kept read-only for rollback.
5. UUID ids are carried over as `public_id`; `beanID` references stay valid.

### Historical imports must not deduct inventory

Imported brews are written as `brew_session` rows in status `completed` with
`consumption_event_id = NULL` and an explicit `origin = 'import'` flag. The existing
CHECK `(status='draft') = (consumption_event_id IS NULL)` forbids that today, so the
migration must relax it to `status='draft' OR (origin='import' AND consumption_event_id IS NULL)`
and add a CHECK that **only** `origin='import'` rows may be completed without an event.
Tests: importing N brews leaves every `coffee_bag` balance and the ledger unchanged;
re-importing is a no-op; a normal completion still requires and creates exactly one
event.

## 5. Synchronization proposal

### What is wrong today (verified)

- **Client-clock LWW.** The server compares client `updatedAt`; a device with a clock set
  ahead wins every conflict, forever; a stale clock silently loses writes. Rows owned by
  another user are skipped silently (`continue`).
- **No operation identity.** A lost response means the client re-sends the same rows; this
  is safe for upserts but cannot be made safe for stock-changing operations.
- **`serverUpdatedAt >= since` with client-supplied `since`** re-sends boundary rows and
  trusts the client's cursor.
- **Login marks everything dirty** (`SyncService.authenticate` → `markEverythingDirty()`).
  Whatever is in the local store, including data from a previous account on the same phone,
  is uploaded into whichever account logs in, and the same store is shared across accounts
  and servers.
- **Silent local-save failure.** `try? context.save()` in `SaveBrewView`, `BeansView`,
  `JournalView`, gear and catalog code: a failed save still shows "saved", fires the
  success haptic and schedules a sync of data that is not on disk.
- **Not transactional.** The sync handler loops with individual saves; a failure midway leaves
  a partial apply and the client retries from scratch.
- **Account deletion** deletes rows but sync tombstones are not retained, so other
  devices cannot learn about deletions after a purge.

### Proposed design

1. **Server-controlled revisions.** Every synced row has `rev` (monotonic per workspace,
   assigned by the server in the same transaction as the change). The client's
   `updatedAt` becomes informational. Updates carry `base_rev`; the server accepts
   when `base_rev == current.rev`, otherwise returns a conflict record.
2. **Cursor sync.** `GET /v1/changes?cursor=<opaque>&limit=` returns changes ordered by
   workspace change-sequence, with a new cursor and `has_more`. The cursor is a server
   sequence number, never a timestamp. Full resync = cursor omitted.
3. **Durable operation queue (mobile).** Each user action is an `Operation { op_id (UUID,
   client-generated), type, base_rev, payload, created_at }` persisted in SwiftData in the
   **same transaction** as the local state change. Operations are sent in order, retried
   with backoff, and removed only on a durable server acknowledgement. Local save
   failures surface to the user and block "saved" feedback.
4. **Idempotency.** `POST /v1/operations` takes a batch; the server records
   `(workspace_id, op_id) → result` in the same transaction as the effect. Replays return
   the stored result. This extends BeanLog's existing `Idempotency-Key` store from HTTP
   key to operation id and keeps the permanent `consumption_event_id` UNIQUE link as the
   business-level guard.
5. **Offline brew completion.** The op is `complete_brew { op_id, session_public_id,
   bag_public_id, actual_dose_mg, … }`. The server applies it exactly once. The phone
   shows the brew as "pending sync"; stock shown on mobile is labelled "as of last sync".
6. **Concurrent stock changes.** Stock is never synced as a number. The phone sends
   *events*; the ledger decides. `insufficient_stock` (dose exceeds remaining mg) returns a
   typed conflict; the brew is **kept** (the coffee was brewed) and flagged
   `needs_stock_resolution`. The user picks: record a correction/adjustment on the
   bag, deduct from another bag, or record the brew without deduction (explicit,
   reason required, ledger event type `adjustment`). Nothing is auto-resolved.
7. **Conflict resolution.** Field-level merge only for disjoint fields on the same
   `base_rev`; anything else is a conflict returned to the client with both versions;
   the app shows a resolution sheet (keep mine / keep theirs / edit). Server never
   silently overwrites.
8. **Deletes.** Tombstones: `deleted_at` + `rev` retained at least 180 days or until every
   registered device has acknowledged past that cursor, then compacted. Ledger rows are
   never deleted (existing RESTRICT behaviour); "delete" of a brew that consumed stock is
   `void`.
9. **Account and server switching; workspace isolation.** Local SwiftData store path is
   keyed by `(server_id, workspace_id)`; a new login opens or creates a different store.
   Logging in **never** uploads another store's data. Moving anonymous local data into an
   account is an explicit "Import my existing data" action with a preview, not an
   automatic dirty-flag flip. Logout retains the store (read-only offline) or purges it
   on request.
10. **Export and recovery.** Per-workspace export (JSON + photos, schema-versioned,
    checksummed) from both the app and the server, and an import path with the same
    dry-run/report process as §4. BeanLog's existing backup/restore scripts remain the
    server-side recovery path.

## 6. Security and identity proposal

Current mobile auth is adequate for a personal tool on a trusted network and should
**not** be assumed production-ready: no email verification or password reset, no token
rotation or device list, token lifetime of 90 days with no revocation by the user other
than logout, in-memory (per-process) login throttling, plain HTTP permitted to local
networks, and BeanLog itself has no authentication at all.

Proposed:

- **One identity service inside BeanLog Core**: accounts, devices, sessions. Passwords
  hashed with Argon2id; email verification and reset flows; optional passkeys later.
- **Sessions:** short-lived access tokens (≈15 min) + rotating refresh tokens bound to a
  device record, reuse detection revokes the family; refresh tokens in Keychain
  (`AfterFirstUnlockThisDeviceOnly`); a device list with remote revoke; web uses
  `HttpOnly; Secure; SameSite=Lax` cookies with CSRF protection.
- **Authorization:** every query is scoped by `workspace_id` from the session, never from
  the request body; automated cross-tenant tests for every endpoint (today `SyncController` skips rows owned by another user silently instead of failing).
- **Rate limiting and lockout** persisted (not in process memory); audit log of auth events.
- **Blind cupping privacy:** blind sessions currently hide sample identity at the API
  layer until `revealed_at` ("a personal aid, not a secure protocol"). Under multi-user, the
  hidden fields must be excluded in the serializer **and** in change-feed output so sync
  cannot leak them; add tests asserting the change feed of an unrevealed blind session
  contains no identifying fields. Cupping stays desktop-first; mobile gets read access to
  revealed sessions only in the first release.
- **Transport:** TLS only for non-loopback; remove ATS local-networking exceptions from
  release builds.

### Executable recipe content

Verified: the app downloads `engine.js` from the configured server and runs it in
JavaScriptCore after a version bump and a health check. A compromised or malicious server
(or an attacker on plain HTTP) can ship arbitrary logic into the app. JavaScriptCore has no
file or network access by default, which limits the blast radius, but the script still
controls every number the user is told to brew with. For a public release (App Store
guideline 2.5.2 also restricts downloading executable code that changes app behaviour),
**proposal:**

1. Bundle the engine in the app binary; stop downloading scripts.
2. Express *recipes* as **versioned declarative data** (JSON: steps, ratios, adjustments
   with bounds, `schema_version`, `content_version`), validated against a schema and
   signed (Ed25519) by the publisher; the app verifies the signature before use and keeps
   the last good version.
3. Keep the 96 golden fixtures as the contract; run them in CI for the bundled engine and
   against every declarative content release. Port the engine to Python only if the
   server must compute recommendations itself, verified against the same fixtures.

## 7. Private connectivity for later mobile testing

The iPhone cannot reach the Mac's loopback-only `beanlog.localhost:8080`, and the
BeanLog API has no authentication, so it must not be exposed on the LAN or internet.
Atlas's controller (9000) and proxy (8080) stay bound to `127.0.0.1`. Candidate
architectures, all requiring authentication *before* any request reaches BeanLog:

| Option | Encrypted | Access control | Public exposure | Notes |
|---|---|---|---|---|
| **Tailscale (tailnet) + `tailscale serve`** to loopback | WireGuard + HTTPS cert | Tailnet ACL, device identity | None | Simplest. Phone joins the owner's tailnet; `tailscale serve` proxies to `127.0.0.1:8080`. BeanLog still needs app-level auth (Phase 1) because anyone on the tailnet can reach it |
| Cloudflare Tunnel + Access | TLS | Access policy / service tokens | Public hostname, gated | More moving parts, needs a domain; good for external testers |
| Self-hosted WireGuard | Yes | Key per device | UDP port on router | Most control, most maintenance |
| Local-network HTTPS with mutual TLS | Yes | Client certificates | LAN | Certificate handling on iOS is awkward |

**Proposed for testing: Tailscale with `tailscale serve`**, the Mac's `atlas-proxy`
still bound to loopback, an ACL restricting the BeanLog node to the owner's phone, and
the app-level auth from §6 enabled first. This requires the owner to install and sign into
Tailscale; nothing in this document installs it.

## 8. Product experience allocation

| Desktop (BeanLog) | Mobile (Brew Bench) |
|---|---|
| Collection management, bag lifecycle | **Today's coffee** (what to brew now: freshness + preference) |
| Inventory ledger, purchases, corrections, spend | Lightweight stock visibility (remaining, days off roast; read-mostly) |
| Advanced experiments, recipe version comparison | Adaptive recipes and dial-in (existing engine) |
| Detailed sensory journals, cupping (incl. blind) | Guided brewing timeline, timers |
| Taste and spending intelligence | Quick rating + taste tags (existing `SaveBrewView`) |
| Equipment management, bulk edits, export | Camera capture of a bag (later), quick bean pick, offline operation |

### Evolving the five tabs (no redesign; NB design system unchanged)

| Tab today | Evolution |
|---|---|
| Home | Becomes "Today": recommended coffee + recipe, freshness note, one-tap start. Pulls from the BeanLog recommendation endpoint when online, from local data offline |
| Recipes | Stays: built-in adaptive recipes, plus "My recipes" (BeanLog recipe versions, read/use only at first) |
| Beans | Becomes the coffee/bag shelf: fast select, remaining grams, camera capture. Detailed editing links out to desktop |
| Learn | Unchanged (static content, bundled) |
| Journal | Brew history + quick notes. Detailed sensory (cupping, visit context) stays on desktop, shown read-only |

No new tabs. Features that exist on both sides (brew history, ratings) share one data model;
the *editing* depth differs, not the data.

## 9. Phased roadmap

| Phase | Scope | Exit criteria |
|---|---|---|
| 0 | This review; owner decisions (§10) | Signed-off decisions |
| 1 | BeanLog Core identity + workspaces: accounts, sessions, tenancy, cross-tenant tests, blind-cupping leak tests. No mobile changes (**implemented as Phase 7A**, branch `feat/identity-workspaces`) | All endpoints tenant-scoped; auth tests green; existing data lands in an unclaimed legacy workspace claimed by the operator. Alpha upgrade with a verified backup is a separate, owner-approved step |
| 2 | Sync substrate: `rev`, change feed, operation log, idempotent operations; ledger integration for `complete_brew` | Property tests: replayed ops are no-ops; concurrent completions deduct once; lost-response retries safe |
| 3 | Import tooling (dry-run, provenance tables, non-deducting historical brews) tested on exports of the owner's data, **copied**, never the live store | Re-import idempotent; zero ledger change; reconciliation report |
| 4 | Mobile: new local store keyed by workspace, durable queue, save-error handling, explicit migration, bundled engine + declarative content | Golden fixtures pass; offline brew → sync → one deduction on a test server |
| 5 | Private connectivity for testing (§7) with real devices | Owner's phone syncs over the tailnet; no public listener |
| 6 | Cut-over of the owner's account from Vapor to Core; Vapor read-only then retired | Verified export parity; rollback tested |
| 7 | Mobile feature allocation (Today, stock visibility, camera capture) | **Do not begin until this document is reviewed** |

Phase 7C (2026-12-10, ADR-12, `docs/sync.md`) implements roadmap phases 2 and 3 on the
backend: the sync substrate (revisions, change feed, operation log, idempotent operations,
ledger-integrated `complete_brew`) and the import tooling (dry run, provenance, non-deducting
historical brews), verified with synthetic exports only. Not done here, by design: any change
to Brew Bench or Vapor, any import of the owner's real data, and phase 4 (mobile adoption).

Phase 7D (2026-12-10) implements roadmap phase 4 in Brew Bench (`docs/beanlog-integration.md`
in that repository): a new local store keyed by server/account/workspace (the existing
store is untouched), a durable queue, save-error handling instead of silent saves, an
explicit previewed migration (exercised with synthetic fixtures only) and the bundled
engine with BeanLog's 96 golden cases. Exit criterion met on an isolated loopback test
server: an offline brew synced after relaunch and a lost answer deducted exactly once.
Phases 5 (private connectivity) and 6 (cut-over of the owner's data) remain owner decisions.

## 10. Risks and owner decisions

**Owner decisions (recorded 2026-12-09, Phase 7A brief)**

1. BeanLog FastAPI is the canonical backend.
2. Multi-tenancy uses a shared database with `workspace_id` (not per-workspace SQLite).
3. PostgreSQL is the eventual target; it is **not** migrated in Phase 7A (plan:
   `docs/postgresql-readiness.md`).
4. Brew Bench becomes a public product later.
5. Imported beans must **not** create fictional zero-stock bags or inventory transactions.
6. Historical mobile imports must not weaken brewing or inventory invariants.
7. Tailscale is the preferred private connectivity later; it is not installed now.
8. English is the default language; Indonesian is supported.
9. Brew Bench keeps bundle id `com.kiigung.brewbench`, its data, its recipe engine and its
   experience.
10. Vapor keeps working until cut-over.

Phase 7A (identity and workspaces, `docs/identity-and-workspaces.md`) implements decisions
1 and 2 in BeanLog only; nothing in Brew Bench or Vapor changed. Roadmap phase 1 below is
that work. Its exit criterion changed in one respect: the alpha is not migrated in 7A.
Existing data moves into an *unclaimed* legacy workspace that the owner claims with the
operator CLI when the alpha is upgraded.

Phase 7B (2026-12-09, ADR-11, `docs/postgresql.md`) implements decision 3 as a
*capability*: PostgreSQL is a first-class backend with RLS, parity tests and a verified
SQLite→PostgreSQL import. Nothing was migrated: the alpha, the personal database and
Brew Bench are untouched, and Atlas does not host PostgreSQL yet. The sync substrate
(phase 2 below) can now be designed on PostgreSQL directly; mobile records were not
imported.

**Questions as originally asked (answered above)**

1. Confirm BeanLog Core as the canonical backend (§2), or choose Vapor + connector.
2. Multi-tenancy storage: per-workspace SQLite vs shared DB with `workspace_id`.
3. Is Brew Bench a public product? (drives Phase 1 depth, App Store rules on executable content, privacy policy, account deletion.)
4. Should imported Beans create zero-stock bags, or remain coffee-only until the user logs weights?
5. Connectivity choice for testing (§7) and willingness to install Tailscale.
6. Language/localization: Brew Bench copy is Indonesian, BeanLog is English; decide on i18n.
7. Bundle identifier policy: keep `com.kiigung.brewbench` for the converged app (recommended, preserves the existing install and Keychain).

**Risks**

- Building auth and tenancy in BeanLog is the largest cost and the gate for every later phase.
- Dual maintenance of Vapor and Core during Phases 1–6.
- SwiftData store migration is irreversible on-device without the retained read-only old store; keep it until cut-over is verified.
- Engine divergence (JS on device, possible Python on server) if recommendations are computed in two places; the golden fixtures are the mitigation.
- Alpha data is fictional; real data (the owner's personal library) must never be used for development of import or sync.
- Relaxing the brew-session CHECK for imports touches the exactly-once invariant; it needs the dedicated tests listed in §4 and independent review.
