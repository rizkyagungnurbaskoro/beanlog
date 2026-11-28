# BeanLog visual directions

Status: PROPOSED — no direction selected. Owner approval required before tokens or UI implementation.

Three candidate directions for BeanLog, a single-user Coffee OS (React SPA, desktop and mobile). Hex values are candidates for exploration, not tokens. Contrast ratios are estimates and must be verified with a checker before any token is approved. Named references (Aesop, Linear, Day One, Tim Wendelboe, Are.na, Readwise Reader) are cited for principles only.

Shared constraints for all three: WCAG 2.2 AA, tabular numerals for g, °C, s and ratios, 44 px touch targets, visible focus, `prefers-reduced-motion`, sentence-case labels, no beige/brown default, no decorative charts, no card-in-card.

---

## 1. Editorial Coffee Journal

**Product design rationale.** Treats each bean and brew as an entry worth reading later. Tasting notes and context (roaster, origin, process) are the primary content; parameters sit beside them as marginalia. Fits the journal half of the product.

**Emotional character.** Considered, quiet, literate. Like a well-kept notebook, not a magazine cover. Principle borrowed from Day One (entries over records) and Aesop (restraint, typographic confidence).

**Typography.**
- Display and headings: Newsreader (Google Fonts), optical sizes, regular and medium only. No italic-one-word accents.
- Body and tasting notes: Newsreader text size, 1.6 line-height, max ~70 characters.
- UI, labels, parameters: Inter Tight or system-ui, with `font-variant-numeric: tabular-nums` for all numbers.
- Scale: 1.25 ratio, five steps; headings sized for scanning, nothing above ~32 px in-app.

**Colour palette exploration.**
| Role | Hex | Note |
|---|---|---|
| Paper (background) | `#F6F7F4` | Cool, faintly green-grey; deliberately not cream |
| Ink (text) | `#1B1E1C` | ~16:1 on paper |
| Secondary text | `#5A615C` | ~6:1 on paper, AA for body |
| Rule / border | `#D9DCD6` | Non-text only |
| Cherry (accent, primary action) | `#8E2A24` | Coffee-cherry red, ~7.5:1 on paper |
| Fresh (status) | `#2E6B4A` | Freshness "at peak", ~6:1 |
| Ageing (status) | `#8A5A00` | Past-peak warning, ~5.5:1; pair with text label |
| Dark-mode paper | `#161917` | Ink inverts to `#E6E8E3` |

**Layout principles.** Single reading column (~680 px) with a narrow right margin column for parameters and metadata on desktop. Left-aligned throughout. Hierarchy from type size and spacing; hairline rules only where they separate entries.

**Information density.** Low to medium. Generous vertical rhythm. Parameters compact but secondary.

**Desktop and mobile behaviour.** Desktop: reading column plus margin column; a slim left index of beans. Mobile: margin column collapses inline beneath each entry heading as a compact parameter line; bottom bar holds "Log brew".

**Coffee Library interaction concept.** A list of entries, each a short paragraph: roaster and name as heading, origin and process as a sentence, freshness as a word plus days since roast, remaining grams right-aligned. Opening a bean shows its page with every brew beneath it in reverse date order.

**Brewing session interaction concept.** "Log brew" opens a page that reads like writing an entry: pick bean, parameters as a compact row of numeric fields (dose, water, temp, time, grind) with the ratio computed live, then a large free-text tasting field and a rating. Notes are the focal point; parameters prefill from the last brew of that bean.

**Strengths.** Distinctive and calm; honours tasting notes; ages well; low visual noise.

**Trade-offs.** Weaker for side-by-side recipe comparison; low density means more scrolling for heavy loggers; serif-led UI needs care on small screens.

---

## 2. Precision Brewing Laboratory

**Product design rationale.** Treats brewing as controlled experimentation. Parameters, ratios and their change over time are the primary content; comparison and insight are first-class. Fits the operating-system half of the product.

**Emotional character.** Exact, responsive, trustworthy. Instrument-like, never clinical-cold. Principle borrowed from Linear (keyboard-first speed, crisp hierarchy) and Tim Wendelboe's published recipes (parameters stated plainly).

**Typography.**
- One family: IBM Plex Sans (Google Fonts) for UI and headings; weights 400/500/600.
- Numbers: IBM Plex Sans with tabular figures (not a separate monospace), right-aligned in columns, units in secondary colour.
- Notes: Plex Sans at body size; no serif.
- Scale: 1.2 ratio, compact; 13–15 px for data rows.

**Colour palette exploration.**
| Role | Hex | Note |
|---|---|---|
| Surface | `#F2F3F1` | Neutral graphite-light |
| Raised surface | `#FFFFFF` | Inputs and active panel only |
| Ink | `#15191A` | ~16:1 on surface |
| Secondary text / units | `#5B6366` | ~5.8:1 |
| Grid line | `#D6DADB` | Non-text |
| Signal (accent, focus, active value) | `#B04A00` | Burnt orange from roast-curve vocabulary; ~5:1, verify; must not drift toward terracotta defaults |
| Within target (status) | `#1F6E43` | Ratio/time within user's target |
| Off target (status) | `#A3291F` | Always paired with a value delta, not colour alone |

