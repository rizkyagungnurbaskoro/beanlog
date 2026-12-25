# Design System

**Status: v1 implemented (Phase 3E/3F); type and colour replaced by the "The shelf" redesign (approved 2026-12-24).** [directions.md](directions.md) records the v1 direction and rationale.

## Source of truth
`frontend/src/styles/tokens.css` (custom properties; each themed value holds its light and dark colour, see Theme below). Base element styles in `base.css`; shared component classes in `components.css`; shell and page-header styles in `frontend/src/app/shell.css`. Plain CSS, no framework.

## Tokens
- Core colour: `--color-bg`, `--color-surface`, `--color-surface-sunken`, `--color-text`, `--color-text-muted`, `--color-border`, `--color-border-strong`, `--color-accent`, `--color-accent-ink`, `--color-accent-soft`, `--color-cherry`, `--color-resting`, `--color-ready`, `--color-danger`, `--color-danger-soft`, `--color-focus`.
- Type: Archivo only, one self-hosted variable font with weight and width axes (`@fontsource-variable/archivo`). `--font-sans`, `--font-display` (headlines), `--font-figure` (numbers); `--font-serif` is kept as a name for prose and resolves to the same family. `--text-xs … --text-3xl`; `--leading-tight|normal|prose`.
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

### Surfaces, text and lines
| Token | Light | Dark |
|---|---|---|
| `--color-bg` | `#f8f7f5` | `#17110d` |
| `--color-surface` | `#ffffff` | `#261c15` |
| `--color-surface-sunken` | `#e7e0d8` | `#3a2c22` |
| `--color-text` | `#231a14` | `#f3ece0` |
| `--color-text-muted` | `#6a5d53` | `#cbbda9` |
| `--color-border` | `#ddd6ce` | `#4a3a2e` |
| `--color-border-strong` | `#8a7b6e` | `#93826f` |
| `--color-ready` | `#2e6b4a` | `#86c29e` |
| `--color-danger` | `#8f3a2c` | `#e08a7f` |

The dark `--color-text-muted` was not read back from Figma. The dark `--color-border` is slightly lighter than the handoff value (approved), so that lines stay visible on the sunken surface.

### Hero and crema colour
| Token | Light and dark | Use |
|---|---|---|
| `--color-hero` | `#231a14` | Espresso hero surface |
| `--color-hero-ink` | `#ffffff` | Primary text on the hero |
| `--color-hero-muted` | `#cbbda9` | Secondary text and rules on the hero |
| `--color-hero-accent` / `--color-hero-accent-ink` | `#d9a066` / `#231a14` | Crema text, marks and fills on the hero, and text on those fills |
| `--color-hero-line` / `--color-hero-edge` | `#4a3426` / `#7a6655` | Lines and outline buttons on the hero |
| `--color-low-stock` | `#ffb39f` | Low stock, on espresso only |

| Token | Light | Dark | Use |
|---|---|---|---|
| `--color-crema` | `#c0813f` | `#d9a066` | Graphics only on normal surfaces |
| `--color-crema-ink` | `#8a531f` | `#d9a066` | Accent text on normal surfaces |

