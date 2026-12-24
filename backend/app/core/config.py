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
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator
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
    database_url: Optional[str] = Field(default=None, repr=False)  # may hold a password
    # IANA timezone deciding what "today" means for date validation, e.g.
    # Asia/Jakarta, Asia/Kuala_Lumpur or UTC. Containers need OS tzdata
    # (e.g. the tzdata package in slim images); no Python dependency is added.
    timezone: str = "UTC"
    # Identity (ADR-10). Registration is closed unless the operator enables invites.
    registration: Literal["closed", "invite"] = "closed"
    # Secure cookies; default on in production. Browsers treat http://localhost and
    # *.localhost as secure contexts, so Secure cookies work on the loopback alpha too.
    cookie_secure: Optional[bool] = None
    access_token_ttl_s: int = 15 * 60
    refresh_idle_ttl_s: int = 14 * 24 * 3600
    session_absolute_ttl_s: int = 90 * 24 * 3600
    # Comma-separated host names the /api answers on (empty = any host).
    allowed_hosts: str = ""
    # Public origin of the deployment, e.g. https://beta.example.com (no path). Enables HSTS when it is
    # https and pins the accepted browser Origin of unsafe cookie requests (Phase 8A, S-5).
    public_base_url: Optional[str] = None
    # Proxy addresses uvicorn may believe X-Forwarded-* from (read by the container entrypoint too).
    forwarded_allow_ips: Optional[str] = None
    # PostgreSQL (Phase 7B, docs/postgresql.md). The password may be kept out of the URL
    # and the environment by naming a file (Docker/Atlas secret) holding it.
    database_password_file: Optional[Path] = None
    # Operator tools (backups, photo maintenance, admin CLI) and one-shot migrations use
    # their own roles on PostgreSQL; the runtime role never owns tables or bypasses RLS.
    admin_database_url: Optional[str] = Field(default=None, repr=False)  # may hold a password
    admin_database_password_file: Optional[Path] = None
    migration_database_url: Optional[str] = Field(default=None, repr=False)  # may hold a password
    migration_database_password_file: Optional[Path] = None
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)
    db_pool_timeout_s: float = Field(default=10.0, gt=0, le=120)
    db_statement_timeout_ms: int = Field(default=30_000, ge=100, le=600_000)
    db_lock_timeout_ms: int = Field(default=5_000, ge=100, le=600_000)
    # Private AI engine (docs/ai/engine-contract-v1.md). Unset = the assistant endpoint answers 503.
    ai_engine_url: Optional[str] = None
    ai_engine_service_token: Optional[str] = Field(default=None, repr=False)  # a secret: never logged
    # Engine turns one account may start per 15 minutes (a fixed window, like the data export budget).
    ai_explain_limit: int = Field(default=12, ge=1, le=1000)

    @field_validator("public_base_url")
    @classmethod
    def _validate_public_base_url(cls, value: Optional[str]) -> Optional[str]:
        if value is None or not value.strip():
            return None
        url = urlsplit(value.strip())
        if url.path not in ("", "/") or url.query or url.fragment or url.username or url.password:
            raise ValueError("BEANLOG_PUBLIC_BASE_URL must be an origin such as https://beta.example.com")
        origin = normalise_origin(value.strip())
        if origin is None:
            raise ValueError("BEANLOG_PUBLIC_BASE_URL must be an origin such as https://beta.example.com")
        return origin

    @field_validator("ai_engine_url")
    @classmethod
    def _validate_ai_engine_url(cls, value: Optional[str]) -> Optional[str]:
        if value is None or not value.strip():
            return None
        url = urlsplit(value.strip())
        loopback = url.hostname in ("localhost", "127.0.0.1", "::1")
        if (url.scheme not in ("http", "https") or not url.hostname or url.username or url.password
                or url.path not in ("", "/") or url.query or url.fragment or (url.scheme == "http" and not loopback)):
            raise ValueError("BEANLOG_AI_ENGINE_URL must be an https origin (http only on loopback)")
        return value.strip().rstrip("/")

    @property
    def public_https(self) -> bool:
        return bool(self.public_base_url) and self.public_base_url.startswith("https://")  # type: ignore[union-attr]

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        _load_zone(value)
        return value

    @property
    def allowed_host_list(self) -> frozenset[str]:
        return frozenset(h.strip().lower() for h in self.allowed_hosts.split(",") if h.strip())

    @property
    def secure_cookies(self) -> bool:
        return self.env == "production" if self.cookie_secure is None else self.cookie_secure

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
        """SQLAlchemy URL string; BEANLOG_DATABASE_URL wins over data_dir.

        A PostgreSQL URL that is invalid or incomplete raises ``ConfigError``: there is
        never a fallback to SQLite once a database URL is configured."""
        if self.database_url is None:
            url = URL.create(
                "sqlite",
                database=str(self.resolved_data_dir / DATABASE_FILENAME),
            )
            return url.render_as_string(hide_password=False)
        return validate_database_url(
            self.database_url, self.database_password_file, "BEANLOG_DATABASE_URL", self.env
        ).render_as_string(hide_password=False)

    @property
    def database_backend(self) -> Literal["sqlite", "postgresql"]:
        """Backend named by the configuration, without connecting or reading files."""
        if self.database_url is None:
            return "sqlite"
        try:
            name = make_url(self.database_url).get_backend_name()
        except ArgumentError:
            raise ConfigError("BEANLOG_DATABASE_URL is not a valid database URL.") from None
        return "postgresql" if name == "postgresql" else "sqlite"

    def _role_url(self, raw: Optional[str], password_file: Optional[Path], name: str) -> Optional[str]:
        if raw is None:
            if password_file is not None:
                raise ConfigError(f"{name}_PASSWORD_FILE is set without {name}.")
            return None
        url = validate_database_url(raw, password_file, name, self.env)
        if url.get_backend_name() != "postgresql":
            raise ConfigError(f"{name} is only used with PostgreSQL.")
        return url.render_as_string(hide_password=False)

    @property
    def resolved_admin_database_url(self) -> Optional[str]:
        """Maintenance role (PostgreSQL only); None when not configured."""
        return self._role_url(self.admin_database_url, self.admin_database_password_file, "BEANLOG_ADMIN_DATABASE_URL")

    @property
    def resolved_migration_database_url(self) -> Optional[str]:
        """Schema-owner role for migrations (PostgreSQL only); None when not configured."""
        return self._role_url(
            self.migration_database_url, self.migration_database_password_file, "BEANLOG_MIGRATION_DATABASE_URL"
        )