**Layout principles.** Table-first. Fixed columns for parameters, aligned decimals, sticky headers. Split view on desktop: list left, detail or comparison right. Left-aligned text, right-aligned numbers.

**Information density.** High. Many sessions visible at once; detail panels avoid wasted whitespace.

**Desktop and mobile behaviour.** Desktop: split pane, full keyboard flow (n for new brew, j/k to move, c to compare). Mobile: tables become stacked rows with a fixed two-line format (bean + date; parameter line); comparison limited to two sessions shown as a diff.

**Coffee Library interaction concept.** Sortable, filterable table: roaster, origin, process, variety, roast date, days off roast, remaining g, freshness state. Inline edit of remaining weight. Selecting a row shows that bean's brew history as a compact parameter table.

**Brewing session interaction concept.** A dense form ordered like the brew itself: bean, method, dose, water (ratio live), temp, grind, then a timer that writes time on stop. Each field shows the previous value for this bean as a hint. After save, the session can be pinned against another for a parameter diff (changed values highlighted with deltas).

**Strengths.** Best for comparison and real-data insights; fastest daily logging; scales with many sessions.

**Trade-offs.** Risk of reading as a generic dashboard if not disciplined; tasting notes feel secondary; less emotional warmth for the journal side.

---

## 3. Modern Coffee Archive

**Product design rationale.** Treats the collection as an archive of objects: each bean is a catalogued item with provenance, and brews are records attached to it. Balances journal and system by organising around the bean as the unit.

**Emotional character.** Collected, orderly, tactile. Like a well-labelled specimen drawer. Principle borrowed from Are.na (blocks and connections, quiet structure) and Readwise Reader (calm reading with metadata at hand).

**Typography.**
- Headings and item names: Instrument Sans (Google Fonts), semi-condensed feel, 500/600.
- Body and notes: Source Serif 4 (Google Fonts) for tasting notes only, giving them a distinct voice.
- Catalogue data: Instrument Sans with tabular numerals; catalogue numbers and dates given fixed widths.
- Scale: 1.25 ratio; item titles moderate, never hero-sized.

**Colour palette exploration.**
| Role | Hex | Note |
|---|---|---|
| Ground | `#EDEEEA` | Stone grey |
| Item surface | `#FAFAF8` | Catalogue card, one level only |
| Ink | `#1A1C1A` | ~15:1 on item surface |
| Secondary text | `#575C57` | ~6:1 |
| Archival green (accent) | `#2F5D4F` | Primary actions and selection, ~7:1 |
| Stamp red (status) | `#A12B2B` | Finished / out of stock |
| Freshness amber (status) | `#8C6200` | Resting or past peak, ~5:1, always labelled |
| Dark-mode ground | `#171917` | Item surface `#202320` |

**Layout principles.** A grid of catalogue entries of one size (no bento, no nested cards), each with the same field order so the eye learns positions. Detail view is a two-column record: provenance left, brew log right. Left-aligned; consistent field order everywhere.

**Information density.** Medium. Each item shows six or seven fields; detail pages are full but structured.

**Desktop and mobile behaviour.** Desktop: 3–4 column catalogue grid, switchable to list. Mobile: single-column list of entries; detail record stacks provenance above brew log; "Log brew" available from each bean record.

**Coffee Library interaction concept.** Catalogue entries with a consistent field block (roaster, origin, process, variety, roast date, remaining g) and a freshness state. Filter by any field; group by roaster, origin or state (in rotation, resting, finished). Finished beans stay in the archive, dimmed, not deleted.

**Brewing session interaction concept.** Brews are logged from a bean's record, so bean context is always present. The form is a record sheet: parameters in a fixed grid, tasting notes in serif below. Past brews for the bean appear as a ledger beside the form so the user can repeat or adjust one.

**Strengths.** Clear mental model (bean as the unit); keeps history valuable; balanced density; distinctive without being loud.

**Trade-offs.** Grid can slide toward a card kit if not held to one level; cross-bean recipe comparison needs an extra view; two families add some cost.

---

## Comparison

| | Editorial Journal | Precision Lab | Modern Archive |
|---|---|---|---|
| Daily-use suitability | Medium: pleasant, slower to log | High: fastest logging and comparison | High: bean-centred logging is natural |
| Density | Low to medium | High | Medium |
| Distinctiveness | High | Medium (dashboard risk) | Medium to high |
| Implementation cost | Medium (serif tuning, margin layout) | Medium to high (tables, keyboard, diffs) | Medium (grid, record layout, two families) |

## Decision needed from owner

Choose one:
1. Adopt one direction as is.
2. Hybrid: name which direction leads and what to borrow from another.
3. Revise: say what is missing or wrong, and a new round will follow.

Recommendation only: lean toward a hybrid led by Modern Archive, borrowing the Precision Lab's parameter tables, previous-value hints and comparison diff. The archive's bean-as-unit model fits both the journal and the operating-system halves, while the lab's density covers recipe comparison and insights. Editorial Journal's serif notes treatment could carry over to tasting notes. This is a design judgement, not based on user research.
