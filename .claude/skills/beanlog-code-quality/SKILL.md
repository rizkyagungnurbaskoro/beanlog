---
name: beanlog-code-quality
description: "BeanLog standards for naming, typing, error handling, duplication, dependencies and simplification. Use when writing, reviewing or simplifying any BeanLog code."
---

# BeanLog Code Quality

- **Explicit over clever.** Small coherent functions; early returns over nesting.
- **Naming:** domain terms from `beanlog-coffee-domain`; units in names (`dose_g`); booleans as `is_/has_`; React components PascalCase, hooks `useX`.
- **Typing:** full Python type hints; strict TS; no implicit `any`; types at API boundaries mirror Pydantic schemas.
- **Errors:** handle at boundaries; never swallow exceptions; user-facing messages are specific and actionable; log without personal data.
- **Duplication:** extract on the third occurrence, not the first. Business rules live once (backend), UI may mirror for validation hints only.
- **Abstractions:** no generic repositories, factories, base classes or wrapper layers without two concrete uses.
- **Dependencies:** standard library and existing deps first; any new dependency needs justification (size, maintenance, license) and owner approval.
- **React:** avoid boolean-prop sprawl (prefer explicit variants/composition); no components defined inside components.
- **Simplification:** preserve behavior and public interfaces; scope to relevant files; no broad cosmetic refactors; run relevant verification after each change.