def normalise_origin(raw: str) -> Optional[str]:
    """``scheme://host[:port]`` in the form a browser sends in ``Origin``: lowercase, the host in punycode
    (IDNA), the default port (:443 for https, :80 for http) dropped. ``None`` when ``raw`` is not an origin."""
    try:
        url = urlsplit(raw.strip())
        host, port = url.hostname, url.port
    except ValueError:
        return None
    if url.scheme not in ("http", "https") or not host:
        return None
    try:
        host = host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return None
    if ":" in host:
        host = f"[{host}]"
    if port is not None and port == {"http": 80, "https": 443}[url.scheme]:
        port = None
    return f"{url.scheme}://{host}" + (f":{port}" if port is not None else "")


def _load_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError, OSError):
        raise ValueError(
            "BEANLOG_TIMEZONE must be a valid IANA timezone name "
            "(e.g. Asia/Jakarta, Asia/Kuala_Lumpur, UTC); "
            "the container may be missing OS tzdata."
        ) from None


def validate_database_url(
    raw: str, password_file: Optional[Path], name: str = "BEANLOG_DATABASE_URL", env: str = "development"
) -> URL:
    """Parse and check a configured URL. Messages never contain the URL or a secret."""
    try:
        url = make_url(raw)
    except ArgumentError:
        raise ConfigError(f"{name} is not a valid database URL.") from None
    if url.get_backend_name() == "postgresql":
        return _validate_postgresql_url(url, password_file, name, env)
    if password_file is not None:
        raise ConfigError(f"{name}_PASSWORD_FILE is only used with PostgreSQL.")
    return _validate_sqlite_url(url, name)


