# Design System

**Status: v1 implemented (Phase 3E/3F).** Direction and rationale: [directions.md](directions.md).

## Source of truth
`frontend/src/styles/tokens.css` (custom properties; each themed value holds its light and dark colour, see Theme below). Base element styles in `base.css`; shared component classes in `components.css`; shell and page-header styles in `frontend/src/app/shell.css`. Plain CSS, no framework.

## Tokens
- Core colour: `--color-bg`, `--color-surface`, `--color-surface-sunken`, `--color-text`, `--color-text-muted`, `--color-border`, `--color-border-strong`, `--color-accent`, `--color-accent-ink`, `--color-accent-soft`, `--color-cherry`, `--color-resting`, `--color-ready`, `--color-danger`, `--color-danger-soft`, `--color-focus`.
- Type: `--font-sans`, `--font-serif`, `--font-display` (Instrument Serif for page titles and hero figures, Source Serif 4 as fallback); `--text-xs … --text-3xl`; `--leading-tight|normal|prose`.
- Space: 4 px base, `--space-1 … --space-10`.
- Shape: `--radius-sm` (3 px, inputs/buttons), `--radius-md` (6 px, panels). Borders 1 px. No elevation except dialogs (`--shadow-dialog`).
- Motion: `--motion-fast` 120 ms; zero under `prefers-reduced-motion`.

### Accent colour
| Token | Light | Dark | Use |
|---|---|---|---|
| `--color-accent` | `#8a531f` | `#d9a066` | Primary buttons, links, active navigation |
| `--color-accent-ink` | `#ffffff` | `#1f140c` | Text on an accent fill |
| `--color-accent-soft` | `#f2e6d8` | `#35281d` | Selection, highlighted rows, info banners |
| `--color-focus` | `#8a531f` | `#d9a066` | Focus ring on normal surfaces (inside the espresso panels `tokens.css` sets it to `--color-hero-accent`) |

Green means Ready only (`--color-ready`).

### Hero and crema colour
| Token | Light | Dark | Use |
|---|---|---|---|
| `--color-hero` | `#231a14` | `#2a2019` | Espresso hero surface |
| `--color-hero-ink` | `#f3ece0` | `#f3ece0` | Primary text on the hero |
| `--color-hero-muted` | `#cbbda9` | `#cbbda9` | Secondary text and rules on the hero |
| `--color-hero-accent` | `#d9a066` | `#d9a066` | Crema text and marks on the hero |
| `--color-crema` | `#c0813f` | `#d9a066` | Graphics only on normal surfaces |
| `--color-crema-ink` | `#8a531f` | `#d9a066` | Accent text on normal surfaces |

### Roast artwork colour
| Token / ink | Light | Dark | Use |
|---|---|---|---|
| `--roast-light` / `--roast-light-ink` | `#e3cfa6` / `#241a10` | `#e3cfa6` / `#241a10` | Light roast artwork / text |
| `--roast-medium-light` / `--roast-medium-light-ink` | `#d2ab72` / `#241a10` | `#d2ab72` / `#241a10` | Medium-light roast artwork / text |
| `--roast-medium` / `--roast-medium-ink` | `#b98652` / `#1f140c` | `#b98652` / `#1f140c` | Medium roast artwork / text |
| `--roast-medium-dark` / `--roast-medium-dark-ink` | `#7f5233` / `#f6ecdc` | `#7f5233` / `#f6ecdc` | Medium-dark roast artwork / text |
| `--roast-dark` / `--roast-dark-ink` | `#4a2f20` / `#f6ecdc` | `#4a2f20` / `#f6ecdc` | Dark roast artwork / text |

## Page header
The shared `PageHeader` uses `--font-display` for its H1 at `--text-3xl` (2.5 rem) on desktop and `--text-2xl` (2 rem) below 860 px, at weight 400. Instrument Serif has only a regular weight, so `tokens.css` sets `font-synthesis-weight: none` and sets the other display titles and figures to 400 (add new ones to that selector). Prose that uses `--font-display` in a feature stylesheet (`.brew-verdict__notes`) is pointed back to `--font-serif` there. Its optional eyebrow is `--text-xs`, muted and sentence case, with no uppercase transform and 0.02 em tracking. Uppercase remains reserved for record-field labels.

## Theme
System (default), Light or Dark, chosen with `ThemeToggle` in the app shell (the rail; after the page content below 860 px) and remembered on this device only, in `localStorage` under `beanlog.theme`. No account or API setting. System leaves `<html>` without `data-theme`, and the colours follow `prefers-color-scheme`; Light and Dark set `data-theme`, which forces the scheme. Define each themed colour once as `var(--theme-light, …) var(--theme-dark, …)`; do not add colours to the `prefers-color-scheme` block. `light-dark()` is not used, so browsers without it keep their colours. The logic is in `frontend/src/app/theme.ts`; `main.tsx` applies the stored choice before React renders.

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

### Shared feature CSS
- `.sub-nav` is the Brewing Lab, Sensory Journal and Intelligence sub-navigation. `NavLink` supplies the active class and `aria-current="page"`; the active underline supplements, rather than replaces, the current-page text styling.
- `.scale` and its `__opts`, `__opt` and `__clear` elements are shared by brew reviews and sensory assessments. Options have a padded 36 px minimum target, increasing to 40 px below 480 px.
- `.figures` is the shared figure grid. Intelligence adds `.figures--intel` for its surface, spacing and responsive 10.5 rem columns; its existing `.ix-figure` content styles remain feature-specific.
- Sensory origin labels use the rectangular `.status` mark (`active` for brew reviews, `neutral` otherwise), retaining explicit origin text. Rounded chips remain only for descriptor values and interactive suggestions.

Every interactive element: visible `:focus-visible` ring (2 px accent, 2 px offset), ≥ 44 px target on touch layouts, keyboard operable.
