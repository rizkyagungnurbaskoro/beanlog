# Public-repository hygiene scan and release prep

Scan date: 2026-12-21, on local `main` `5b2ed41` plus the uncommitted working tree of this branch. Scope: this repository only (BeanLog).
Round 1 covered the 597 tracked files and the git history; round 2 (the "extended scan", section 3) covered the tracked files **and** the new
untracked docs of this branch (602 files), because those are published too. Personal databases, `.env*` files and `backend/data/` were never
opened. This report names categories and `file:line` locations and does not repeat any personal value.

**Nothing has been committed, pushed, merged, tagged or published. Repository visibility is unchanged.** Section 7 lists the commands for the owner to run.

## 1. Verdict
No committed secret was found. The owner decisions that blocked publication are now taken in the working tree (section 2). What remains are items
the owner chooses to keep or move (section 5) and the pre-flip checks in section 7.

## 2. Decisions taken (owner, 2026-12-21)
| Decision | What was done |
|---|---|
| Licence: **MIT**, holder "Rizky Agung Nurbaskoro", year 2026 | root `LICENSE` added; a "Licence" section in `README.md` links it and the third-party notices. `docs/third-party/` and `frontend/public/third-party/` were not touched. |
| Scope: **repository only**; the product stays an **invite-only closed beta** | the README states that publishing the source does not open the service. No deployment, hostname or registration setting changed. |
| Owner e-mail: **removed from the docs, kept in commit metadata** | removed from `AGENTS.md:53` and `docs/git-attribution-audit.md` (`:15`, `:48`) and replaced by "the repository owner". The address stays as author and committer of every existing commit. No history was rewritten. |

## 3. What was run
### Round 1 (earlier the same day)
| # | Check | Result |
|---|---|---|
| 1 | Tracked files that look like secrets or databases (`.env*`, `*.db`, `*.sqlite*`, `*.pem`, `*.key`, `*.age`, credentials, `*.tfstate`) | only `backend/.env.example` and `deploy/beta/secrets.sh` (a script) |
| 2 | Same file types ever added in any ref | only `backend/.env.example` |
| 3 | Private keys and token shapes in the current tree (PEM, `AKIA…`, `ghp_`, `github_pat_`, Slack, `sk-`, `AGE-SECRET-KEY-`, JWT) | 0 hits |
| 4 | Same shapes in history (`git log --all -S`, 7 patterns, docs excluded) | 0 commits |
| 5 | Literal password/secret/token assignments outside tests | schema signatures, API field names, UI labels; no credential |
| 6 | `gitleaks git . --redact` (v8.30.1) | 14 findings, **all in test files**: `backend/tests/test_bags_api.py` (7), `backend/tests/acceptance/beta_multiuser.py` (5), `test_photos.py` (1), `test_inventory_triggers.py` (1). Masked lines are synthetic passwords, a path-traversal probe and key-named test arguments; I did not diff each value |
| 7 | Commit identities and AI trailers | 218 owner commits, 0 `Co-authored-by` (all refs) |

