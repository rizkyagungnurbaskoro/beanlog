"""Names the photo migration must create; tests assert them against the migrated schema."""

REQUIRED_TRIGGERS: tuple[str, ...] = (
    "trg_coffee_photo_limit",
    "trg_coffee_photo_bag_insert",
    "trg_coffee_photo_bag_update",
    "trg_coffee_photo_immutable",
)

REQUIRED_INDEXES: tuple[str, ...] = (
    "ix_coffee_photo_coffee_id",
    "ix_coffee_photo_bag_id",
    "uq_coffee_photo_one_primary",
)
