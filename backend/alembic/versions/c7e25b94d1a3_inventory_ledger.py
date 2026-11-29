"""inventory: coffee bags, append-only weight ledger, idempotency keys

Revision ID: c7e25b94d1a3
Revises: a41d7e9c5b82
Create Date: 2026-11-29 12:00:00

WARNING: downgrading past this revision DESTROYS all inventory data (bags,
events, idempotency keys).

The invariants live in SQLite triggers with stable abort tokens, which Alembic
and create_all do not manage. Any future rebuild of coffee_bag or
inventory_event (batch/"move and copy") must follow SQLite's 12-step procedure:
turn foreign keys OFF outside the transaction, drop and recreate every trigger
below, then run PRAGMA foreign_key_check before re-enabling foreign keys.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c7e25b94d1a3"
down_revision: Union[str, None] = "a41d7e9c5b82"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MAX_WEIGHT_MG = 50_000_000
MAX_PRICE_MINOR = 10**13


def _int_range(col: str, low: int, high: int) -> str:
    return f"{col} IS NULL OR (typeof({col})='integer' AND {col} BETWEEN {low} AND {high})"


def _date_text(col: str) -> str:
    return f"{col} IS NULL OR (typeof({col})='text' AND date({col},'+0 days') IS {col})"


# Same blank-character set as the library revision (see there for the rationale).
_BLANK_CODEPOINTS = (
    9, 10, 11, 12, 13, 32, 133, 160, 5760, *range(8192, 8208),
    8232, 8233, 8239, 8287, 8288, 12288, 65279,
)
_BLANK_CHARS = ",".join(str(c) for c in _BLANK_CODEPOINTS)


def _not_blank(col: str) -> str:
    return f"typeof({col})='text' AND length(trim({col}, char({_BLANK_CHARS})))>0"


_EVENT_TYPE_LIST = (
    "'purchase','consumption','discard','adjustment','correction','cancellation'"
)

TRG_EVENT_NO_UPDATE = "trg_inventory_event_no_update"
TRG_EVENT_NO_DELETE = "trg_inventory_event_no_delete"
TRG_BAG_NO_DELETE = "trg_coffee_bag_no_delete"
TRG_BAG_INSERT = "trg_coffee_bag_insert"
TRG_BAG_OPENED = "trg_coffee_bag_opened_sticky"
TRG_BAG_IMMUTABLE = "trg_coffee_bag_immutable"
TRG_BAG_CLOSE = "trg_coffee_bag_close"
TRG_BAG_CANCELLED_READONLY = "trg_coffee_bag_cancelled_readonly"
TRG_EVENT_INSERT = "trg_inventory_event_insert"

TRIGGERS: dict[str, str] = {
    TRG_EVENT_NO_UPDATE: f"""
CREATE TRIGGER {TRG_EVENT_NO_UPDATE} BEFORE UPDATE ON inventory_event
BEGIN
 SELECT RAISE(ABORT, 'inventory_event_immutable');
END""",
    TRG_EVENT_NO_DELETE: f"""
CREATE TRIGGER {TRG_EVENT_NO_DELETE} BEFORE DELETE ON inventory_event
BEGIN
 SELECT RAISE(ABORT, 'inventory_event_immutable');
END""",
    TRG_BAG_INSERT: f"""
CREATE TRIGGER {TRG_BAG_INSERT} BEFORE INSERT ON coffee_bag
BEGIN
 SELECT RAISE(ABORT, 'coffee_bag_immutable')
  WHERE EXISTS (SELECT 1 FROM coffee_bag WHERE id=NEW.id);
END""",
    TRG_BAG_OPENED: f"""
CREATE TRIGGER {TRG_BAG_OPENED} BEFORE UPDATE OF opened_on ON coffee_bag
WHEN OLD.opened_on IS NOT NULL AND NEW.opened_on IS NULL
BEGIN
 SELECT RAISE(ABORT, 'coffee_bag_opened_irreversible');
END""",
    TRG_BAG_NO_DELETE: f"""
CREATE TRIGGER {TRG_BAG_NO_DELETE} BEFORE DELETE ON coffee_bag
BEGIN
 SELECT RAISE(ABORT, 'coffee_bag_undeletable');
END""",
    TRG_BAG_IMMUTABLE: f"""
