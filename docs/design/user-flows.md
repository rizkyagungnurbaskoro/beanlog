# User Flows

**Status: PROPOSED.** Based on the BeanLog product concept; not validated with user research. Items marked **[A]** are assumptions requiring owner confirmation. Patterns: skill `beanlog-ux-patterns`.

## 1. Add a coffee
Library → "Add coffee" → roaster, name, roast date (required **[A]**) → optional details (origin, process, variety, weight, price) → Save → coffee detail.
Acceptance: Given an empty library, When I save roaster+name+roast date, Then the coffee appears with "N days since roast".

## 2. Log a brew
Coffee detail or global "Log brew" → prefilled from last session for that coffee **[A]** → adjust dose/water/temp/time/grind → optional rating + notes → Save.
Acceptance: Given a coffee with a previous brew, When I start a new brew, Then parameters are prefilled and only edits are required.

## 3. Browse library
List of active coffees sorted by roast date **[A]**; filter by process/origin/status; archive finished bags.

## 4. Compare recipes
Select 2–3 brews → side-by-side parameter table with differences highlighted **[A]**.

## 5. Tasting notes
Free text first; optional structured descriptors and rating **[A]** (scale undecided).

## 6. Insights
Only derived from real logged data **[A]**; empty state explains how many brews are needed.

## States for every flow
Empty (with next action), loading, error (specific + retry), success (confirmation, undo where destructive).