def _read_secret(path: Path, name: str) -> str:
    if not path.is_absolute():
        raise ConfigError(f"{name}_PASSWORD_FILE must be an absolute path.")
    try:
        value = path.read_text(encoding="utf-8").rstrip("\r\n")
    except (OSError, UnicodeDecodeError):
        raise ConfigError(f"{name}_PASSWORD_FILE cannot be read.") from None
    if not value or "\n" in value:
        raise ConfigError(f"{name}_PASSWORD_FILE must hold exactly one non-empty line.")
    return value


def _validate_postgresql_url(url: URL, password_file: Optional[Path], name: str, env: str) -> URL:
    if url.get_driver_name() != "psycopg":
        raise ConfigError(f"{name} must use the postgresql+psycopg:// scheme (psycopg 3).")
    if not url.host or not url.database or not url.username:
        raise ConfigError(f"{name} must name a host, a user and a database.")
    if env == "production" and url.password is not None:
        # An inline password leaks through the environment, `docker inspect` and process listings.
        raise ConfigError(f"{name} must not contain a password in production; keep it in the matching *_PASSWORD_FILE secret file.")
    if password_file is not None:
        if url.password is not None:
            raise ConfigError(f"{name} contains a password and {name}_PASSWORD_FILE is also set; use one.")
        url = url.set(password=_read_secret(password_file, name))
    allowed = {"sslmode", "sslrootcert", "target_session_attrs"}
    unknown = set(url.query) - allowed
    if unknown:
        # options such as search_path, role or timeouts would silently change the
        # security model; BeanLog sets its own session options.
        raise ConfigError(f"{name} has unsupported query parameters ({len(unknown)}); allowed: {', '.join(sorted(allowed))}.")
    if env == "production" and "sslmode" not in url.query:
        raise ConfigError(f"{name} must state sslmode explicitly in production (e.g. sslmode=verify-full).")
    if env == "production" and url.query.get("sslmode") in ("disable", "allow", "prefer") \
            and url.host not in ("127.0.0.1", "localhost", "::1"):
        # Over any network (including a container network) production requires TLS.
        raise ConfigError(f"{name} must use sslmode=require, verify-ca or verify-full in production unless the server is on loopback.")
    if env == "production" and url.host not in ("127.0.0.1", "localhost", "::1"):
        # `require` encrypts but never checks who answered; verify-full checks the certificate chain AND
        # the host name against the private CA the operator provides (DB-6).
        if url.query.get("sslmode") != "verify-full":
            raise ConfigError(f"{name} must use sslmode=verify-full in production (a verified connection, not just encryption).")
        root = url.query.get("sslrootcert")
        if not root or not Path(str(root)).is_absolute():
            raise ConfigError(f"{name} needs sslrootcert=<absolute path of the CA file> with sslmode=verify-full in production.")
    return url


def _validate_sqlite_url(url: URL, name: str = "BEANLOG_DATABASE_URL") -> URL:
    if url.get_backend_name() != "sqlite" or url.get_driver_name() != "pysqlite":
        raise ConfigError(
            f"{name} must use the sqlite scheme "
            "(sqlite:////absolute/path/beanlog.db) or postgresql+psycopg://."
        )
    if url.database in (None, "", ":memory:"):
        raise ConfigError(
            f"{name} must point to a file, not an in-memory database."
        )
    if not Path(url.database).is_absolute():
        raise ConfigError(
            f"{name} sqlite path must be absolute "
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
