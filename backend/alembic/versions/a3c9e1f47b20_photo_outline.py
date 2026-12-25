"""photos: where the bag sits in a photograph

Revision ID: a3c9e1f47b20
Revises: e7b2c9d4a186
Create Date: 2026-12-25 09:00:00

Additive: ``coffee_photo.outline`` (nullable text: JSON of six [x, y] fractions of the
photo's width and height, validated by the API). ``trg_coffee_photo_immutable`` covers
only the file identity columns, so the outline can change while the file cannot.

Downgrade drops the column and with it every saved outline. Photo rows and files stay.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "a3c9e1f47b20"
down_revision: Union[str, None] = "e7b2c9d4a186"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Plain ALTER TABLE: a batch rebuild would drop the table's triggers.
    op.execute("ALTER TABLE coffee_photo ADD COLUMN outline TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE coffee_photo DROP COLUMN outline")
