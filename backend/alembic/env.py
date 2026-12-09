from logging.config import fileConfig

from alembic import context
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

# Importing Base is the only model-discovery hook. Import future model
# modules here (e.g. `from app.models import bean  # noqa: F401`).
from app.core.config import get_settings
from app.db.base import Base
from app.db.session import create_db_engine
from app.inventory import models as inventory_models  # noqa: F401
from app.library import models as library_models  # noqa: F401
from app.photos import models as photo_models  # noqa: F401
from app.brewing import models as brewing_models  # noqa: F401
from app.identity import models as identity_models  # noqa: F401
from app.sensory import models as sensory_models  # noqa: F401
from app.sync import models as sync_models  # noqa: F401

config = context.config
# Callers running migrations in-process (e.g. tests) can set
# config.attributes["configure_logger"] = False to keep their logging setup.
if config.config_file_name is not None and config.attributes.get(
    "configure_logger", True
):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def get_url() -> str:
    # Precedence: a URL already set on the Config (e.g. by tests via
    # Config.set_main_option) wins; otherwise use app settings.
    url = config.get_main_option("sqlalchemy.url") or get_settings().resolved_database_url
    if make_url(url).get_backend_name() != "sqlite":
        # This tree holds SQLite-only DDL (triggers, typeof() checks).
        raise RuntimeError("This Alembic tree migrates SQLite only; use `alembic -n postgresql` for PostgreSQL.")
    return url


def run_migrations_offline() -> None:
    context.configure(
        url=get_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # Same engine factory as the app, so PRAGMA foreign_keys=ON stays on.
    engine = create_db_engine(get_url(), poolclass=NullPool, transactional_ddl=True)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
