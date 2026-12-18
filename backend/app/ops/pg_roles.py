"""PostgreSQL roles and database bootstrap (Phase 7B, docs/postgresql.md).

Run ONCE per cluster/database by a database administrator (a superuser or the managed
service's admin role). Applications never run this: BeanLog does not create databases
or roles at startup, and the migration role cannot create roles.

Three login roles and a function owner:

* ``beanlog_identity``: NOLOGIN owner of the identity functions. Only the
  NOINHERIT migration role may SET ROLE to it.

* ``beanlog_owner``: owns the schema objects; used only for ``alembic -n postgresql
  upgrade head`` and the SQLite import. NOBYPASSRLS, and every owned table has FORCE ROW
  LEVEL SECURITY, so even the owner sees no tenant rows without a workspace context.
* ``beanlog_app``: the runtime role. Never owns anything, NOBYPASSRLS, NOINHERIT; DML
  only, and only what the code needs (the inventory ledger is INSERT/SELECT only).
* ``beanlog_maint``: operator tools (admin CLI, photo maintenance, ``pg_dump``).
  BYPASSRLS so it can read across workspaces; SELECT on product tables, DML only on
  identity tables; no DDL.

    python -m app.ops.pg_roles --database beanlog   # prints the SQL (psql variables for passwords)
"""

from __future__ import annotations

import argparse
import re
import sys
from typing import Optional

OWNER = "beanlog_owner"
APP = "beanlog_app"
MAINT = "beanlog_maint"
ROLES = (OWNER, APP, MAINT)
IDENTITY = "beanlog_identity"
IDENTITY_DDL = (
    f"CREATE ROLE {IDENTITY} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT",
    f"GRANT {IDENTITY} TO {OWNER}",
)

_ATTRS = {
    OWNER: "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT",
    APP: "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT",
    MAINT: "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION BYPASSRLS NOINHERIT",
}


def role_statements(passwords: Optional[dict[str, str]] = None) -> list[str]:
    """CREATE ROLE statements. Without ``passwords`` they use psql variables
    (``:'beanlog_owner_password'``) so secrets never appear in a file."""
    out = []
    for role in ROLES:
        secret = _literal(passwords[role]) if passwords else f":'{role}_password'"
        out.append(f"CREATE ROLE {role} {_ATTRS[role]} PASSWORD {secret}")
    return out


def database_statements(database: str) -> list[str]:
    """Run while connected to the maintenance database (e.g. ``postgres``)."""
    _identifier(database)
    return [
        f"CREATE DATABASE {database} OWNER {OWNER} ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C.UTF-8' TEMPLATE template0",
        f"REVOKE ALL ON DATABASE {database} FROM PUBLIC",
        f"GRANT CONNECT ON DATABASE {database} TO {APP}",
        f"GRANT CONNECT ON DATABASE {database} TO {MAINT}",
    ]


def schema_statements() -> list[str]:
    """Run while connected to the new BeanLog database, as the administrator."""
    return [
        "REVOKE ALL ON SCHEMA public FROM PUBLIC",
        f"ALTER SCHEMA public OWNER TO {OWNER}",
        f"GRANT USAGE ON SCHEMA public TO {APP}, {MAINT}",
    ]


_IDENTIFIER = re.compile(r"[a-z][a-z0-9_]{0,62}")


def _identifier(name: str) -> str:
    if _IDENTIFIER.fullmatch(name) is None:  # ASCII only; also rejects ""
        raise ValueError("database names must be lowercase ASCII letters, digits and underscores")
    return name


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database", default="beanlog")
    args = parser.parse_args(argv)
    print("-- BeanLog PostgreSQL bootstrap. Run with psql as an administrator, e.g.:")
    print("--   psql -v ON_ERROR_STOP=1 -v beanlog_owner_password=... -v beanlog_app_password=... \\")
    print("--        -v beanlog_maint_password=... -d postgres -f bootstrap.sql")
    for sql in role_statements() + list(IDENTITY_DDL) + database_statements(args.database):
        print(sql + ";")
    print(f"\\connect {args.database}")
    for sql in schema_statements():
        print(sql + ";")
    print(f"-- Then, as {OWNER}: alembic -n postgresql upgrade head")
    return 0


if __name__ == "__main__":
    sys.exit(main())
