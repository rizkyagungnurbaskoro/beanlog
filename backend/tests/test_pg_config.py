"""PostgreSQL configuration (Phase 7B). Pure configuration: no database is contacted, so
these run on both backends."""

from __future__ import annotations

import pytest

from app.core.config import ConfigError, Settings, validate_database_url

PG = "postgresql+psycopg://beanlog_app:s3cr3t-value@db.internal:5432/beanlog"


def build(monkeypatch, **env) -> Settings:
    for key in ("BEANLOG_ADMIN_DATABASE_URL", "BEANLOG_MIGRATION_DATABASE_URL"):  # set by the PostgreSQL fixture
        if key not in env:
            monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return Settings()


def test_postgresql_url_is_used_as_given(monkeypatch):
    s = build(monkeypatch, BEANLOG_DATABASE_URL=PG)
    assert s.database_backend == "postgresql"
    assert s.resolved_database_url == PG


@pytest.mark.parametrize("url, message", [
    ("postgresql://u:p@h/db", r"postgresql\+psycopg"),
    ("postgresql+psycopg2://u:p@h/db", r"postgresql\+psycopg"),
    ("postgresql+asyncpg://u:p@h/db", r"postgresql\+psycopg"),
    ("postgresql+psycopg://u:p@/db", "host"),
    ("postgresql+psycopg://u:p@h/", "database"),
    ("postgresql+psycopg://:p@h/db", "user"),
    ("postgresql+psycopg://u:p@h/db?options=-csearch_path%3Devil", "unsupported query"),
    ("postgresql+psycopg://u:p@h/db?application_name=x", "unsupported query"),
    ("mysql+pymysql://u:p@h/db", "sqlite scheme"),
    ("not a url", "not a valid database URL"),
])
def test_invalid_postgresql_urls_are_refused_without_fallback(monkeypatch, url, message):
    s = build(monkeypatch, BEANLOG_DATABASE_URL=url)
    with pytest.raises(ConfigError, match=message) as exc:
        s.resolved_database_url  # noqa: B018
    assert "p@" not in str(exc.value) and ":p" not in str(exc.value)  # never echoes credentials


def test_production_requires_explicit_sslmode(monkeypatch):
    no_password = PG.replace(":s3cr3t-value", "")
    with pytest.raises(ConfigError, match="sslmode"):
        validate_database_url(no_password, None, env="production")
    assert validate_database_url(no_password + "?sslmode=verify-full&sslrootcert=/run/secrets/ca.pem", None, env="production")


def test_password_file(monkeypatch, tmp_path):
    secret = tmp_path / "db-password"
    secret.write_text("from-a-file\n")
    s = build(monkeypatch, BEANLOG_DATABASE_URL="postgresql+psycopg://beanlog_app@db/beanlog",
              BEANLOG_DATABASE_PASSWORD_FILE=str(secret))
    assert s.resolved_database_url == "postgresql+psycopg://beanlog_app:from-a-file@db/beanlog"


@pytest.mark.parametrize("content, message", [
    ("", "exactly one non-empty line"),
    ("two\nlines\n", "exactly one non-empty line"),
])
def test_password_file_content_is_checked(monkeypatch, tmp_path, content, message):
    secret = tmp_path / "db-password"
    secret.write_text(content)
    s = build(monkeypatch, BEANLOG_DATABASE_URL="postgresql+psycopg://u@db/beanlog",
              BEANLOG_DATABASE_PASSWORD_FILE=str(secret))
    with pytest.raises(ConfigError, match=message):
        s.resolved_database_url  # noqa: B018


def test_password_file_conflicts_and_misuse(monkeypatch, tmp_path):
    secret = tmp_path / "db-password"
    secret.write_text("x\n")
    s = build(monkeypatch, BEANLOG_DATABASE_URL=PG, BEANLOG_DATABASE_PASSWORD_FILE=str(secret))
    with pytest.raises(ConfigError, match="use one"):
        s.resolved_database_url  # noqa: B018
    s = build(monkeypatch, BEANLOG_DATABASE_URL=f"sqlite:///{tmp_path / 'b.db'}")
    with pytest.raises(ConfigError, match="only used with PostgreSQL"):
        validate_database_url(f"sqlite:///{tmp_path / 'b.db'}", secret)
    monkeypatch.delenv("BEANLOG_DATABASE_PASSWORD_FILE")
    monkeypatch.setenv("BEANLOG_DATABASE_URL", "postgresql+psycopg://u@db/beanlog")
    with pytest.raises(ConfigError, match="absolute"):
        validate_database_url("postgresql+psycopg://u@db/beanlog", type(secret)("relative/file"))
    with pytest.raises(ConfigError, match="cannot be read"):
        validate_database_url("postgresql+psycopg://u@db/beanlog", tmp_path / "missing")


