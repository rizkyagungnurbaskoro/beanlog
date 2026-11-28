---
name: beanlog-design-language
description: "BeanLog visual identity principles, anti-generic-design standards and design review gate. Use before any visual design, styling, layout or UI review work on BeanLog."
---

# BeanLog Design Language

**Status: principles approved; visual direction and tokens NOT yet selected.** See `docs/design/directions.md` (proposals) and `docs/design/design-system.md` (token structure). Never invent final tokens.

## Character
Premium specialty coffee journal + practical personal operating system. Calm, precise, authored. Built for daily use by enthusiasts, not for screenshots.

## Principles
- Typography carries hierarchy; restrained colour carries meaning (status, freshness), not decoration.
- Thoughtful density: show parameters compactly (tabular numerals for g, °C, s, ratios).
- Contextual actions near the data they affect.
- Every view designs its empty, loading, error and success state.
- Headings sized for scanning, not hero banners.

## Avoid (call out explicitly in reviews)
Generic SaaS dashboards, bento grids, card-in-card, gratuitous gradients, unjustified purple/blue accents, glassmorphism, heavy shadows, pills everywhere, decorative charts, coffee-bean icons on every component, stock photos, marketing copy, gratuitous motion, fake metrics, beige/brown-by-default palettes.

## Accessibility baseline
WCAG 2.2 AA contrast, visible focus, keyboard-complete flows, `prefers-reduced-motion`, labels on all inputs, touch targets ≥ 44 px.

## Design quality gate (significant UI changes)
Evaluate: usability, originality, brand consistency, typography, spacing, hierarchy, accessibility, mobile, keyboard, states, interaction quality, unnecessary complexity. Report concrete findings with file/location and a specific fix — **no numeric scores**. Use `web-design-guidelines` for the a11y/usability pass and `frontend-design` for creative direction. Visual verification only counts if a browser was actually used.
