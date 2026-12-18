"""Disposable PostgreSQL databases for tests and isolated previews (Phase 7B).

Development tooling only. It needs an administrator URL for a DISPOSABLE cluster
(``scripts/pg-dev.sh`` prints one) and only ever creates or drops databases whose names
start with ``beanlog_t_`` or ``beanlog_preview_``. Roles are created once per cluster
with the production attributes (``app.ops.pg_roles``). Their passwords are derived from
the administrator password (HMAC per role), so every process that prepares the same
cluster agrees on them: parallel test runs and a running preview never invalidate each
other's connections, and no extra secret is stored.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine, make_url
from sqlalchemy.pool import NullPool

from app.ops import pg_roles

_SAFE_NAME = re.compile(r"^beanlog_(t|preview)_[a-z0-9_]{1,40}$")
BACKEND_DIR = Path(__file__).resolve().parents[2]


def _check_name(name: str) -> str:
    if not _SAFE_NAME.match(name):
        raise ValueError(f"refusing to manage database {name!r}: not a disposable BeanLog database name")
    return name


def admin_engine(admin_url: str, database: Optional[str] = None) -> Engine:
    url = make_url(admin_url)
    if database is not None:
        url = url.set(database=database)
    return create_engine(url, poolclass=NullPool, isolation_level="AUTOCOMMIT", connect_args={"client_encoding": "UTF8"})


LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
DISPOSABLE_MARKER = "beanlog-pgdev-disposable"


@dataclass
class Cluster:
    """Credentials for the three BeanLog login roles on one disposable cluster."""

    admin_url: str
    passwords: dict[str, str]

    @classmethod
    def prepare(cls, admin_url: str) -> "Cluster":
        secret = (make_url(admin_url).password or "").encode()
        if not secret:
            raise ValueError("the administrator URL needs a password")
        passwords = {
            role: hmac.new(secret, f"beanlog-pgdev:{role}".encode(), hashlib.sha256).hexdigest()[:32]
            for role in pg_roles.ROLES
        }
        host = make_url(admin_url).host
        if host not in LOOPBACK_HOSTS:
            raise ValueError("pgdev only manages a loopback disposable cluster (scripts/pg-dev.sh)")
        engine = admin_engine(admin_url)
        try:
            with engine.connect() as conn:
                # Roles are cluster-wide: refuse any cluster that scripts/pg-dev.sh did not create.
                marker = conn.execute(text("SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = 'postgres'")).scalar()
                if marker != DISPOSABLE_MARKER:
                    raise ValueError("this cluster is not marked as a BeanLog disposable cluster; refusing to change roles")
                # Parallel test processes prepare the same cluster: serialise role changes.
                conn.execute(text("SELECT pg_advisory_lock(1112753480)"))
                existing = {r[0] for r in conn.execute(text("SELECT rolname FROM pg_roles WHERE rolname LIKE 'beanlog_%'"))}
                # A killed test can leave a membership it granted temporarily: remove it.
                for granted, member in conn.execute(text(
                    "SELECT g.rolname, m.rolname FROM pg_auth_members a JOIN pg_roles g ON g.oid = a.roleid"
                    " JOIN pg_roles m ON m.oid = a.member WHERE g.rolname LIKE 'beanlog_%' AND m.rolname LIKE 'beanlog_%'")):
                    if (granted, member) == (pg_roles.IDENTITY, pg_roles.OWNER):
                        continue
                    if granted in (*pg_roles.ROLES, pg_roles.IDENTITY) and member in pg_roles.ROLES:
                        conn.exec_driver_sql(f"REVOKE {granted} FROM {member}")
                for role, statement in zip(pg_roles.ROLES, pg_roles.role_statements(passwords)):
                    if role in existing:
                        conn.exec_driver_sql(f"ALTER ROLE {role} {pg_roles._ATTRS[role]} PASSWORD {pg_roles._literal(passwords[role])}")
                    else:
                        conn.exec_driver_sql(statement)
                if pg_roles.IDENTITY not in existing:
                    conn.exec_driver_sql(pg_roles.IDENTITY_DDL[0])
                conn.exec_driver_sql(pg_roles.IDENTITY_DDL[1])
        finally:
            engine.dispose()
        return cls(admin_url, passwords)

    def url(self, role: str, database: str) -> str:
        base = make_url(self.admin_url)
        url = URL.create(
            "postgresql+psycopg", username=role, password=self.passwords[role],
            host=base.host, port=base.port, database=database,
        )
        return url.render_as_string(hide_password=False)

    def create_database(self, name: str, template: Optional[str] = None) -> None:
        """Empty BeanLog database (bootstrap only), or a copy of a migrated template."""
        _check_name(name)
        engine = admin_engine(self.admin_url)
        try:
            with engine.connect() as conn:
                conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
                if template is None:
                    for statement in pg_roles.database_statements(name):
                        conn.exec_driver_sql(statement)
                else:
                    _check_name(template)
                    conn.exec_driver_sql(f"CREATE DATABASE {name} TEMPLATE {template} OWNER {pg_roles.OWNER}")
                    conn.exec_driver_sql(f"REVOKE ALL ON DATABASE {name} FROM PUBLIC")
                    conn.exec_driver_sql(f"GRANT CONNECT ON DATABASE {name} TO {pg_roles.APP}, {pg_roles.MAINT}")
        finally:
            engine.dispose()
        if template is None:
            engine = admin_engine(self.admin_url, name)
            try:
                with engine.connect() as conn:
                    for statement in pg_roles.schema_statements():
                        conn.exec_driver_sql(statement)
            finally:
                engine.dispose()

    def migrate(self, name: str, revision: str = "head") -> None:
        """``alembic -n postgresql upgrade`` as the owner role."""
        from alembic import command
        from alembic.config import Config

        cfg = Config(str(BACKEND_DIR / "alembic.ini"), ini_section="postgresql")
        cfg.attributes["configure_logger"] = False
        cfg.set_main_option("sqlalchemy.url", self.url(pg_roles.OWNER, name).replace("%", "%%"))
        command.upgrade(cfg, revision)

    def drop_database(self, name: str) -> None:
        _check_name(name)
        engine = admin_engine(self.admin_url)
        try:
            with engine.connect() as conn:
                conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        finally:
            engine.dispose()

    def mark_template(self, name: str) -> None:
        _check_name(name)
        engine = admin_engine(self.admin_url)
        try:
            with engine.connect() as conn:
                conn.exec_driver_sql(f"ALTER DATABASE {name} WITH ALLOW_CONNECTIONS false")
        finally:
            engine.dispose()

    def reap_stale_test_databases(self) -> list[str]:
        """Drop ``beanlog_t_<pid>_*`` / ``beanlog_t_tpl_<pid>`` left by a test process on
        this machine that no longer exists (a killed run). Others are left alone."""
        import os

        engine = admin_engine(self.admin_url)
        try:
            with engine.connect() as conn:
                names = [r[0] for r in conn.execute(text(
                    "SELECT datname FROM pg_database WHERE datname ~ '^beanlog_t_(tpl_)?[0-9]+(_[0-9]+)?$'"
                ))]
        finally:
            engine.dispose()
        reaped = []
        for name in names:
            pid = int(name.removeprefix("beanlog_t_").removeprefix("tpl_").split("_")[0])
            try:
                os.kill(pid, 0)
                continue  # still running
            except ProcessLookupError:
                pass
            except PermissionError:
                continue  # exists, owned by someone else
            self.drop_database(name)
            reaped.append(name)
        return reaped


def main(argv: Optional[list[str]] = None) -> int:
    """``python -m app.devtools.pgdev env|create|drop NAME`` for isolated previews.

    The administrator URL comes from ``BEANLOG_TEST_PG_ADMIN_URL`` (``scripts/pg-dev.sh
    env``). ``env`` prints shell exports of the three role URLs (with passwords: meant
    for ``eval`` in a local script, never for display)."""
    import argparse
    import os
    import shlex
    import sys

    p = argparse.ArgumentParser(prog="python -m app.devtools.pgdev")
    p.add_argument("command", choices=("env", "create", "drop"))
    p.add_argument("name")
    args = p.parse_args(argv)
    admin = os.environ.get("BEANLOG_TEST_PG_ADMIN_URL")
    if not admin:
        print("pgdev: set BEANLOG_TEST_PG_ADMIN_URL (eval \"$(scripts/pg-dev.sh env)\")", file=sys.stderr)
        return 2
    try:
        _check_name(args.name)
    except ValueError as exc:
        print(f"pgdev: {exc}", file=sys.stderr)
        return 2
    cluster = Cluster.prepare(admin)
    if args.command == "env":
        for var, role in (("BEANLOG_DATABASE_URL", pg_roles.APP), ("BEANLOG_ADMIN_DATABASE_URL", pg_roles.MAINT),
                          ("BEANLOG_MIGRATION_DATABASE_URL", pg_roles.OWNER)):
            print(f"export {var}={shlex.quote(cluster.url(role, args.name))}")
    elif args.command == "create":
        cluster.create_database(args.name)
        cluster.migrate(args.name)
        print(f"pgdev: created and migrated {args.name}", file=sys.stderr)
    else:
        cluster.drop_database(args.name)
        print(f"pgdev: dropped {args.name}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