### Round 2: extended scan of tracked and new files (602 files)
| Category | Result |
|---|---|
| Absolute home paths (`/Users/<name>`) | 0 files |
| Vault paths and `Obsidian` | 0 real hits. Two false positives: the word "FileVault" in `docs/personal-alpha.md:59,72` |
| Tailnet names (`*.ts.net`) | 11 occurrences, all placeholders such as `<mac>.<tailnet>.ts.net`; Apple team id appears only as `<TEAM-ID>` / `<your Apple team id>`; device id as `<udid>` |
| Server addresses | none real. The only IPv4 literals are loopback, the pinned beta subnet, Docker bridge and private/documentation ranges, `1.2.3.4`, `1.1.1.1` (used only to ask the VM's routing table which local address it would use, `deploy/beta/rehearsal/guest.sh:19`) and fixtures in tests |
| `herdr`, `ki` helper, agent nicknames (Selir, Babu, Saksi) | 0 files |
| Agent Orchestrator naming | 1 hit (`AGENTS.md:14`), reworded (section 4) |
| `~/.ao/...` worktree path | 2 lines kept (section 5) |
| Preview credentials | the preview password was compared against every scanned file **without printing it**: 0 files. `backend/preview-data/` is ignored and nothing under it is tracked |
| `.env` / database / key files | only `backend/.env.example` is tracked |
| E-mail addresses | owner address: 0 files now. Remaining addresses are third-party licence texts, a `noreply` AI identity in the attribution audit, and test fixtures |
| History reachable from `HEAD` (what a release branch would publish) | 167 commits, all under the owner identity; 0 `Co-authored-by`; `gitleaks` on that history: the same 14 test-file findings |

## 4. What I changed in this scan (wording and files only, no code behaviour)
- `LICENSE` (new) and the README "Licence" section.
- `AGENTS.md:53` and `docs/git-attribution-audit.md:15,48`: e-mail replaced by "the repository owner" (the audit still says who authored what).
- `AGENTS.md:14`: "Agent Orchestrator workspace repository" became "workspace repository for the owner's agent tooling".
- `docs/agent-handover.md:28`: "the AO workspace root" became "the workspace root of the owner's agent tooling".

## 5. Not changed, and why (owner may revisit)
| Item | Where | Why left |
|---|---|---|
| Agent guard rules naming a tool path | `AGENTS.md:57`, `docs/agent-handover.md:33` (`~/.ao/data/worktrees/`) | functional rules for agents; rewording them risks weakening a guard |
| Operational detail of the private alpha | `AGENTS.md` "Security boundaries" (app name, volume, loopback port, `~/.config/...` paths, a private Tailscale endpoint exists) | no credential or host name; the rules need the names. Option: ship a shorter public `AGENTS.md` |
| Owner-Mac operator guides | `docs/personal-alpha.md`, `docs/connected-alpha.md`, `docs/deployment.md` (layout under `~/Developer/...`, `~/.config/atlas/...`, launchd, Tailscale Serve) | real, working guides; no secret or host in them. Option: exclude them from the public branch |
| Home-relative paths in deploy scripts | `deploy/atlas-controller-start.sh`, `deploy/core-backup.sh` (`$HOME/.config/atlas/...`) | code; behaviour not touched |
| `opencode.json`, `.claude/` configuration | repo root | tooling config with deny rules; reveals data-directory names, no secret |
| Owner nickname and seed-data note | `docs/beta-readiness.md:85`, bundle id in `docs/connected-alpha.md:209,350,378` | the ledger is a record; bundle ids are public in any App Store build |
| Personal-alpha state table | `docs/beta-readiness.md` section M0 | operational facts about the owner's Mac; no secret |
| AI identity rows | `docs/git-attribution-audit.md:19-23` (a `noreply` address of an AI tool) | the audit's subject; not personal data |
| GitHub handle in a URL | `docs/git-attribution-audit.md:30` | public handle |
| 14 scanner findings | `backend/tests/**` | synthetic fixtures; add a `.gitleaks.toml` allowlist if you run a scanner in CI |
| Python dependency notices | repository | only `psycopg` has a notice file; whether the others need one is a legal question I did not answer |

## 6. What to publish (recommendation, Proposed)
- **One release branch**, `release/public-v0.1`, created from local `main` (`5b2ed41`) plus this working-tree diff, as three commits (section 7).
  That branch's history is 167 commits plus 3, all under the owner identity.
- **Not `--mirror`**, not `--all`, not `--tags`. A mirror push would carry `refs/ao/snapshots` (24 refs, 48 commits authored by an
  `Agent Orchestrator` identity at the last check; it grows while Orchestrator runs). Those commits are on no branch and no remote.
- **Not the Phase B branches**, which are unmerged by design: `feature/ai-assistant-*`, `feature/ai-engine-*`, `integration/phase-b-*`,
  `docs/ai-phase-b-handover`, `docs/phase-b-final-refresh`.
- **Check what the remote already holds before flipping visibility.** Making a repository public publishes every branch and tag already on it. Locally
  only `origin/feat/beta-readiness` is known (the remote default); the real remote may hold more. `git ls-remote` (section 7, step 0) answers it.
  Its history is an ancestor of `main`, so it adds no new commits, but any other branch would be exposed too.
- The existing owner e-mail in commit metadata becomes public with the history (owner decision). GitHub's no-reply address only affects future commits.

## 7. Release commands (NOT RUN: for the owner or orchestrator, after approval)
Every step stops for a human check. Nothing below uses `--force`, `--mirror`, `--all` or `--tags`.

**Step 0: preconditions (read-only)**
```bash
cd <this worktree>
git status --short            # expect only: AGENTS.md README.md LICENSE backend/app/ops/sync_compact.py backend/tests/test_sync_ops.py
                              #   docs/agent-handover.md docs/beta-readiness.md docs/git-attribution-audit.md docs/progress.md
                              #   docs/beta/{capacity-and-scaling,public-repo-scan,unverified-and-owner-steps}.md docs/portfolio/
git rev-parse --short HEAD    # expect 5b2ed41 (local main)
git diff --check
git ls-remote --heads --tags origin       # everything listed here becomes public when the repository flips
gh repo view rizkyagungnurbaskoro/beanlog --json visibility,defaultBranchRef
```

**Step 1: branch and identity (CLAUDE.md: show author/committer and the message before committing)**
```bash
git switch -c release/public-v0.1         # the uncommitted changes come along; this renames the branch this worktree is on
OWNER_NAME="$(git log -1 --format=%an main)"; OWNER_EMAIL="$(git log -1 --format=%ae main)"
printf 'author and committer: %s <%s>\n' "$OWNER_NAME" "$OWNER_EMAIL"
```
Use the identity from the existing history (name `rizkyagungnurbaskoro`). The name configured in this worktree, `Rizky Agung Nurbaskoro`,
differs, and the policy is to preserve the history identity. Never change Git config; pass the identity per command with `-c`.

**Step 2: three commits (Conventional Commits, explicit paths, no AI trailers or footers)**
```bash
ID=(-c "user.name=$OWNER_NAME" -c "user.email=$OWNER_EMAIL")

git add backend/app/ops/sync_compact.py backend/tests/test_sync_ops.py
git "${ID[@]}" commit -m "fix(ops): bound sync_compact lock waits and statements on PostgreSQL" \
  -m "Set lock_timeout and statement_timeout on the PostgreSQL connection (defaults from BEANLOG_DB_LOCK_TIMEOUT_MS and BEANLOG_DB_STATEMENT_TIMEOUT_MS, CLI overrides limited to the settings range 100-600000 ms). A timeout exits 2 and rolls back the run. The limits apply per statement and per lock wait, not to the total runtime."

git add LICENSE README.md docs/progress.md docs/beta-readiness.md docs/beta/capacity-and-scaling.md \
        docs/beta/unverified-and-owner-steps.md docs/portfolio/demo-script.md
git "${ID[@]}" commit -m "docs: add MIT licence, project README, capacity plan, owner verification list and demo script" \
  -m "Refresh docs/progress.md against the beta readiness ledger and record the sync_compact timeout status in DB-7."

git add AGENTS.md docs/agent-handover.md docs/git-attribution-audit.md docs/beta/public-repo-scan.md
git "${ID[@]}" commit -m "docs: add the public-release scan and remove personal details from agent docs" \
  -m "Replace the owner e-mail address in AGENTS.md and the attribution audit with a role description and reword two internal tool names. Commit metadata is unchanged."
```

**Step 3: verify the commits (CLAUDE.md audit)**
```bash
git status --short                                   # expect nothing
git log -3 --format=fuller | sed -E 's/<[^>]+>/<email>/g'
git log main..HEAD --format='%an <%ae> | %cn <%ce>' | sort -u | sed -E 's/<[^>]+>/<email>/g'    # expect one line: the owner identity twice
git log main..HEAD --format=%B | grep -i -c 'co-authored-by'                                     # expect 0
git log --oneline origin/feat/beta-readiness..HEAD | wc -l                                       # expect 42 (39 + 3)
gitleaks git . --log-opts="HEAD" --redact --no-banner --exit-code 0                              # expect 14 findings, all backend/tests
```

**Step 4: push that branch only**
```bash
git push -u origin release/public-v0.1:release/public-v0.1
```

**Step 5: make it the GitHub default branch (the repository is still private here)**
```bash
gh repo edit rizkyagungnurbaskoro/beanlog --default-branch release/public-v0.1
gh repo view rizkyagungnurbaskoro/beanlog --json defaultBranchRef
```

**Step 6: flip visibility to public (irreversible in effect: copies, forks and caches cannot be recalled)**
```bash
gh api repos/rizkyagungnurbaskoro/beanlog/branches --paginate --jq '.[].name'    # last look at what becomes public
gh repo edit rizkyagungnurbaskoro/beanlog --visibility public --accept-visibility-change-consequences
gh repo view rizkyagungnurbaskoro/beanlog --json visibility,defaultBranchRef
curl -sI https://github.com/rizkyagungnurbaskoro/beanlog | head -1               # expect HTTP 200 without credentials
```
Afterwards, optional manual settings in the GitHub UI: secret scanning and push protection (free for public repositories), and a short
repository description. The old `feat/beta-readiness` branch can stay; deleting a remote branch is the owner's call.

## 8. Not done and not verified
- No scan of ignored or untracked-and-ignored files by design (`backend/data/`, `.env*`, backups, `frontend/dist/`).
- `gitleaks` covered the history reachable from `HEAD` and the earlier all-ref run; I did not scan the snapshot commits themselves.
- Dependency vulnerability audits (`npm audit`, `pip-audit`) were not run.
- Brew Bench and Atlas are separate repositories and were not scanned (ledger H-1 and H-2 record their publication findings).
- Binary files (fonts, images) were not inspected for embedded metadata.
- The real contents of the GitHub remote, the repository's current visibility and any forks were not checked: no network or credentials in the scan environment.
- None of the commands in section 7 was run or tested; the commit and push steps assume the remote is `origin` and `gh` is authenticated as the owner.

## 9. Re-run the scan yourself
```bash
git ls-files | grep -E -i '(^|/)\.env|\.(db|sqlite|sqlite3|pem|key|age)$|credentials'
gitleaks git . --log-opts="HEAD" --redact --no-banner --exit-code 0 --report-format json --report-path /tmp/gitleaks.json
git log --format='%an | %cn' | sort | uniq -c
git log --format=%B | grep -i -c 'co-authored-by'
git grep -I -n -E '/Users/[A-Za-z]|\.ts\.net'                                    # expect only placeholder hostnames
git grep -I -n -E '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}' | grep -v -E 'example\.|\.test|anthropic|third-party|@types/'   # review what is left
OWNER_EMAIL="$(git log -1 --format=%ae main)"; git grep -I -l -F -- "$OWNER_EMAIL" || echo "owner e-mail: not in any file"
```
