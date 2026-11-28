# Design System

**Status: STRUCTURE ONLY — no tokens are approved.** Values are filled in after the owner selects a direction in [directions.md](directions.md).

## Source of truth
CSS custom properties in one file (proposed: `frontend/src/styles/tokens.css`), documented here. No Tailwind or component library unless approved.

## Token categories (names proposed)
- Colour (semantic): `--color-bg`, `--color-surface`, `--color-text`, `--color-text-muted`, `--color-border`, `--color-accent`, `--color-focus`, status: `--color-fresh`, `--color-resting`, `--color-stale`, `--color-danger`, `--color-success`. Light + dark.
- Typography: `--font-display`, `--font-body`, `--font-mono`; size scale `--text-xs…--text-xl`; tabular numerals for measurements.
- Spacing: 4 px base scale `--space-1…--space-8`.
- Radius, border width, elevation (minimal), motion durations with `prefers-reduced-motion`.

## Component standards
Every interactive component documents: variants (explicit, not boolean sprawl), states (default, hover, focus-visible, active, disabled, loading, error), keyboard behaviour, and minimum 44 px touch target.

## Pending owner decisions
1. Visual direction. 2. Typefaces and licensing. 3. Palette and dark mode priority.
