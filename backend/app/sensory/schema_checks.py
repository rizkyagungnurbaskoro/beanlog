"""Names the sensory migration must create; tests assert them against the migrated schema."""

REQUIRED_TRIGGERS: tuple[str, ...] = (
    "trg_tasting_sample_insert",
    "trg_tasting_sample_delete",
    "trg_tasting_sample_session_fixed",
    "trg_tasting_sample_identity_fixed",
    "trg_cupping_session_completed_fixed",
    "trg_cupping_session_undeletable",
    "trg_visit_photo_limit",
    "trg_visit_photo_immutable",
)
REQUIRED_INDEXES: tuple[str, ...] = ("uq_tasting_one_preferred_sample", "ix_tasting_tasted_at", "ix_visit_visited_on")
