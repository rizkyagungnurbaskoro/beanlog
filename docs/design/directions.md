# BeanLog visual direction

**Status: DECIDED (owner mission brief, 2026-11-29).** Modern Coffee Archive leads; Editorial Coffee Journal and Precision Brewing Laboratory contribute restrained elements. The original three-direction exploration is in Git history (`docs/design/directions.md` before Phase 3E).

## Direction: "the specimen drawer"
Each coffee is a catalogued object with a catalogue number, a fixed field order and an honest record of what is and is not known. The interface should feel like a well-kept archive: quiet stone surfaces, hairline rules, typography doing the work, colour reserved for meaning.

**Why this combination.** The archive model (coffee as the unit, bags and photos attached to it) matches the data model exactly: Coffee → Bags → Ledger events, Coffee → Photos. Editorial elements give the roaster's own words and the owner's notes a reading voice, so the two are never confused with structured data. Precision elements make the inventory trustworthy: tabular numerals, right-aligned quantities, a ledger table with signed deltas. This is a design judgement; it is not based on user research.

## What each direction contributes
| From | Element | Where |
|---|---|---|
| Archive (lead) | Catalogue number `No. 014`, one-level catalogue entries with identical field order, record-style detail pages, "dimmed, not deleted" archive | Library, detail, roasters |
| Archive | Typographic artwork for coffees without a photo (origin + process set on a toned field, labelled as artwork) | Library, detail, overview |
| Editorial | Instrument Serif for display page titles and hero figures, Source Serif 4 for prose: roaster description, roaster tasting notes, personal notes, wishlist notes | Every page header; coffee detail, wishlist |
| Precision | Tabular numerals, gram quantities right-aligned, signed ledger deltas, compact rest-period line | Inventory, bag detail, overview |

## Typography
- **Instrument Sans** (variable, OFL, self-hosted via `@fontsource-variable/instrument-sans`): UI, section headings, data. Weights 400–650. Tabular numerals for every quantity, date and catalogue number.
- **Source Serif 4** (variable, OFL, self-hosted via `@fontsource-variable/source-serif-4`): long-form prose and tasting notes; fallback for the display face.
- **Instrument Serif** (regular only, OFL, self-hosted via `@fontsource/instrument-serif`; owner-approved 2026-12-24): page titles and hero figures through `--font-display`, at weight 400. No synthetic bold.
- Page-header eyebrows: 0.75 rem, sentence case, 0.02 em tracking, muted. Record-field labels stay uppercase (0.06 em tracking) and are used in record blocks only, never on buttons.
- Scale (rem): 0.75 · 0.8125 · 0.9375 (body) · 1.0625 · 1.25 · 1.5 · 2 · 2.5. Page titles use 2.5 rem on desktop and 2 rem on mobile.

## Colour
Warm-leaning stone neutrals (not cream, not brown), one action colour, three meaning colours, all paired with text labels.
| Token | Light | Dark | Use |
|---|---|---|---|
| `--color-bg` | `#EFEEEA` | `#151614` | Ground |
| `--color-surface` | `#FAF9F6` | `#1D1F1C` | Catalogue entries, panels (one level only) |
| `--color-text` | `#1B1C1A` | `#E9E8E3` | Ink |
| `--color-text-muted` | `#5A5B56` | `#A5A69F` | Secondary text and labels |
| `--color-border` | `#D9D7D0` | `#33352F` | Hairlines |
| `--color-accent` | `#2F5D4F` | `#7FB5A3` | Primary actions, selection, focus ring |
| `--color-cherry` | `#8E2A24` | `#E08A7F` | Roaster-notes marker, favorite |
| `--color-resting` | `#7D5800` | `#E0B455` | "Resting" state |
| `--color-ready` | `#2E6B4A` | `#86C29E` | "Rest period reached" |
| `--color-danger` | `#A12B2B` | `#F08C84` | Destructive actions, errors |
Contrast: text tokens were chosen for ≥ 4.5:1 on both `bg` and `surface` (estimated from luminance; verify with a checker before a public release).

## Layout
- Desktop: fixed left rail (wordmark, search, "Add coffee", five destinations). Content max-width 1180 px, 32 px gutters.
- Mobile (< 860 px): top bar (wordmark, search, add) and a bottom bar with the five destinations; 16 px gutters; 44 px targets.
- Catalogue grid: auto-fill columns ≥ 220 px, one card level, image 4:5. List view: a dense table-like listing for scanning.
- Record pages: provenance block left, inventory right on desktop; stacked on mobile.

## Semantics that must stay visually separate
1. **Roaster information** (what the roaster says): serif, labelled "From the roaster", cherry marker.
2. **Physical inventory** (bags, grams, dates): sans, tabular, ledger styling.
3. **Personal observations** (your notes, enjoyment, repurchase): labelled "Your notes", separate block.
Lifecycle (active / finished / cancelled), packaging (unopened / opened) and resting (resting / reached / unknown) are always three separate text labels.

## Freshness copy rules
Freshness is the owner's resting preference, never a rule: "Resting · ready from 24 Jun (your 14-day preference)", "Rest period reached · day 18", "Freshness unknown — no roast date". Never "expired", "stale" or "peak". Resting never disables an action.

## Avoided deliberately
Gradients, glass, heavy shadows (one 1 px border instead), pills everywhere (status is text with a small square marker), icon per field, decorative charts, fake metrics, stock photography, motion beyond 120 ms fades (none under `prefers-reduced-motion`).
