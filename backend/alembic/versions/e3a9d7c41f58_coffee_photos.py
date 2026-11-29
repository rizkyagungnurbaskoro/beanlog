"""photos: coffee_photo metadata for locally stored images

Revision ID: e3a9d7c41f58
Revises: c7e25b94d1a3
Create Date: 2026-11-29 18:00:00

Purely additive: no existing table, trigger or index is touched.

WARNING: downgrading past this revision DESTROYS all photo metadata. The image
files under <BEANLOG_DATA_DIR>/photos are NOT removed by the migration; after a
downgrade they are orphans (see `python -m app.photos.maintenance`).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e3a9d7c41f58"
down_revision: Union[str, None] = "c7e25b94d1a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_PHOTOS = 10
MAX_DIMENSION = 20_000

# Same blank-character set as the library revision (see there for the rationale).
_BLANK_CODEPOINTS = (
    9, 10, 11, 12, 13, 32, 133, 160, 5760, *range(8192, 8208),
    8232, 8233, 8239, 8287, 8288, 12288, 65279,
)
_BLANK_CHARS = ",".join(str(c) for c in _BLANK_CODEPOINTS)


def _not_blank(col: str) -> str:
    return f"typeof({col})='text' AND length(trim({col}, char({_BLANK_CHARS})))>0"


TRIGGERS = {
    "trg_coffee_photo_limit": f"""
CREATE TRIGGER trg_coffee_photo_limit BEFORE INSERT ON coffee_photo
WHEN (SELECT count(*) FROM coffee_photo WHERE coffee_id=NEW.coffee_id) >= {MAX_PHOTOS}
BEGIN
 SELECT RAISE(ABORT, 'coffee_photo_limit');
END""",
    "trg_coffee_photo_bag_insert": """
CREATE TRIGGER trg_coffee_photo_bag_insert BEFORE INSERT ON coffee_photo
WHEN NEW.bag_id IS NOT NULL AND NOT EXISTS
 (SELECT 1 FROM coffee_bag WHERE id=NEW.bag_id AND coffee_id=NEW.coffee_id)
BEGIN
 SELECT RAISE(ABORT, 'coffee_photo_bag_mismatch');
END""",
    "trg_coffee_photo_bag_update": """
CREATE TRIGGER trg_coffee_photo_bag_update BEFORE UPDATE OF bag_id ON coffee_photo
WHEN NEW.bag_id IS NOT NULL AND NOT EXISTS
 (SELECT 1 FROM coffee_bag WHERE id=NEW.bag_id AND coffee_id=NEW.coffee_id)
BEGIN
 SELECT RAISE(ABORT, 'coffee_photo_bag_mismatch');
END""",
    "trg_coffee_photo_immutable": """
CREATE TRIGGER trg_coffee_photo_immutable
BEFORE UPDATE OF coffee_id, storage_key, content_type, byte_size, width, height, sha256
ON coffee_photo
WHEN NEW.coffee_id IS NOT OLD.coffee_id OR NEW.storage_key IS NOT OLD.storage_key
 OR NEW.content_type IS NOT OLD.content_type OR NEW.byte_size IS NOT OLD.byte_size
 OR NEW.width IS NOT OLD.width OR NEW.height IS NOT OLD.height
 OR NEW.sha256 IS NOT OLD.sha256
BEGIN
 SELECT RAISE(ABORT, 'coffee_photo_immutable');
END""",
}


def upgrade() -> None:
    key_glob = "[0-9a-f]" * 32 + ".*"
    op.create_table(
        "coffee_photo",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("coffee_id", sa.Integer(), nullable=False),
        sa.Column("bag_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("caption", sa.String(), nullable=True),
        sa.Column("storage_key", sa.String(), nullable=False),
        sa.Column("content_type", sa.String(), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("original_filename", sa.String(), nullable=True),
        sa.Column("is_primary", sa.Boolean(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("kind IN ('package','label','other')", name=op.f("ck_coffee_photo_kind_values")),
        sa.CheckConstraint(
            "content_type IN ('image/jpeg','image/png','image/webp')",
            name=op.f("ck_coffee_photo_content_type_values"),
        ),
        sa.CheckConstraint(
            f"typeof(storage_key)='text' AND storage_key GLOB '{key_glob}' "
            "AND substr(storage_key, 34) IN ('jpg','png','webp')",
            name=op.f("ck_coffee_photo_storage_key_format"),
        ),
        sa.CheckConstraint(
            f"typeof(byte_size)='integer' AND byte_size BETWEEN 1 AND {MAX_PHOTO_BYTES}",
            name=op.f("ck_coffee_photo_byte_size_range"),
        ),
        sa.CheckConstraint(
            f"typeof(width)='integer' AND width BETWEEN 1 AND {MAX_DIMENSION} "
            f"AND typeof(height)='integer' AND height BETWEEN 1 AND {MAX_DIMENSION}",
            name=op.f("ck_coffee_photo_dimensions_range"),
        ),
        sa.CheckConstraint(
            "typeof(sha256)='text' AND length(sha256)=64 AND sha256 NOT GLOB '*[^0-9a-f]*'",
            name=op.f("ck_coffee_photo_sha256_format"),
        ),
        sa.CheckConstraint(
            "typeof(is_primary)='integer' AND is_primary IN (0,1)",
            name=op.f("ck_coffee_photo_is_primary_flag"),
        ),
        sa.CheckConstraint(
            "typeof(position)='integer' AND position >= 0", name=op.f("ck_coffee_photo_position_range")
        ),
        sa.CheckConstraint(
            f"caption IS NULL OR ({_not_blank('caption')})", name=op.f("ck_coffee_photo_caption_not_blank")
        ),
        sa.CheckConstraint(
            f"original_filename IS NULL OR ({_not_blank('original_filename')})",
            name=op.f("ck_coffee_photo_original_filename_not_blank"),
        ),
        sa.ForeignKeyConstraint(
            ["coffee_id"], ["coffee.id"], name=op.f("fk_coffee_photo_coffee_id_coffee"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["bag_id"], ["coffee_bag.id"], name=op.f("fk_coffee_photo_bag_id_coffee_bag"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coffee_photo")),
        sa.UniqueConstraint("storage_key", name="uq_coffee_photo_storage_key"),
        sa.UniqueConstraint("coffee_id", "sha256", name="uq_coffee_photo_coffee_sha256"),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_coffee_photo_coffee_id"), "coffee_photo", ["coffee_id"])
    op.create_index(op.f("ix_coffee_photo_bag_id"), "coffee_photo", ["bag_id"])
    op.create_index(
        "uq_coffee_photo_one_primary",
        "coffee_photo",
        ["coffee_id"],
        unique=True,
        sqlite_where=sa.text("is_primary = 1"),
    )
    for sql in TRIGGERS.values():
        op.execute(sql)


def downgrade() -> None:
    # DESTROYS all photo metadata; files on disk become orphans.
    for name in TRIGGERS:
        op.execute(f"DROP TRIGGER IF EXISTS {name}")
    op.drop_index("uq_coffee_photo_one_primary", table_name="coffee_photo")
    op.drop_index(op.f("ix_coffee_photo_bag_id"), table_name="coffee_photo")
    op.drop_index(op.f("ix_coffee_photo_coffee_id"), table_name="coffee_photo")
    op.drop_table("coffee_photo")