def test_role_urls_are_postgresql_only_and_optional(monkeypatch, tmp_path):
    s = build(monkeypatch, BEANLOG_DATABASE_URL=PG)
    assert s.resolved_admin_database_url is None and s.resolved_migration_database_url is None
    s = build(monkeypatch, BEANLOG_ADMIN_DATABASE_URL=f"sqlite:///{tmp_path / 'x.db'}")
    with pytest.raises(ConfigError, match="only used with PostgreSQL"):
        s.resolved_admin_database_url  # noqa: B018
    secret = tmp_path / "pw"
    secret.write_text("owner-pw\n")
    s = build(monkeypatch, BEANLOG_ADMIN_DATABASE_URL="postgresql+psycopg://beanlog_maint:m@db/beanlog",
              BEANLOG_MIGRATION_DATABASE_URL="postgresql+psycopg://beanlog_owner@db/beanlog",
              BEANLOG_MIGRATION_DATABASE_PASSWORD_FILE=str(secret))
    assert s.resolved_admin_database_url.startswith("postgresql+psycopg://beanlog_maint:m@")
    assert s.resolved_migration_database_url == "postgresql+psycopg://beanlog_owner:owner-pw@db/beanlog"
    monkeypatch.delenv("BEANLOG_MIGRATION_DATABASE_URL")
    with pytest.raises(ConfigError, match="without BEANLOG_MIGRATION_DATABASE_URL"):
        Settings().resolved_migration_database_url  # noqa: B018


@pytest.mark.parametrize("key, value", [
    ("BEANLOG_DB_POOL_SIZE", "0"), ("BEANLOG_DB_POOL_SIZE", "51"), ("BEANLOG_DB_MAX_OVERFLOW", "-1"),
])
def test_pool_bounds(monkeypatch, key, value):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        build(monkeypatch, **{key: value})


def test_repr_and_errors_hide_the_password(monkeypatch):
    s = build(monkeypatch, BEANLOG_DATABASE_URL=PG)
    assert "s3cr3t-value" not in repr(s) and "s3cr3t-value" not in str(s)


@pytest.mark.parametrize("mode", ["disable", "allow", "prefer"])
def test_production_refuses_unencrypted_network_connections(mode):
    with pytest.raises(ConfigError, match="require, verify-ca or verify-full"):
        validate_database_url(f"postgresql+psycopg://beanlog_app@db.internal:5432/beanlog?sslmode={mode}", None, env="production")
    # loopback (same host or a shared network namespace) may stay unencrypted
    assert validate_database_url(f"postgresql+psycopg://beanlog_app@127.0.0.1:5432/beanlog?sslmode={mode}", None, env="production")
    # development is not restricted
    assert validate_database_url(f"postgresql+psycopg://beanlog_app@db.internal:5432/beanlog?sslmode={mode}", None)


def test_pgdev_refuses_a_non_loopback_cluster():
    from app.devtools.pgdev import Cluster

    with pytest.raises(ValueError, match="loopback"):
        Cluster.prepare("postgresql+psycopg://postgres:pw@db.internal:5432/postgres")


def test_production_refuses_an_inline_password_but_accepts_a_password_file(tmp_path):
    secret = tmp_path / "pw"
    secret.write_text("s3cr3t-value\n")
    q = "?sslmode=verify-full&sslrootcert=/run/secrets/ca.pem"
    with pytest.raises(ConfigError, match="must not contain a password in production") as exc:
        validate_database_url(PG + q, None, env="production")
    assert "s3cr3t-value" not in str(exc.value)
    url = validate_database_url(PG.replace(":s3cr3t-value", "") + q, secret, env="production")
    assert url.password == "s3cr3t-value"
    assert validate_database_url(PG, None)  # development and tests keep the convenient form


@pytest.mark.parametrize("query, message", [
    ("?sslmode=require", "verify-full"),
    ("?sslmode=verify-ca&sslrootcert=/run/secrets/ca.pem", "verify-full"),
    ("?sslmode=verify-full", "sslrootcert"),
    ("?sslmode=verify-full&sslrootcert=relative/ca.pem", "absolute"),
])
def test_production_over_a_network_requires_verify_full_with_a_ca_file(query, message):
    with pytest.raises(ConfigError, match=message):
        validate_database_url("postgresql+psycopg://beanlog_app@db.internal:5432/beanlog" + query, None, env="production")


def test_loopback_production_may_stay_on_a_weaker_mode():
    assert validate_database_url("postgresql+psycopg://beanlog_app@127.0.0.1:5432/beanlog?sslmode=require", None, env="production")
