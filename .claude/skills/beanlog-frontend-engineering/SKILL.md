---
name: beanlog-frontend-engineering
description: "BeanLog frontend conventions for React 19, TypeScript and Vite. Use when writing or changing code under frontend/src, structuring components, fetching API data or styling UI."
---

# BeanLog Frontend Engineering

## Environment
`cd frontend` → `npm run dev | lint | build`. Deps in `package.json`; adding any dependency needs owner approval.

## Conventions
- Strict TypeScript; no `any` without a comment explaining why.
- Function components; colocate component, styles and tests by feature (`src/features/<feature>/`), shared primitives in `src/components/`.
- Plain CSS with custom properties as the token layer (no Tailwind, CSS-in-JS or component libraries without approval).
- Data fetching: small typed `fetch` wrapper in `src/api/`; handle loading, empty, error and success states explicitly.
- Forms: native elements with `<label>`, visible focus, keyboard operable; validate on submit, show inline errors.
- Derive state instead of syncing it with effects.

## External skills (load on demand, not by default)
- `vercel-react-best-practices` — apply client-side rules only (rerender-, js-, bundle-, rendering-). **Ignore** Next.js, RSC and `server-*` rules: BeanLog is a Vite SPA.
- `vercel-composition-patterns` — when a component grows boolean props or variants.
- Visual work: `beanlog-design-language` first.

## Verify
`npm run lint && npm run build`; for significant UI, inspect the running app in a browser (desktop + mobile width) and say so only if actually done.
