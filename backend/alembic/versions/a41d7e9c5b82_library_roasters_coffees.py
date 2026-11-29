"""library: roasters, coffees, tasting notes

Revision ID: a41d7e9c5b82
Revises: 3f9c2a7b1d40
Create Date: 2026-11-29 00:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a41d7e9c5b82"
down_revision: Union[str, None] = "3f9c2a7b1d40"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _int_range(col: str, low: int, high: int) -> str:
    return f"{col} IS NULL OR (typeof({col})='integer' AND {col} BETWEEN {low} AND {high})"


def _flag(col: str) -> str:
    return f"typeof({col})='integer' AND {col} IN (0,1)"


# Code points trimmed by the not-blank CHECK (SQLite trim() alone strips only spaces):
# ASCII whitespace, NEL, NBSP, Ogham space mark, U+2000-U+200F (spaces, zero-width
# characters, direction marks), line/paragraph separators, narrow NBSP, medium
# mathematical space, word joiner, ideographic space, BOM. The API rejects more
# (any text made only of control/format/separator characters); this is a backstop.
_BLANK_CODEPOINTS = (
    9, 10, 11, 12, 13, 32, 133, 160, 5760, *range(8192, 8208),
    8232, 8233, 8239, 8287, 8288, 12288, 65279,
)
_BLANK_CHARS = ",".join(str(c) for c in _BLANK_CODEPOINTS)


def _not_blank(col: str) -> str:
    return f"typeof({col})='text' AND length(trim({col}, char({_BLANK_CHARS})))>0"


def upgrade() -> None:
    op.create_table(
        "roaster",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("country", sa.String(), nullable=True),
        sa.Column("city", sa.String(), nullable=True),
        sa.Column("website", sa.String(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_favorite", sa.Boolean(), nullable=False),
        sa.Column("archived_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(_not_blank("name"), name=op.f("ck_roaster_name_not_blank")),
        sa.CheckConstraint(_flag("is_favorite"), name=op.f("ck_roaster_is_favorite_flag")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_roaster")),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "coffee",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("roaster_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("country", sa.String(), nullable=True),
        sa.Column("region", sa.String(), nullable=True),
        sa.Column("farm", sa.String(), nullable=True),
        sa.Column("producer", sa.String(), nullable=True),
        sa.Column("cooperative", sa.String(), nullable=True),
        sa.Column("lot", sa.String(), nullable=True),
        sa.Column("variety", sa.String(), nullable=True),
        sa.Column("process", sa.String(), nullable=True),
        sa.Column("process_detail", sa.String(), nullable=True),
        sa.Column("altitude_min_m", sa.Integer(), nullable=True),
        sa.Column("altitude_max_m", sa.Integer(), nullable=True),
        sa.Column("harvest_year", sa.Integer(), nullable=True),
        sa.Column("harvest_note", sa.String(), nullable=True),
        sa.Column("roast_level", sa.String(), nullable=True),
        sa.Column("is_blend", sa.Boolean(), nullable=False),
        sa.Column("blend_description", sa.Text(), nullable=True),
        sa.Column("roaster_description", sa.Text(), nullable=True),
        sa.Column("personal_notes", sa.Text(), nullable=True),
        sa.Column("default_rest_days", sa.Integer(), nullable=True),
        sa.Column("enjoyment_rating", sa.Integer(), nullable=True),
        sa.Column("repurchase", sa.String(), nullable=True),
        sa.Column("is_favorite", sa.Boolean(), nullable=False),
        sa.Column("wishlisted_at", sa.DateTime(), nullable=True),
        sa.Column("wishlist_note", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(_not_blank("name"), name=op.f("ck_coffee_name_not_blank")),
        sa.CheckConstraint(
            _int_range("enjoyment_rating", 1, 10), name=op.f("ck_coffee_enjoyment_rating_range")
        ),
        sa.CheckConstraint(
            "repurchase IS NULL OR (typeof(repurchase)='text' "
            "AND repurchase IN ('yes','maybe','no'))",
            name=op.f("ck_coffee_repurchase_values"),
        ),
        sa.CheckConstraint(
            _int_range("altitude_min_m", 0, 9000), name=op.f("ck_coffee_altitude_min_m_range")
        ),
        sa.CheckConstraint(
            _int_range("altitude_max_m", 0, 9000), name=op.f("ck_coffee_altitude_max_m_range")
        ),
        sa.CheckConstraint(
            "altitude_min_m IS NULL OR altitude_max_m IS NULL OR altitude_min_m <= altitude_max_m",
            name=op.f("ck_coffee_altitude_order"),
        ),
        sa.CheckConstraint(
            _int_range("harvest_year", 1900, 2100), name=op.f("ck_coffee_harvest_year_range")
        ),
        sa.CheckConstraint(
            _int_range("default_rest_days", 0, 365), name=op.f("ck_coffee_default_rest_days_range")
        ),
        sa.CheckConstraint(_flag("is_favorite"), name=op.f("ck_coffee_is_favorite_flag")),
        sa.CheckConstraint(_flag("is_blend"), name=op.f("ck_coffee_is_blend_flag")),
        sa.CheckConstraint(
            "wishlist_note IS NULL OR wishlisted_at IS NOT NULL",
            name=op.f("ck_coffee_wishlist_note_requires_wishlist"),
        ),
        sa.ForeignKeyConstraint(
            ["roaster_id"],
            ["roaster.id"],
            name=op.f("fk_coffee_roaster_id_roaster"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coffee")),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_coffee_roaster_id"), "coffee", ["roaster_id"], unique=False)
    op.create_table(
        "coffee_tasting_note",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("coffee_id", sa.Integer(), nullable=False),
        sa.Column("note", sa.String(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.CheckConstraint(_not_blank("note"), name=op.f("ck_coffee_tasting_note_note_not_blank")),
        sa.CheckConstraint(
            "typeof(position)='integer' AND position >= 0",
            name=op.f("ck_coffee_tasting_note_position_range"),
        ),
        sa.ForeignKeyConstraint(
            ["coffee_id"],
            ["coffee.id"],
            name=op.f("fk_coffee_tasting_note_coffee_id_coffee"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coffee_tasting_note")),
        sa.UniqueConstraint(
            "coffee_id", "position", name=op.f("uq_coffee_tasting_note_coffee_id_position")
        ),
        sqlite_autoincrement=True,
    )


def downgrade() -> None:
    op.drop_table("coffee_tasting_note")
    op.drop_index(op.f("ix_coffee_roaster_id"), table_name="coffee")
    op.drop_table("coffee")
    op.drop_table("roaster")