### Shelf and flavour colour
Used by the shelf (`/`, `/inventory` and a bag's own page) and the Coffees list.

- Shelf objects: `--shelf-board`, `--bag-tie`, `--bag-ghost` (full size of an opened bag, on espresso), `--bag-ghost-on-light`.
- Flavour family of the first tasting note, each with a `-ink` label colour: `--flavour-floral|citrus|orchard|berry|dried|sugar|cocoa|spice|none`. Colour is never the only cue: write the note next to it.

### Roast artwork colour
| Token / ink | Light | Dark | Use |
|---|---|---|---|
| `--roast-light` / `--roast-light-ink` | `#e3cfa6` / `#241a10` | `#e3cfa6` / `#241a10` | Light roast artwork / text |
| `--roast-medium-light` / `--roast-medium-light-ink` | `#d2ab72` / `#241a10` | `#d2ab72` / `#241a10` | Medium-light roast artwork / text |
| `--roast-medium` / `--roast-medium-ink` | `#b98652` / `#1f140c` | `#b98652` / `#1f140c` | Medium roast artwork / text |
| `--roast-medium-dark` / `--roast-medium-dark-ink` | `#7f5233` / `#f6ecdc` | `#7f5233` / `#f6ecdc` | Medium-dark roast artwork / text |
| `--roast-dark` / `--roast-dark-ink` | `#4a2f20` / `#f6ecdc` | `#4a2f20` / `#f6ecdc` | Dark roast artwork / text |

## Headlines and figures
One rule each in `tokens.css`, so feature stylesheets set only size and line height.

- Headlines (`h1`, `.display`, the auth wordmark, the brew ticket name): `--font-display`, weight 700, `font-stretch: 116%`, letter-spacing -0.015em.
- Figures (`.figure-type` and the existing overview, intelligence, journal, bag, brew ticket and timer figures; numbers inside sentences and table cells stay body text): `--font-figure`, weight 700, `font-stretch: 80%`, tabular numerals. Add new ones to that selector or use `.figure-type`.

## Page header
The shared `PageHeader` H1 is `--text-3xl` (2.5 rem) on desktop and `--text-2xl` (2 rem) below 860 px. Its optional eyebrow is `--text-xs`, muted, with 0.02 em tracking. Sentence case everywhere: no uppercase transforms or uppercase labels.

## App shell
An espresso header in both themes holds the wordmark, five sections (Shelf, Coffees, Brew, Taste, Insights), search, theme, account and Add coffee. Below 860 px the sections become a five-column bottom bar. Old URLs are unchanged; `frontend/src/app/sections.ts` maps each path to its section, which gets `aria-current` and a crema bar. Search, account and feedback pages belong to no section. The Shelf and Coffees list pages show a `.sub-nav` to their sibling pages.

## The shelf
`features/shelf/` draws coffee in stock; `components/CoffeeBag` is the shared bag.

- A bag's height is `full × (0.24 + 0.76 × left / bought)`, the ratio held to 0..1; without a purchased weight it is drawn full. Full height and width come from the bag size (100 g 160×80 to 1000 g 370×120 px, interpolated between).
- An opened bag has a tie and a `--bag-ghost` shape of its full size behind it; a sealed one has a crimped top. This follows the bag's opening state from the API, not the weight left: a sealed bag after a negative stock adjustment is drawn shorter but stays sealed.
- Colour is the flavour family of the coffee's first tasting note (`flavourFamily.ts`); unknown or missing notes use `--flavour-none`. The note is written under the bag.
- The number is days since roast, `?` without a roast date.
- Each bag is one link to `/bags/:id`. Extra bags scroll sideways inside the shelf, never the page.

## Coffees
`features/library/LibraryPage` (`/library`) lists every coffee; Roasters and Wishlist stay in the `.sub-nav`.

- The flavour strip filters by the family of the first note; each segment grows with its count and is written with its name and number. Process and stock chips follow. Each is a toggle (`aria-pressed`, one per kind).
- The address holds the filters (`flavour`, `process`, `stock`, `q`, `roaster`, `country`, `fav`, plus `status` and `sort`). A chosen filter or search adds a history entry, so Back undoes it. Flavour, process and stock are applied in the browser over the whole list; counts are of the searched list.
- The default order is grouped by region; any other sort is one list.
- All nine flavour segments always show, with a zero where a family has none, and the strip stays above the message when nothing matches, so a chip never disappears under a press or a focus.
- Rows have no favorite toggle; it is on the coffee's own page.
- When filters match nothing, the headline says so, the filters are named and each can be removed.

## Coffee page
`features/library/` draws `/coffees/:id`.

- The hero takes the flavour colour and its ink across the window, with the facts on a white paper label (both themes).
- Under it, the latest four completed brews stand side by side, oldest first, with the bag beside them. Below 560 px each row's name sits above its values.
- The headline claims a pattern only from three or more brews of one method, with the value recorded in all of them and moving one way (`brewComparison.ts`). A rating is joined to the grind ("as the grind got finer") only when both changed between the same brews. "Finer" and "coarser" are said only for click settings on one grinder. Otherwise it says what varied, or names the page plainly.

## Theme
System (default), Light or Dark, chosen with `ThemeToggle`, a select in the app header at every width, and remembered on this device only, in `localStorage` under `beanlog.theme`. No account or API setting. System leaves `<html>` without `data-theme`, and the colours follow `prefers-color-scheme`; Light and Dark set `data-theme`, which forces the scheme. Define each themed colour once as `var(--theme-light, …) var(--theme-dark, …)`; do not add colours to the `prefers-color-scheme` block. `light-dark()` is not used, so browsers without it keep their colours. The logic is in `frontend/src/app/theme.ts`; `main.tsx` applies the stored choice before React renders.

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
