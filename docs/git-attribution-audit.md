# Git attribution audit (read-only), 2026-12-11

Purpose: document where historical commits carry an AI author, committer or `Co-Authored-By`
trailer, or any identity other than the owner's. **Nothing was changed.** No history was
rewritten, no identity altered, nothing was pushed. Cleanup is a separate owner decision.

Commands used (all read-only):
```bash
git log --all --format='%an <%ae> | %cn <%ce>' | sort | uniq -c
git log --all --format=%B | grep -ci 'co-authored-by'
```

## Brew Bench (`~/brew-bench`)

Owner identity: `rizkyagungnurbaskoro <rizky.nurbaskoro@gmail.com>` (author and committer).

| Commit | Date | Author / committer | `Co-Authored-By` trailer | Subject |
|---|---|---|---|---|
| `019aa0b` | 2026-11-18 | `Claude <noreply@anthropic.com>` | Claude Sonnet 5.5 | Brew Bench: engine, Vapor server, SwiftUI iOS app |
| `54788f0` | 2026-11-18 | `Claude <noreply@anthropic.com>` | Claude Sonnet 5.5 | CI: Swift 6.0 toolchain for server, macos-15 runner, dynamic simulator |
| `266c0fb` | 2026-11-18 | `Claude <noreply@anthropic.com>` | Claude Sonnet 5.5 | iOS: rename duplicate Models.swift files |
| `8cc683b` | 2026-11-18 | `Claude <noreply@anthropic.com>` | Claude Sonnet 5.5 | iOS: mark selectBean @MainActor |
| `544cb58` | 2026-11-18 | `Claude <noreply@anthropic.com>` | Claude Sonnet 5.5 | README: CI status |
| `8bf76a9` | 2026-11-19 | owner | Claude Opus 5.5 | Kitchen UX, gear shelf, catalog, and dial-in assistant |

- Six commits in total: five authored and committed as `Claude`, one authored by the owner
  that carries a trailer. Every other commit (9, all Phase 7D/7E work and merges) is the owner
  identity with no trailer.
- **All six are already published**: `origin/main` is `544cb58` (the five `Claude` commits)
  and `origin/feature/kitchen-ux-dial-in` is `8bf76a9`, on `github.com/rizkyagungnurbaskoro/brew-bench`.
  Removing them would mean rewriting published history and a force-push, which is out of scope
  and needs your explicit decision (including whether the remote's collaborators or forks exist).
- They are ancestors of local `main` (`09b60f5`), `feature/kitchen-ux-dial-in`,
  `feature/beanlog-connected` and `feature/phase-7e-connected-alpha`.
- No licence or third-party notice lives only in those commit messages; the repository's
  notices are files and are unaffected.

## BeanLog (`~/Desktop/BeanLog/beanlog`, all refs)

One identity (the owner's), no trailers, no remotes.

## Atlas (`~/Projects/atlas`, all refs)

No AI identity and no trailers. Unexpected placeholder identity: **8 merge commits on
2026-11-27 authored and committed by `sim <sim@invalid>`** (`c678914`, `a595146`, `8b77984`,
`756cbe3`, `a63f5ca`, `8fe5e13`, `21d2a01`, `e846634`, all "Merge commit '…' into HEAD").
They look like simulation/test merges, not AI authorship. Also 38 commits authored by
`Rizky Agung Nurbaskoro <rizky.nurbaskoro@gmail.com>` and committed by GitHub (web merges),
which is a normal GitHub-generated committer. Left untouched.

## Options for you to decide later (none taken)

1. Leave as is, and rely on the audit above (no remote risk, nothing to explain later).
2. Rewrite the six Brew Bench commits (new author/committer, trailers removed) on a branch,
   verify the trees are identical, then replace the published branches with a force-push.
   Changes every descendant commit id and invalidates clones and any references to those ids.
3. Add a `.mailmap` (display-only: `git log`/`shortlog` would show the owner for the
   `Claude` entries, history untouched). This is reversible and needs no force-push.
