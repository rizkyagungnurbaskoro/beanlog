"""Names the inventory migration must create; tests assert them against the
migrated schema. Triggers are not part of ORM metadata, so create_all skips them."""

REQUIRED_TRIGGERS: tuple[str, ...] = (
    "trg_inventory_event_no_update",
    "trg_inventory_event_no_delete",
    "trg_coffee_bag_insert",
    "trg_coffee_bag_opened_sticky",
    "trg_coffee_bag_no_delete",
    "trg_coffee_bag_immutable",
    "trg_coffee_bag_cancelled_readonly",
    "trg_coffee_bag_close",
    "trg_inventory_event_insert",
)

REQUIRED_INDEXES: tuple[str, ...] = (
    "ix_coffee_bag_coffee_id",
    "ix_inventory_event_bag_id",
    "uq_inventory_event_one_purchase",
    "ix_inventory_event_corrects_event_id",
)
