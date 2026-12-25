"""Where the bag sits in a photograph. Twin of SQLite ``a3c9e1f47b20``.

The column inherits coffee_photo's table grants and row-level security.

Like every PostgreSQL revision, downgrade is refused: restore a backup instead.
"""

from alembic import op

revision = "b5d2f8a16c43"
down_revision = "d54ac7812e30"
branch_labels = depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE coffee_photo ADD COLUMN outline text")


def downgrade() -> None:
    raise RuntimeError("Restore a backup from before this PostgreSQL revision.")
