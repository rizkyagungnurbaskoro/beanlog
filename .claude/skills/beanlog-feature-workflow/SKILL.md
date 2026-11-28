---
name: beanlog-feature-workflow
description: "Repeatable BeanLog feature delivery process from requirements to completion report. Use when starting any Standard or Complex feature, or when unsure which steps a change needs."
---

# BeanLog Feature Workflow

1. **Understand** the requirement; separate confirmed facts from assumptions.
2. **Locate** relevant files (search first).
3. **Consult** design/domain/architecture specialists only if the change needs it.
4. **Acceptance criteria** — short Given/When/Then list.
5. **Approval** for consequential changes: dependencies, schema, public API, visual direction, deployment.
6. **Implement** the smallest coherent increment.
7. **Targeted tests** for touched code.
8. **Broader verification** (full suite, lint, build, browser check) when risk warrants.
9. **Independent review** (`reviewer`) for non-trivial or security-relevant changes.
10. **Completion report**: what changed, files, verification actually run, risks, owner decisions. Update `docs/progress.md` at meaningful checkpoints.

Pick the operating mode from `beanlog-context-efficiency`. Skip steps that add no value for a Quick Fix, but never skip verification.

Commits follow the Git policy in `CLAUDE.md` (owner approval, no AI attribution).
