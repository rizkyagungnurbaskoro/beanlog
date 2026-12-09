"""Alembic environment for PostgreSQL (Phase 7B).

A separate script directory from ``alembic/`` (SQLite). The SQLite history is kept
verbatim; PostgreSQL starts from a baseline equivalent to SQLite head ``9b2f6d1c7e45``.
Every later schema change ships as a pair of revisions, one per tree, and the
schema-parity tests compare the two (docs/postgresql.md, "Migration strategy").

    alembic -n postgresql upgrade head        # run as the schema owner role

URL precedence: ``sqlalchemy.url`` set on the Config (tests) >
``BEANLOG_MIGRATION_DATABASE_URL`` (owner role) > ``BEANLOG_DATABASE_URL``.
The environment refuses any URL that is not PostgreSQL, so the wrong tree can never run
against a database. Online mode only: offline SQL generation is not supported.
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.db.session import create_db_engine

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def get_url() -> str:
    url = config.get_main_option("sqlalchemy.url")
    if not url:
        settings = get_settings()
        url = settings.resolved_migration_database_url or settings.resolved_database_url
    if make_url(url).get_backend_name() != "postgresql":
        raise RuntimeError("alembic -n postgresql only migrates PostgreSQL databases; use plain alembic for SQLite.")
    return url


def run_migrations_online() -> None:
    # No statement timeout for DDL; a short lock timeout so a migration never queues
    # behind live traffic for long (retry in a quiet moment instead).
    engine = create_db_engine(
        get_url(), poolclass=NullPool, statement_timeout_ms=0, lock_timeout_ms=10_000,
        application_name="beanlog-migrate",
    )
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=None, transaction_per_migration=False)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    raise RuntimeError("Offline (--sql) mode is not supported for the PostgreSQL tree.")
run_migrations_online()