CREATE TRIGGER {TRG_BAG_IMMUTABLE} BEFORE UPDATE OF coffee_id, purchased_weight_mg ON coffee_bag
WHEN NEW.coffee_id IS NOT OLD.coffee_id OR NEW.purchased_weight_mg IS NOT OLD.purchased_weight_mg
BEGIN
 SELECT RAISE(ABORT, 'coffee_bag_immutable');
END""",
    # A cancelled bag is frozen entirely (also updated_at, notes, opened_on, ...).
    TRG_BAG_CANCELLED_READONLY: f"""
CREATE TRIGGER {TRG_BAG_CANCELLED_READONLY} BEFORE UPDATE ON coffee_bag
WHEN OLD.cancelled_at IS NOT NULL
BEGIN
 SELECT RAISE(ABORT, 'coffee_bag_cancelled_readonly');
END""",
    # Setting finished_at back to NULL (reopening a finished bag) is allowed.
    TRG_BAG_CLOSE: f"""
CREATE TRIGGER {TRG_BAG_CLOSE} BEFORE UPDATE OF finished_at, cancelled_at ON coffee_bag
BEGIN
 SELECT RAISE(ABORT, 'coffee_bag_cancel_irreversible')
  WHERE OLD.cancelled_at IS NOT NULL AND NEW.cancelled_at IS NOT OLD.cancelled_at;
 SELECT RAISE(ABORT, 'coffee_bag_close_requires_zero')
  WHERE ((OLD.finished_at IS NULL AND NEW.finished_at IS NOT NULL)
      OR (OLD.cancelled_at IS NULL AND NEW.cancelled_at IS NOT NULL))
    AND (SELECT coalesce(sum(delta_mg),0) FROM inventory_event WHERE bag_id=NEW.id) <> 0;
 SELECT RAISE(ABORT, 'coffee_bag_cancel_requires_event')
  WHERE OLD.cancelled_at IS NULL AND NEW.cancelled_at IS NOT NULL
    AND NOT EXISTS (SELECT 1 FROM inventory_event WHERE bag_id=NEW.id AND event_type='cancellation');
 SELECT RAISE(ABORT, 'coffee_bag_finish_cancelled')
  WHERE OLD.finished_at IS NULL AND NEW.finished_at IS NOT NULL
    AND EXISTS (SELECT 1 FROM inventory_event WHERE bag_id=NEW.id AND event_type='cancellation');
END""",
    TRG_EVENT_INSERT: f"""
CREATE TRIGGER {TRG_EVENT_INSERT} BEFORE INSERT ON inventory_event
BEGIN
 SELECT RAISE(ABORT, 'inventory_event_immutable')
  WHERE EXISTS (SELECT 1 FROM inventory_event WHERE id=NEW.id);
 SELECT RAISE(ABORT, 'inventory_bag_missing')
  WHERE NOT EXISTS (SELECT 1 FROM coffee_bag WHERE id=NEW.bag_id);
 SELECT RAISE(ABORT, 'inventory_bag_closed')
  FROM coffee_bag b
  WHERE b.id=NEW.bag_id AND (b.finished_at IS NOT NULL OR b.cancelled_at IS NOT NULL);
 SELECT RAISE(ABORT, 'inventory_bag_cancelled')
  WHERE EXISTS (SELECT 1 FROM inventory_event WHERE bag_id=NEW.bag_id AND event_type='cancellation');
 SELECT RAISE(ABORT, 'inventory_purchase_invalid')
  WHERE NEW.event_type='purchase' AND (
   EXISTS (SELECT 1 FROM inventory_event WHERE bag_id=NEW.bag_id)
   OR NEW.delta_mg IS NOT (SELECT purchased_weight_mg FROM coffee_bag WHERE id=NEW.bag_id));
 SELECT RAISE(ABORT, 'inventory_purchase_missing')
  WHERE NEW.event_type<>'purchase'
   AND NOT EXISTS (SELECT 1 FROM inventory_event WHERE bag_id=NEW.bag_id AND event_type='purchase');
 SELECT RAISE(ABORT, 'inventory_cancellation_invalid')
  WHERE NEW.event_type='cancellation' AND (
   (SELECT count(*) FROM inventory_event WHERE bag_id=NEW.bag_id) <> 1
   OR NEW.delta_mg IS NOT -(SELECT purchased_weight_mg FROM coffee_bag WHERE id=NEW.bag_id)
   OR (SELECT opened_on FROM coffee_bag WHERE id=NEW.bag_id) IS NOT NULL);
 SELECT RAISE(ABORT, 'inventory_correction_invalid')
  WHERE NEW.event_type='correction' AND NOT EXISTS (
   SELECT 1 FROM inventory_event t
   WHERE t.id=NEW.corrects_event_id AND t.bag_id=NEW.bag_id
     AND t.event_type IN ('consumption','discard','adjustment'));
 SELECT RAISE(ABORT, 'inventory_correction_bounds')
  FROM inventory_event t
  WHERE NEW.event_type='correction' AND t.id=NEW.corrects_event_id
    AND (
     (t.delta_mg + NEW.delta_mg
       + (SELECT coalesce(sum(delta_mg),0) FROM inventory_event WHERE corrects_event_id=t.id)) * t.delta_mg < 0
     OR abs(t.delta_mg + NEW.delta_mg
       + (SELECT coalesce(sum(delta_mg),0) FROM inventory_event WHERE corrects_event_id=t.id)) > {MAX_WEIGHT_MG});
 SELECT RAISE(ABORT, 'inventory_negative_balance')
  WHERE (SELECT coalesce(sum(delta_mg),0) FROM inventory_event WHERE bag_id=NEW.bag_id) + NEW.delta_mg < 0;
 SELECT RAISE(ABORT, 'inventory_balance_overflow')
  WHERE (SELECT coalesce(sum(delta_mg),0) FROM inventory_event WHERE bag_id=NEW.bag_id) + NEW.delta_mg > {MAX_WEIGHT_MG};
