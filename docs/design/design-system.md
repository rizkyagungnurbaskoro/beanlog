# Design System

**Status: v1 implemented (Phase 3E/3F).** Direction and rationale: [directions.md](directions.md).

## Source of truth
`frontend/src/styles/tokens.css` (custom properties, light + dark via `prefers-color-scheme`). Base element styles in `base.css`; shared component classes in `components.css`. Plain CSS, no framework.

## Tokens
- Colour: `--color-bg`, `--color-surface`, `--color-surface-sunken`, `--color-text`, `--color-text-muted`, `--color-border`, `--color-border-strong`, `--color-accent`, `--color-accent-ink`, `--color-accent-soft`, `--color-cherry`, `--color-resting`, `--color-ready`, `--color-danger`, `--color-danger-soft`, `--color-focus`.
- Type: `--font-sans`, `--font-serif`; `--text-xs … --text-3xl`; `--leading-tight|normal|prose`.
- Space: 4 px base, `--space-1 … --space-10`.
- Shape: `--radius-sm` (3 px, inputs/buttons), `--radius-md` (6 px, panels). Borders 1 px. No elevation except dialogs (`--shadow-dialog`).
- Motion: `--motion-fast` 120 ms; zero under `prefers-reduced-motion`.

## Components (`frontend/src/components/`)
| Component | Variants / states |
|---|---|
| `Button` | `primary`, `secondary`, `quiet`, `danger`; sizes `md`/`sm`; disabled, pending (`aria-busy`, label kept) |
| `Field` | label, hint, required/optional marker, field error (`aria-describedby`, `aria-invalid`) |
| `Dialog` | native `<dialog>`, focus trap by the browser, Esc closes, confirm variant for consequential actions |
| `StatusMark` | text label with a 7 px square; kinds: resting, ready, unknown, finished, cancelled, opened, unopened |
| `RestLine` | days-since-roast against the preferred rest; text equivalent always rendered |
| `CoffeeArtwork` | photo via `/api/v1/photos/{id}/file`, or typographic artwork labelled "Artwork — no photo yet"; broken image falls back to artwork |
| `EmptyState`, `ErrorState`, `Skeleton` | every list/detail; error offers retry |
| `Pagination` | previous/next + "21–40 of 63" |
| `Toast` | polite live region; errors use assertive |

Every interactive element: visible `:focus-visible` ring (2 px accent, 2 px offset), ≥ 44 px target on touch layouts, keyboard operable.
