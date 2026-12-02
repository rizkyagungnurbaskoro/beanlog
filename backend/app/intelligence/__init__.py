"""Coffee Intelligence (ADR-9): read-only analytics over existing records.

Nothing here is persisted. ``facts.load_facts`` reads the owner's records once, applies the
exclusion rules (cancelled bags, voided/draft brews, archived records, blind identities) and
hands plain dataclasses to pure calculation modules, which are tested with known results.
"""
