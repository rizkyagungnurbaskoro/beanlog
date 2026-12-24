"""Validation and error helpers shared by the feature packages.

This module imports no feature package, so any of them can use it without
creating an import cycle.
"""

import unicodedata
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict

MAX_ID = 2**63 - 1


# --- Text ------------------------------------------------------------------

# Characters that render as nothing: controls, format characters (zero-width space,
# joiners, direction marks, BOM), separators, surrogates and unassigned code points.
# Text made ONLY of these has no meaningful content; text that merely contains some
# (e.g. a ZWNJ inside a Persian name) is left untouched.
_INVISIBLE_CATEGORIES = frozenset({"Cc", "Cf", "Zs", "Zl", "Zp", "Cs", "Cn"})


def has_content(value: str) -> bool:
    return any(unicodedata.category(ch) not in _INVISIBLE_CATEGORIES for ch in value)


def collapse(value: str) -> str:
    collapsed = " ".join(value.split())
    return collapsed if has_content(collapsed) else ""


def single_line(value: Any) -> Any:
    """Collapse whitespace; blank becomes None. Non-strings are left for pydantic."""
    if not isinstance(value, str):
        return value
    return collapse(value) or None


def escape_like(token: str) -> str:
    """A "contains" LIKE pattern for token; use with escape="\\\\"."""
    escaped = token.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


# --- CHECK constraint SQL ----------------------------------------------------


def int_range(col: str, low: int, high: int) -> str:
    return f"{col} IS NULL OR (typeof({col})='integer' AND {col} BETWEEN {low} AND {high})"


def flag(col: str) -> str:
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


def not_blank(col: str) -> str:
    return f"typeof({col})='text' AND length(trim({col}, char({_BLANK_CHARS})))>0"


# --- API errors and schemas -------------------------------------------------


def field_error(field: str, code: str, message: str) -> dict[str, str]:
    return {"in": "body", "field": field, "code": code, "message": message}


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReadModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int
