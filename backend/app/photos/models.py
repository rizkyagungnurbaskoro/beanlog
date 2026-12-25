"""CoffeePhoto table.

Files live beneath ``<BEANLOG_DATA_DIR>/photos`` under a generated storage key;
the database never stores a user-supplied path. Triggers (Alembic revision only)
enforce the per-coffee limit, bag ownership and immutable file identity.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.clock import utcnow
from app.core.validation import flag, not_blank
from app.db.base import Base
from app.db.ownership import HasPublicId, WorkspaceOwned
from app.db.types import IdInteger, UTCDateTime

MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_PHOTOS_PER_COFFEE = 10
PHOTO_KINDS = ("package", "label", "other")
CONTENT_TYPES = ("image/jpeg", "image/png", "image/webp")
MAX_DIMENSION = 20_000

_KIND_LIST = ",".join(f"'{k}'" for k in PHOTO_KINDS)
_TYPE_LIST = ",".join(f"'{t}'" for t in CONTENT_TYPES)
# 32 lowercase hex characters + one of three extensions.
STORAGE_KEY_GLOB = "[0-9a-f]" * 32 + ".*"


class CoffeePhoto(WorkspaceOwned, HasPublicId, Base):
    __tablename__ = "coffee_photo"
    __table_args__ = (
        CheckConstraint(f"kind IN ({_KIND_LIST})", name="kind_values"),
        CheckConstraint(f"content_type IN ({_TYPE_LIST})", name="content_type_values"),
        CheckConstraint(
            f"typeof(storage_key)='text' AND storage_key GLOB '{STORAGE_KEY_GLOB}' "
            "AND substr(storage_key, 34) IN ('jpg','png','webp')",
            name="storage_key_format",
        ),
        CheckConstraint(
            f"typeof(byte_size)='integer' AND byte_size BETWEEN 1 AND {MAX_PHOTO_BYTES}",
            name="byte_size_range",
        ),
        CheckConstraint(
            f"typeof(width)='integer' AND width BETWEEN 1 AND {MAX_DIMENSION} "
            f"AND typeof(height)='integer' AND height BETWEEN 1 AND {MAX_DIMENSION}",
            name="dimensions_range",
        ),
        CheckConstraint(
            "typeof(sha256)='text' AND length(sha256)=64 AND sha256 NOT GLOB '*[^0-9a-f]*'",
            name="sha256_format",
        ),
        CheckConstraint(flag("is_primary"), name="is_primary_flag"),
        CheckConstraint("typeof(position)='integer' AND position >= 0", name="position_range"),
        CheckConstraint(f"caption IS NULL OR ({not_blank('caption')})", name="caption_not_blank"),
        CheckConstraint(
            f"original_filename IS NULL OR ({not_blank('original_filename')})",
            name="original_filename_not_blank",
        ),
        UniqueConstraint("storage_key", name="uq_coffee_photo_storage_key"),
        UniqueConstraint("coffee_id", "sha256", name="uq_coffee_photo_coffee_sha256"),
        Index(
            "uq_coffee_photo_one_primary",
            "coffee_id",
            unique=True,
            sqlite_where=text("is_primary = 1"),
        ),
        # Never reuse ids: /photos/{id}/file is cached as immutable by clients.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    # CASCADE: deleting a coffee (only possible without bags) removes its photo rows;
    # the service unlinks the files after commit.
    coffee_id: Mapped[int] = mapped_column(
        ForeignKey("coffee.id", ondelete="CASCADE"), nullable=False, index=True
    )
    bag_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("coffee_bag.id", ondelete="RESTRICT"), index=True
    )
    kind: Mapped[str] = mapped_column(String, nullable=False)
    caption: Mapped[Optional[str]] = mapped_column(String)
    storage_key: Mapped[str] = mapped_column(String, nullable=False)
    content_type: Mapped[str] = mapped_column(String, nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String, nullable=False)
    original_filename: Mapped[Optional[str]] = mapped_column(String)
    is_primary: Mapped[bool] = mapped_column(default=False, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    # Where the bag sits in the photo: JSON of six [x, y] fractions, or NULL. Display
    # metadata only; the stored file is never changed, so it can be redrawn at any time.
    outline: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
