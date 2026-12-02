"""Names the brewing migration must create; tests assert them against the migrated schema."""

REQUIRED_TRIGGERS: tuple[str, ...] = (
    "trg_recipe_version_immutable",
    "trg_recipe_step_immutable",
    "trg_coffee_preferred_recipe_insert",
    "trg_coffee_preferred_recipe_update",
    "trg_brew_session_bag_insert",
    "trg_brew_session_bag_update",
    "trg_brew_session_arm_insert",
    "trg_brew_session_arm_update",
    "trg_brew_session_locked",
    "trg_brew_session_status",
    "trg_brew_session_event_insert",
    "trg_brew_session_event_update",
    "trg_brew_session_ledger_insert",
    "trg_brew_session_ledger_update",
    "trg_brew_session_undeletable",
    "trg_brew_review_completed",
    # d5c1e8f3a274: brew-owned corrections need a single-use grant
    "trg_inventory_event_brew_correction",
    "trg_inventory_event_brew_grant_used",
    "trg_brew_correction_grant_insert",
)
