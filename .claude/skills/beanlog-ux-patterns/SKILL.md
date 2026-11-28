---
name: beanlog-ux-patterns
description: "BeanLog interaction patterns for adding beans, browsing the collection, freshness and inventory, brew logging, recipe comparison, tasting notes and insights. Use when designing flows, forms or acceptance criteria for these features."
---

# BeanLog UX Patterns

Legend: **[C]** confirmed by owner · **[A]** assumption needing owner validation.

## Add / edit coffee
- [C] Record beans with roaster, origin, process, roast date.
- [A] Quick-add needs only roaster + name + roast date; everything else progressive ("More details").
- [A] Autocomplete roasters/origins from previous entries.

## Browse collection (Coffee Library)
- [A] Default sort: active bags by roast date; archive finished bags rather than delete.
- [A] Dense list view on desktop, single-column list on mobile; filters for process, origin, status.

## Freshness & inventory
- [A] Show "days since roast" as text + subtle status, never colour alone.
- [A] Remaining weight decremented by logged brew doses; manual correction allowed.

## Brewing session
- [A] Start from a recipe or last session for this coffee; prefill, edit deltas only.
- [A] Mobile-first logging with large numeric inputs; optional timer.
- [A] Advanced params (bloom, pours, TDS) behind progressive disclosure.

## Compare recipes
- [A] Side-by-side parameter table with differences highlighted; max 2–3 items.

## Tasting notes
- [A] Free text first; optional structured descriptors and a single rating.

## Insights
- [A] Only derived from the user's real data (e.g. best-rated ratio per coffee). No fabricated metrics.

## Every flow defines
Entry point · minimum required fields · keyboard path · empty/loading/error/success states · undo or confirm for destructive actions · acceptance criteria (Given/When/Then).
