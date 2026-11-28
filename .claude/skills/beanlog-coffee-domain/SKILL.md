---
name: beanlog-coffee-domain
description: "Specialty coffee domain vocabulary and data-modelling guidance for BeanLog (beans, roasts, origins, brewing parameters, tasting). Use when modelling coffee data, naming fields, validating realistic values or writing coffee-related copy."
---

# BeanLog Coffee Domain

## Core entities (proposed, not yet approved as schema)
- **Bean / Coffee**: roaster, name, origin country, region, farm/producer, variety(ies), process (washed, natural, honey, anaerobic, other), roast date, roast level (optional, roaster-stated), bag weight, price, notes.
- **Brew session**: coffee, method (V60, Kalita, AeroPress, espresso, French press, other), grinder + setting, dose (g), water (g) or yield (g, espresso), ratio (derived), water temp (°C), total time (s), bloom, recipe ref, rating, tasting notes.
- **Recipe**: reusable parameter set per method.
- **Tasting note**: free text plus optional structured descriptors (acidity, sweetness, body, finish) — scale TBD by owner.

## Domain rules
- Freshness is relative to **roast date**, not purchase date. Rest windows vary by method (espresso usually longer) — present as guidance, not hard rules.
- Ratio is derived (`water / dose`), never stored independently of its inputs.
- Store grams and °C; display conversion is a UI concern.
- Varieties and processes are open vocabularies: suggest common values, allow free text.
- Do not invent cupping scores, flavour wheels or "AI insights" without owner approval.

## Realistic test values
Filter: 15 g / 250 g water, 92–96 °C, 2:30–3:30. Espresso: 18 g in / 36–40 g out, 25–32 s.
