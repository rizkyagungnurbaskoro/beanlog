"""Names the identity migration (9b2f6d1c7e45) must create; tests assert them against
the migrated schema and the production preflight refuses to start without them."""

OWNED_TABLES: tuple[str, ...] = (
    "roaster", "coffee", "coffee_tasting_note", "coffee_bag", "inventory_event", "coffee_photo",
    "equipment", "recipe", "recipe_version", "recipe_step", "coffee_preferred_recipe",
    "brew_experiment", "experiment_variant", "brew_session", "brew_review", "brew_correction_grant",
    "visit", "cupping_session", "tasting", "visit_photo",
)
_EXISTING_REPLACE_GUARD = {"coffee_bag", "inventory_event"}

REQUIRED_TRIGGERS: tuple[str, ...] = (
    *(f"trg_{t}_workspace_insert" for t in OWNED_TABLES),
    *(f"trg_{t}_workspace_update" for t in OWNED_TABLES),
    *(f"trg_{t}_no_replace" for t in OWNED_TABLES if t not in _EXISTING_REPLACE_GUARD),
    "trg_workspace_no_delete",
)

REQUIRED_INDEXES: tuple[str, ...] = tuple(f"ix_{t}_workspace_id" for t in OWNED_TABLES)
