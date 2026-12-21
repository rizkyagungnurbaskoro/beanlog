# Demo script: a 10-minute walkthrough of BeanLog

For showing the project to someone (an interviewer, a friend, a reviewer). It uses only features that exist on `main` and the
demo data that the repository already seeds. **Nothing in this script was run in the session that wrote it**: that sandbox could
not bind a local port or open a browser (see "Screenshots"). Do one dry run before you present, and fix this page where reality differs.

## 1. Set up the demo (about 3 minutes, once)
The preview is an isolated copy: its own database and photos under `backend/preview-data/`, bound to `127.0.0.1`. It never
touches `backend/data/` (your real database). Existing tooling, nothing new:
```bash
cd backend && uv venv --seed --python 3.12 .venv && uv pip install --python .venv/bin/python --require-hashes -r requirements-dev.lock.txt
cd ../frontend && npm ci && cd ..
scripts/preview.sh setup     # creates backend/preview-data, migrates it, seeds the demo data
scripts/preview.sh start     # API on 127.0.0.1:8000, built frontend on 127.0.0.1:5173
scripts/preview.sh status
```
- **Sign in** at `http://127.0.0.1:5173` with the synthetic account in `backend/preview-data/preview-account.txt` (the e-mail is
  `preview@beanlog.test`; the password is random and stored only in that git-ignored file).
- Other ports: set `BEANLOG_PREVIEW_API_PORT` and `BEANLOG_PREVIEW_WEB_PORT` (ports 8001, 5174, 8012, 8080 and 9000 are reserved for
  other uses on the owner's Mac, see `docs/agent-handover.md`).
- Before presenting a second time: `scripts/preview.sh reset` gives you the same starting state. Stop afterwards with `scripts/preview.sh stop`.
- Check `lsof -iTCP:5173 -sTCP:LISTEN` before you run `npm run build` in `frontend/` for any other reason (a build replaces files a running preview serves).

## 2. What the seed data contains (from `backend/app/devtools/preview.py`)
Created through the real HTTP API, so validation, triggers and idempotency behave as in normal use. All roasters, farms and
producers are fictional, and the photos are synthetic artwork captioned as such. Dates are relative to today, so the same
situations appear whenever you seed:
- Roasters and coffees, including one with incomplete provenance, one on the wishlist only, and one archived coffee with history.
- Bags in different states: ready and in daily use (with one corrected dose), low stock (about 12 %), still resting and sealed,
  opened before resting finished, one with a discard and a recount, a 1 kg espresso bag, finished bags, a cancelled purchase and a bag
  with no roast date.
- Brewing: equipment (a V60, an AeroPress, a hand grinder, paper filters, a kettle), two recipes ("Daily V60", "AeroPress everyday") with
  versions, completed brews and one unfinished draft that deducts nothing.
- Sensory: tastings and the supporting records for the journal, comparison and intelligence pages.
I have not counted the records; open the pages to see the real numbers.

## 3. The walkthrough
Keep each stop to about a minute. The sidebar order is Overview, Library, Inventory, Brewing Lab, Sensory Journal, Exploration,
Intelligence, Roasters, Wishlist.
| # | Where | What to show | The point to make |
|---|---|---|---|
| 1 | **Overview** | The landing page after sign-in | One screen that answers "what do I have, what is ready, what is running low" |
| 2 | **Library** then a coffee | Filters and search; open one coffee's detail and photo | Facts about the coffee are kept apart from your own notes; archive instead of delete |
| 3 | **Inventory** then a bag | Resting, ready and low-stock bags; open the bag with the corrected dose | An append-only ledger: every change (purchase, use, correction, discard) is an entry and the remaining weight is the sum |
| 4 | **Brewing Lab**, Recipes | Open "Daily V60" and its versions | Recipes are immutable versions; a change makes a new version instead of rewriting history |
| 5 | **Brewing Lab**, start a brew | Start a brew from a bag and a recipe version, complete it, then show the bag's remaining weight | Completing a brew deducts exactly once; retrying the request with the same key does not double-count (covered by the acceptance suite) |
| 6 | **Brewing Lab**, Compare and Recommend | Compare two brews; open a recommendation | Recommendations are rules over your own history, and each one shows its basis. No AI service |
| 7 | **Sensory Journal** | A tasting, then Cupping (blind mode) and Compare | Taste notes live next to the brew that made them; blind cupping hides which coffee is which |
| 8 | **Intelligence** | Taste profile and spending | Summaries are derived from the records above, each with its evidence |
| 9 | **Account** (the account link in the sidebar) | The export and delete options | Your data is yours: export and deletion exist. In the closed beta, registration is by invite only |

Optional, 2 more minutes, only if the audience is technical: open `docs/beta-readiness.md` and show the findings table and the
checkpoints (what was found, what was fixed, what is still unverified), or `docs/beta/operator-runbook.md` section 1 (the deployment
picture). The honest "Not verified" list is part of the story.

## 4. Questions to expect, and where the answers are
| Question | Answer lives in |
|---|---|
| Why a modular monolith and not microservices? | `docs/architecture.md` |
| How is one person's data kept from another's? | `docs/identity-and-workspaces.md`, the isolation tests in `backend/tests/test_workspace_isolation.py` |
| Why PostgreSQL as well as SQLite? | `docs/postgresql.md` |
| How does the phone app sync offline brews? | `docs/sync.md` |
| What happens when the server dies? | `docs/beta/operator-runbook.md` section 6 (backups, restore drill, disaster recovery) |
| How many users can it take? | `docs/beta/capacity-and-scaling.md`: sized for 3-4 people; larger claims are not measured |
| What is not finished? | `docs/beta-readiness.md` and `docs/beta/unverified-and-owner-steps.md` |

## 5. Screenshots
**No screenshots were taken.** The session that wrote this page ran in a sandbox that denies binding a local port, so the backend and a
browser could not run, and nothing was inspected visually. Capture them yourself on your Mac after "Set up the demo":
1. Use one browser window at 1440 px wide for desktop shots and the browser's device mode at 390 px wide for mobile shots (the two widths the
   repository's own browser acceptance suites use).
2. Capture, in this order: Overview; Library with a coffee detail; Inventory with the low-stock bag; a Recipe with its versions; a completed
   brew; the Intelligence taste profile; the Account page. Add the cupping page if you want a design-forward shot.
3. Use only the seeded synthetic data. Check that the address bar and any account menu show `preview@beanlog.test` and that no real
   e-mail address, tailnet name or personal photo is visible.
4. Save them under `docs/portfolio/screenshots/` as PNG (add images only after you approve binary files in the repository), and reference them from the README.
5. For reproducible shots, `docs/qa/beta-browser-acceptance.mjs` already has a `shot()` helper (Playwright, output folder `SHOTS`), but it
   only captures the Account page and any failing step, against an empty synthetic account rather than the seeded demo
   (`docs/qa/beta-acceptance.md` has its setup). Covering the demo screens would mean adapting it against a `scripts/preview.sh` preview.
   I did not write or run that.
