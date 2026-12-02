"""brewing: refuse corrections of brew-owned consumption events outside the brew service

Revision ID: d5c1e8f3a274
Revises: b7d4e2a9c613
Create Date: 2026-12-02 18:00:00

Closes the gap recorded in ADR-7: the dose/ledger triggers fired only on writes to
``brew_session``, so a correction inserted straight into ``inventory_event`` could
desynchronise a completed brew. Now such a correction needs a single-use row in
``brew_correction_grant`` (written by the brew service in the same transaction);
without one, the insert aborts with ``brew_owned_event_correction``.

Purely additive: one new table and three triggers. No existing table, trigger or
index is touched; no table is rebuilt. Downgrade drops them again (no data loss:
grants never outlive a transaction).
"""
from typing import Sequence, Union

from alembic import op

revision: str = "d5c1e8f3a274"
down_revision: Union[str, None] = "b7d4e2a9c613"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = """CREATE TABLE brew_correction_grant (
\tevent_id INTEGER NOT NULL,
\tCONSTRAINT pk_brew_correction_grant PRIMARY KEY (event_id),
\tCONSTRAINT fk_brew_correction_grant_event_id_inventory_event FOREIGN KEY(event_id) REFERENCES inventory_event (id)
)"""

_BREW_OWNED = "EXISTS (SELECT 1 FROM brew_session WHERE consumption_event_id=NEW.corrects_event_id)"

TRIGGERS = {
    # A correction of a brew-owned event is accepted only with a grant.
    "trg_inventory_event_brew_correction": (
        "CREATE TRIGGER trg_inventory_event_brew_correction BEFORE INSERT ON inventory_event\n"
        f"WHEN NEW.corrects_event_id IS NOT NULL AND {_BREW_OWNED}\n"
        " AND NOT EXISTS (SELECT 1 FROM brew_correction_grant WHERE event_id=NEW.corrects_event_id)\n"
        "BEGIN\n SELECT RAISE(ABORT, 'brew_owned_event_correction');\nEND"
    ),
    # Grants are single use: the correction consumes it.
    "trg_inventory_event_brew_grant_used": (
        "CREATE TRIGGER trg_inventory_event_brew_grant_used AFTER INSERT ON inventory_event\n"
        "WHEN NEW.corrects_event_id IS NOT NULL\n"
        "BEGIN\n DELETE FROM brew_correction_grant WHERE event_id=NEW.corrects_event_id;\nEND"
    ),
    # A grant can only name the consumption event of a completed brew.
    "trg_brew_correction_grant_insert": (
        "CREATE TRIGGER trg_brew_correction_grant_insert BEFORE INSERT ON brew_correction_grant\n"
        "WHEN NOT EXISTS (SELECT 1 FROM brew_session WHERE consumption_event_id=NEW.event_id"
        " AND status='completed')\n"
        "BEGIN\n SELECT RAISE(ABORT, 'brew_correction_grant_invalid');\nEND"
    ),
}


def upgrade() -> None:
    op.execute(TABLE)
    for sql in TRIGGERS.values():
        op.execute(sql)


def downgrade() -> None:
    for name in TRIGGERS:
        op.execute(f"DROP TRIGGER IF EXISTS {name}")
    op.execute("DROP TABLE brew_correction_grant")
