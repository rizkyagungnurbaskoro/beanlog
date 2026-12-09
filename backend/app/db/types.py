"""Custom column types. Each keeps the SQLite storage format of earlier phases and uses
the native PostgreSQL type where one exists (Phase 7B)."""

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement
from sqlalchemy import BigInteger, DateTime, Integer, String
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.types import TypeDecorator


class UTCDateTime(TypeDecorator):
    """Timezone-aware UTC datetimes.

    SQLite (no timezone support): stored as naive UTC text. PostgreSQL: ``timestamptz``;
    the connection's TimeZone is pinned to UTC, and values are converted to UTC on the
    way in and out either way, so callers always see aware UTC datetimes."""

    impl = DateTime
    cache_ok = True

    def load_dialect_impl(self, dialect: Any) -> Any:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(DateTime(timezone=True))
        return dialect.type_descriptor(DateTime())

    def process_bind_param(self, value: Optional[datetime], dialect: Any) -> Optional[datetime]:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("UTCDateTime requires a timezone-aware datetime.")
        value = value.astimezone(timezone.utc)
        return value if dialect.name == "postgresql" else value.replace(tzinfo=None)

    def process_result_value(self, value: Optional[datetime], dialect: Any) -> Optional[datetime]:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class PublicId(TypeDecorator):
    """UUIDv7 public identifier as a canonical lowercase string in Python.

    SQLite: ``VARCHAR(36)``. PostgreSQL: native ``uuid`` (16 bytes, validated by the
    type). Python code never sees ``uuid.UUID`` objects on either backend."""

    impl = String(36)
    cache_ok = True

    def load_dialect_impl(self, dialect: Any) -> Any:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(PG_UUID(as_uuid=False))
        return dialect.type_descriptor(String(36))

    def process_result_value(self, value: Optional[Any], dialect: Any) -> Optional[str]:
        return None if value is None else str(value)


class IntFlag(TypeDecorator):
    """A 0/1 integer column used as a flag (Phase 5 sensory tables).

    Python code assigns booleans; SQLite coerces them to 0/1 itself, PostgreSQL does not
    (``integer = boolean`` is an error), so booleans are converted on the way in. Values
    read back stay integers on both backends, as they always were on SQLite."""

    impl = Integer
    cache_ok = True

    def process_bind_param(self, value: Optional[Any], dialect: Any) -> Optional[int]:
        if value is None:
            return None
        return int(value)


class json_array_values(FunctionElement):
    """Table-valued expansion of a JSON array stored as text, one ``value`` per element.

    SQLite: ``json_each(x)``. PostgreSQL: ``json_array_elements_text(CAST(x AS json))``.
    Use as ``json_array_values(col).table_valued("value")``.
    """

    name = "json_array_values"
    inherit_cache = True


@compiles(json_array_values)
def _json_array_values_sqlite(element, compiler, **kw):
    return f"json_each({compiler.process(element.clauses, **kw)})"


@compiles(json_array_values, "postgresql")
def _json_array_values_pg(element, compiler, **kw):
    return f"json_array_elements_text(CAST({compiler.process(element.clauses, **kw)} AS json))"


# Surrogate ids and every column referencing them (foreign keys inherit the type).
# SQLite: INTEGER, unchanged. PostgreSQL: the columns are bigint, and binding them as
# BIGINT keeps ids up to 2**63 - 1 (the API's MAX_ID) out of a 32-bit cast.
IdInteger = Integer().with_variant(BigInteger(), "postgresql")
