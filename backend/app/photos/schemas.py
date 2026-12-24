"""Photo request/response schemas."""

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import Field, StrictBool, computed_field, field_validator

from app.core.validation import MAX_ID, ReadModel, RequestModel
from app.library.schemas import ShortText

PhotoKind = Literal["package", "label", "other"]
PRIMARY_FALSE_MSG = "Choose another photo as primary instead of unsetting this one."


class PhotoRead(ReadModel):
    id: int
    coffee_id: int
    bag_id: Optional[int]
    kind: PhotoKind
    caption: Optional[str]
    content_type: str
    byte_size: int
    width: int
    height: int
    original_filename: Optional[str]
    is_primary: bool
    position: int
    created_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def file_url(self) -> str:
        return f"/api/v1/photos/{self.id}/file"


class PhotoList(ReadModel):
    items: list[PhotoRead]
    total: int
    limit: int


class PhotoUpdate(RequestModel):
    kind: Optional[PhotoKind] = None
    caption: ShortText = None
    bag_id: Optional[int] = Field(default=None, strict=True, ge=1, le=MAX_ID)
    is_primary: Optional[StrictBool] = None

    @field_validator("kind", mode="before")
    @classmethod
    def _kind_not_null(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("This field cannot be null.")
        return value

    @field_validator("is_primary")
    @classmethod
    def _only_true(cls, value: Optional[bool]) -> Optional[bool]:
        if value is False:
            raise ValueError(PRIMARY_FALSE_MSG)
        return value
