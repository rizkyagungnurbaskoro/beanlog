# Public-repository hygiene scan and release prep

Scan date: 2026-12-21, on local `main` `5b2ed41` plus the changes prepared for the release branch. Scope: this repository only (BeanLog).
Round 1 covered the 597 tracked files and the git history; round 2 (the "extended scan", section 3) covered the tracked files **and** the then-new
release docs (602 files), because those are published too. Personal databases, `.env*` files and `backend/data/` were never opened. This report names
categories and `file:line` locations and does not repeat any personal value.

**Publication update (2026-12-23): `release/public-v0.1` is public and is the repository's default branch.** The hosted product remains an invite-only
closed beta; publishing the source did not deploy the service or open registration.

**Agent-tooling update (2026-12-31):** `.claude/`, `.agents/`, `.opencode/`, `.ki/`, `AGENTS.md`, `CLAUDE.md`, `opencode.json` and
`skills-lock.json` were untracked from the public repository. They remain on disk and are linked into worktrees, and remain in earlier Git history.

## 1. Verdict
No committed secret was found in the scanned tree or history. The owner decisions that enabled publication are recorded in section 2, and the items
intentionally retained in the public source are listed in section 5. Section 6 records the publication outcome; sections 7 and 8 preserve the scan's
limitations and reproduction commands.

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
| Agent tooling configuration (historical scan item) | `opencode.json`, `.claude/` and the other paths in the 2026-12-31 update above | retained in the scanned release as tooling config with deny rules and no secret; untracked on 2026-12-31, with earlier history unchanged |
| Owner nickname and seed-data note | `docs/beta-readiness.md:85`, bundle id in `docs/connected-alpha.md:209,350,378` | the ledger is a record; bundle ids are public in any App Store build |
| Personal-alpha state table | `docs/beta-readiness.md` section M0 | operational facts about the owner's Mac; no secret |
| AI identity rows | `docs/git-attribution-audit.md:19-23` (a `noreply` address of an AI tool) | the audit's subject; not personal data |
| GitHub handle in a URL | `docs/git-attribution-audit.md:30` | public handle |
| 14 scanner findings | `backend/tests/**` | synthetic fixtures; add a `.gitleaks.toml` allowlist if you run a scanner in CI |
| Python dependency notices | repository | only `psycopg` has a notice file; whether the others need one is a legal question I did not answer |

## 6. Publication outcome
- `release/public-v0.1` was published as the public default branch. The release contains the reviewed source snapshot and the decisions in section 2.
- The release was published as one explicit branch, not with `--mirror`, `--all` or `--tags`; internal snapshot refs were not part of it.
- The Phase B experiment branches remained outside the release: `feature/ai-assistant-*`, `feature/ai-engine-*`, `integration/phase-b-*`,
  `docs/ai-phase-b-handover` and `docs/phase-b-final-refresh`.
- Source publication did not change deployment, registration, backups or hosted-data access. Existing commit metadata became public with the released history by owner decision.

## 7. Original scan limitations
- Ignored files were excluded by design (`backend/data/`, `.env*`, backups, `frontend/dist/`).
- `gitleaks` covered the history reachable from the scanned `HEAD` and the earlier all-ref run; internal snapshot commits were not scanned.
- Dependency vulnerability audits (`npm audit`, `pip-audit`) were not part of this scan.
- Brew Bench and Atlas are separate repositories and were not scanned (ledger H-1 and H-2 record their publication findings).
- Binary files (fonts, images) were not inspected for embedded metadata.
- The original scan did not inventory the live GitHub remote or forks. The public/default-branch statement above is the later publication status, not a claim that the original offline scan verified the remote.

## 8. Re-run the scan yourself
```bash
git ls-files | grep -E -i '(^|/)\.env|\.(db|sqlite|sqlite3|pem|key|age)$|credentials'
gitleaks git . --log-opts="HEAD" --redact --no-banner --exit-code 0 --report-format json --report-path /tmp/gitleaks.json
git log --format='%an | %cn' | sort | uniq -c
git log --format=%B | grep -i -c 'co-authored-by'
git grep -I -n -E '/Users/[A-Za-z]|\.ts\.net'                                    # expect only placeholder hostnames
git grep -I -n -E '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}' | grep -v -E 'example\.|\.test|anthropic|third-party|@types/'   # review what is left
# first set OWNER_EMAIL to the address you are checking for; the next line stops with an error if it is empty or if git grep fails
git grep -I -l -F -- "${OWNER_EMAIL:?is empty, set it to the e-mail address to search for}" || { [ $? -eq 1 ] && echo "owner e-mail: not in any file"; }
```