END""",
}


def upgrade() -> None:
    op.create_table(
        "coffee_bag",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("coffee_id", sa.Integer(), nullable=False),
        sa.Column("purchased_weight_mg", sa.Integer(), nullable=False),
        sa.Column("purchased_on", sa.Date(), nullable=True),
        sa.Column("roast_date", sa.Date(), nullable=True),
        sa.Column("opened_on", sa.Date(), nullable=True),
        sa.Column("rest_days", sa.Integer(), nullable=True),
        sa.Column("price_minor", sa.Integer(), nullable=True),
        sa.Column("currency", sa.String(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            f"typeof(purchased_weight_mg)='integer' "
            f"AND purchased_weight_mg BETWEEN 1 AND {MAX_WEIGHT_MG}",
            name=op.f("ck_coffee_bag_purchased_weight_mg_range"),
        ),
        sa.CheckConstraint(
            _date_text("purchased_on"), name=op.f("ck_coffee_bag_purchased_on_date")
        ),
        sa.CheckConstraint(_date_text("roast_date"), name=op.f("ck_coffee_bag_roast_date_date")),
        sa.CheckConstraint(_date_text("opened_on"), name=op.f("ck_coffee_bag_opened_on_date")),
        sa.CheckConstraint(
            _int_range("rest_days", 0, 365), name=op.f("ck_coffee_bag_rest_days_range")
        ),
        sa.CheckConstraint(
            _int_range("price_minor", 0, MAX_PRICE_MINOR),
            name=op.f("ck_coffee_bag_price_minor_range"),
        ),
        sa.CheckConstraint(
            "currency IS NULL OR (typeof(currency)='text' AND length(currency)=3 "
            "AND currency GLOB '[A-Z][A-Z][A-Z]')",
            name=op.f("ck_coffee_bag_currency_format"),
        ),
        sa.CheckConstraint(
            "(price_minor IS NULL) = (currency IS NULL)",
            name=op.f("ck_coffee_bag_price_currency_pair"),
        ),
        sa.CheckConstraint(
            f"notes IS NULL OR ({_not_blank('notes')})",
            name=op.f("ck_coffee_bag_notes_not_blank"),
        ),
        sa.CheckConstraint(
            "opened_on IS NULL OR roast_date IS NULL OR opened_on >= roast_date",
            name=op.f("ck_coffee_bag_opened_after_roast"),
        ),
        sa.CheckConstraint(
            "finished_at IS NULL OR cancelled_at IS NULL",
            name=op.f("ck_coffee_bag_not_finished_and_cancelled"),
        ),
        sa.ForeignKeyConstraint(
            ["coffee_id"],
            ["coffee.id"],
            name=op.f("fk_coffee_bag_coffee_id_coffee"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coffee_bag")),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_coffee_bag_coffee_id"), "coffee_bag", ["coffee_id"], unique=False)

    op.create_table(
        "inventory_event",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("bag_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("delta_mg", sa.Integer(), nullable=False),
        sa.Column("corrects_event_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            f"event_type IN ({_EVENT_TYPE_LIST})",
            name=op.f("ck_inventory_event_event_type_values"),
        ),
        sa.CheckConstraint(
            f"typeof(delta_mg)='integer' AND ABS(delta_mg)<={MAX_WEIGHT_MG} AND delta_mg<>0",
            name=op.f("ck_inventory_event_delta_mg_range"),
        ),
        sa.CheckConstraint(
            "CASE event_type WHEN 'purchase' THEN delta_mg>0 "
            "WHEN 'consumption' THEN delta_mg<0 "
            "WHEN 'discard' THEN delta_mg<0 "
            "WHEN 'cancellation' THEN delta_mg<0 "
            "ELSE 1 END",
            name=op.f("ck_inventory_event_delta_mg_sign"),
        ),
        sa.CheckConstraint(
            "(event_type='correction') = (corrects_event_id IS NOT NULL)",
            name=op.f("ck_inventory_event_correction_link"),
        ),
        sa.CheckConstraint(
            f"event_type NOT IN ('adjustment','correction') OR ({_not_blank('reason')})",
            name=op.f("ck_inventory_event_reason_required"),
        ),
        sa.CheckConstraint(
            "reason IS NULL OR typeof(reason)='text'",
            name=op.f("ck_inventory_event_reason_text"),
        ),
        sa.ForeignKeyConstraint(
            ["bag_id"],
            ["coffee_bag.id"],
            name=op.f("fk_inventory_event_bag_id_coffee_bag"),
            ondelete="RESTRICT",
        ),
        # Self-FK: default NO ACTION on purpose.
        sa.ForeignKeyConstraint(
            ["corrects_event_id"],
            ["inventory_event.id"],
            name=op.f("fk_inventory_event_corrects_event_id_inventory_event"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_event")),
        sqlite_autoincrement=True,
    )
    op.create_index(
        op.f("ix_inventory_event_bag_id"), "inventory_event", ["bag_id"], unique=False
    )
    op.create_index(
        "uq_inventory_event_one_purchase",
        "inventory_event",
        ["bag_id"],
        unique=True,
        sqlite_where=sa.text("event_type = 'purchase'"),
    )
    op.create_index(
        "ix_inventory_event_corrects_event_id",
        "inventory_event",
        ["corrects_event_id"],
        unique=False,
        sqlite_where=sa.text("corrects_event_id IS NOT NULL"),
    )

    op.create_table(
        "idempotency_key",
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("operation", sa.String(), nullable=False),
        sa.Column("request_hash", sa.String(), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=False),
        sa.Column("response_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "typeof(key)='text' AND length(key) BETWEEN 8 AND 64 "
            "AND key NOT GLOB '*[^A-Za-z0-9_-]*'",
            name=op.f("ck_idempotency_key_key_format"),
        ),
        sa.CheckConstraint(
            "typeof(request_hash)='text' AND length(request_hash)=64",
            name=op.f("ck_idempotency_key_request_hash_length"),
        ),
        sa.CheckConstraint(
            "typeof(status_code)='integer' AND status_code BETWEEN 200 AND 299",
            name=op.f("ck_idempotency_key_status_code_range"),
        ),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_idempotency_key")),
    )

    for sql in TRIGGERS.values():
        op.execute(sql)


def downgrade() -> None:
    # DESTROYS all inventory data.
    for name in TRIGGERS:
        op.execute(f"DROP TRIGGER IF EXISTS {name}")
    op.drop_table("idempotency_key")
    op.drop_index("ix_inventory_event_corrects_event_id", table_name="inventory_event")
    op.drop_index("uq_inventory_event_one_purchase", table_name="inventory_event")
    op.drop_index(op.f("ix_inventory_event_bag_id"), table_name="inventory_event")
    op.drop_table("inventory_event")
    op.drop_index(op.f("ix_coffee_bag_coffee_id"), table_name="coffee_bag")
    op.drop_table("coffee_bag")
