"""Every schema change ships as a SQLite / PostgreSQL pair (ADR-11). Offline: runs in the
default (SQLite) suite too, so adding a SQLite revision without its PostgreSQL twin fails
here even when nobody runs the PostgreSQL suite."""

from alembic.config import Config
from alembic.script import ScriptDirectory

from app.ops import pg_import
from app.ops.schema import BACKEND_DIR

# SQLite head -> the PostgreSQL revision whose schema is equivalent to it. A new SQLite
# revision needs a PostgreSQL revision and a new entry here (and pg_import.SQLITE_HEAD).
PAIRS = {"9b2f6d1c7e45": "7b1e0c4a9d20", "c4f1a2b9d3e7": "8c2d5e7f1a30",
         "d6a3f8c1e592": "9e4b7a2d6c15", "e7b2c9d4a186": "d8f2a6c4b901"}


def _head(section: str) -> str:
    script = ScriptDirectory.from_config(Config(str(BACKEND_DIR / "alembic.ini"), ini_section=section))
    heads = script.get_heads()
    assert len(heads) == 1, f"{section}: expected one head, found {heads}"
    return heads[0]


def test_sqlite_and_postgresql_heads_are_a_known_pair():
    sqlite_head, pg_head = _head("alembic"), _head("postgresql")
    assert sqlite_head in PAIRS, f"SQLite head {sqlite_head} has no PostgreSQL twin (docs/postgresql.md §4)"
    assert PAIRS[sqlite_head] == pg_head, f"SQLite head {sqlite_head} pairs with {PAIRS[sqlite_head]}, PostgreSQL head is {pg_head}"


def test_importer_expects_the_current_sqlite_head():
    assert pg_import.SQLITE_HEAD == _head("alembic")
