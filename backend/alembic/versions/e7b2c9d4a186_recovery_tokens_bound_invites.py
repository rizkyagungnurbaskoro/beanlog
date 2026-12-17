"""operator-issued recovery tokens and e-mail-bound invites (Phase 8A, S-4)

Revision ID: e7b2c9d4a186
Revises: d6a3f8c1e592
Create Date: 2026-12-17 09:00:00

Additive:

* ``recovery_token``: one row per operator-issued password recovery. Only the SHA-256
  digest of the token is stored. A token expires (``expires_at``) and is spent once
  (``used_at``). It belongs to an account; it is not workspace-owned.
* ``registration_invite.email_normalized`` (nullable): the e-mail an invite is bound to.
  NULL keeps the previous meaning (any address) for invites that already exist.

Downgrade drops both (recovery tokens are short-lived by design).
"""
from typing import Sequence, Union

from alembic import op

revision: str = "e7b2c9d4a186"
down_revision: Union[str, None] = "d6a3f8c1e592"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DDL = [
    "ALTER TABLE registration_invite ADD COLUMN email_normalized VARCHAR",
    """
CREATE TABLE recovery_token (
	id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
	user_id INTEGER NOT NULL,
	token_hash VARCHAR(64) NOT NULL,
	created_at DATETIME NOT NULL,
	expires_at DATETIME NOT NULL,
	used_at DATETIME,
	CONSTRAINT ck_recovery_token_token_hash_form CHECK (typeof(token_hash)='text' AND length(token_hash)=64),
	CONSTRAINT fk_recovery_token_user_id_user_account FOREIGN KEY(user_id) REFERENCES user_account (id) ON DELETE RESTRICT,
	CONSTRAINT uq_recovery_token_token_hash UNIQUE (token_hash)
)
""",
    "CREATE INDEX ix_recovery_token_user_id ON recovery_token (user_id)",
]


def upgrade() -> None:
    for statement in DDL:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE recovery_token")
    op.execute("ALTER TABLE registration_invite DROP COLUMN email_normalized")
