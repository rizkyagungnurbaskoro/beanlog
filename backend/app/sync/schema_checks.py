"""Names the sync migration (c4f1a2b9d3e7 / PostgreSQL 8c2d5e7f1a30) must create; tests
assert them against the migrated schema and the production preflight refuses to start
without them. Missing capture triggers would silently drop changes from the feed."""

NEW_TABLES: tuple[str, ...] = (
    "sync_workspace_state", "sync_change", "sync_device", "sync_operation", "import_batch",
    "import_source_record", "brew_observation", "brew_template_run", "recipe_favorite",
)

# SQLite insert guards on new tables (public id format + same-workspace references).
# PostgreSQL replaces them with composite foreign keys and native uuid columns.
ISOLATION_INSERT: tuple[str, ...] = tuple(
    f"trg_{t}_workspace_insert"
    for t in ("sync_operation", "import_batch", "import_source_record", "brew_observation",
              "brew_template_run", "recipe_favorite")
)
ISOLATION_UPDATE: tuple[str, ...] = tuple(
    f"trg_{t}_workspace_update"
    for t in ("sync_device", "sync_operation", "import_batch", "import_source_record",
              "brew_observation", "brew_template_run", "recipe_favorite")
)
INTEGRITY: tuple[str, ...] = (
    "trg_brew_observation_immutable",
    "trg_brew_observation_undeletable",
    "trg_brew_observation_resolution",
    "trg_brew_template_run_immutable",
    "trg_sync_operation_immutable",
    "trg_sync_operation_undeletable",
    "trg_import_source_record_immutable",
    "trg_import_batch_immutable",
)
_SELF = {
    "roaster": ("insert", "update", "delete"), "coffee": ("insert", "update", "delete"),
    "coffee_bag": ("insert", "update", "delete"), "equipment": ("insert", "update", "delete"),
    "recipe": ("insert", "update", "delete"), "recipe_version": ("insert", "delete"),
    "brew_session": ("insert", "update", "delete"), "brew_observation": ("insert", "update"),
    "recipe_favorite": ("insert", "delete"),
}
_CHILD = {
    "coffee_tasting_note": ("insert", "update", "delete"),
    "coffee_preferred_recipe": ("insert", "update", "delete"),
    "coffee_photo": ("insert", "update", "delete"),
    "inventory_event": ("insert",), "recipe_step": ("insert",),
    "brew_review": ("insert", "update", "delete"),
}
CAPTURE: tuple[str, ...] = (
    *(f"trg_{t}_sync_{e}" for t, evs in {**_SELF, **_CHILD}.items() for e in evs),
    "trg_brew_template_run_sync_insert_session",
    "trg_brew_template_run_sync_insert_observation",
)
REQUIRED_TRIGGERS: tuple[str, ...] = (*ISOLATION_INSERT, *ISOLATION_UPDATE, *INTEGRITY, *CAPTURE)
