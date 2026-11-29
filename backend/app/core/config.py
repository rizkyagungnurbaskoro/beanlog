"""Application settings and path/URL resolution.

Precedence (highest first): real environment variables > ``backend/.env`` >
defaults. The ``.env`` location is derived from this file, not the CWD.

Directory existence does not prove that an Atlas persistent volume is
mounted: an explicit ``BEANLOG_DATA_DIR`` that exists may still be ephemeral
container storage. Verify the volume mount in the deployment configuration.
"""

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

APP_NAME = "BeanLog API"
APP_VERSION = "0.1.0"

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = BACKEND_DIR / "data"
DATABASE_FILENAME = "beanlog.db"


class ConfigError(ValueError):
    """Invalid or unusable configuration. Messages never include credentials."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="BEANLOG_",
        env_file=BACKEND_DIR / ".env",
        extra="ignore",
    )

    env: Literal["development", "test", "production"] = "development"
    data_dir: Optional[Path] = None
    database_url: Optional[str] = None
    # IANA timezone deciding what "today" means for date validation, e.g.
    # Asia/Jakarta, Asia/Kuala_Lumpur or UTC. Containers need OS tzdata
    # (e.g. the tzdata package in slim images); no Python dependency is added.
    timezone: str = "UTC"

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        _load_zone(value)
        return value

    @property
    def resolved_data_dir(self) -> Path:
        """Directory holding the SQLite file.

        Default: ``<backend>/data``, created on first need. An explicit
        ``BEANLOG_DATA_DIR`` is never created: it must be absolute, exist,
        be a directory and be writable.
        """
        if self.data_dir is None:
            DEFAULT_DATA_DIR.mkdir(parents=True, exist_ok=True)
            return DEFAULT_DATA_DIR
        path = self.data_dir
        if not path.is_absolute():
            raise ConfigError("BEANLOG_DATA_DIR must be an absolute path.")
        if not path.is_dir():
            raise ConfigError(
                f"BEANLOG_DATA_DIR '{path}' must be an existing directory; "
                "create it (or mount the volume) first."
            )
        if not os.access(path, os.W_OK | os.X_OK):
            raise ConfigError(f"BEANLOG_DATA_DIR '{path}' is not writable.")
        return path

    @property
    def resolved_database_url(self) -> str:
        """SQLAlchemy URL string; BEANLOG_DATABASE_URL wins over data_dir."""
        if self.database_url is None:
            url = URL.create(
                "sqlite",
                database=str(self.resolved_data_dir / DATABASE_FILENAME),
            )
            return url.render_as_string(hide_password=False)
        return _validate_sqlite_url(self.database_url).render_as_string(
            hide_password=False
        )


def _load_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError, OSError):
        raise ValueError(
            "BEANLOG_TIMEZONE must be a valid IANA timezone name "
            "(e.g. Asia/Jakarta, Asia/Kuala_Lumpur, UTC); "
            "the container may be missing OS tzdata."
        ) from None


def _validate_sqlite_url(raw: str) -> URL:
    try:
        url = make_url(raw)
    except ArgumentError:
        raise ConfigError("BEANLOG_DATABASE_URL is not a valid database URL.") from None
    if url.get_backend_name() != "sqlite" or url.get_driver_name() != "pysqlite":
        raise ConfigError(
            "BEANLOG_DATABASE_URL must use the sqlite scheme "
            "(sqlite:////absolute/path/beanlog.db)."
        )
    if url.database in (None, "", ":memory:"):
        raise ConfigError(
            "BEANLOG_DATABASE_URL must point to a file, not an in-memory database."
        )
    if not Path(url.database).is_absolute():
        raise ConfigError(
            "BEANLOG_DATABASE_URL sqlite path must be absolute "
            "(use four slashes: sqlite:////absolute/path/beanlog.db)."
        )
    return url


@lru_cache
def get_settings() -> Settings:
    """Cached settings. Tests that change env must call ``get_settings.cache_clear()``."""
    return Settings()


def get_timezone() -> ZoneInfo:
    """The configured local timezone (``BEANLOG_TIMEZONE``)."""
    return _load_zone(get_settings().timezone)
