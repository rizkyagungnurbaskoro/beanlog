import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core import config
from app.core.config import BACKEND_DIR, ConfigError, Settings, get_settings
from app.db.session import get_engine, is_engine_initialized, reset_db_state


def build(**env):
    """Build Settings from exactly the given env, ignoring any .env file."""
    return Settings(_env_file=None, **env)


def test_default_data_dir_is_backend_data_and_cwd_independent(monkeypatch, tmp_path):
    expected = Path(config.__file__).resolve().parents[2] / "data"
    assert config.DEFAULT_DATA_DIR == expected == BACKEND_DIR / "data"
    monkeypatch.chdir(tmp_path)
    assert config.DEFAULT_DATA_DIR == expected
    assert config.DEFAULT_DATA_DIR.is_absolute()


def test_default_dir_auto_created(monkeypatch, tmp_path):
    default = tmp_path / "newdefault" / "data"
    monkeypatch.setattr(config, "DEFAULT_DATA_DIR", default)
    monkeypatch.delenv("BEANLOG_DATA_DIR")
    monkeypatch.delenv("BEANLOG_DATABASE_URL")
    s = build()
    assert not default.exists()
    assert s.resolved_data_dir == default
    assert default.is_dir()
    assert s.resolved_database_url == f"sqlite:///{default / 'beanlog.db'}"
    assert not (default / "beanlog.db").exists()


def test_default_env_is_development(monkeypatch):
    monkeypatch.delenv("BEANLOG_ENV", raising=False)
    assert build().env == "development"


def test_env_from_environment(monkeypatch):
    monkeypatch.setenv("BEANLOG_ENV", "production")
    assert build().env == "production"


def test_invalid_env_rejected(monkeypatch):
    monkeypatch.setenv("BEANLOG_ENV", "bogus")
    with pytest.raises(ValidationError):
        build()


def test_data_dir_builds_url(monkeypatch, tmp_path):
    monkeypatch.delenv("BEANLOG_DATABASE_URL")
    s = build()
    assert s.resolved_database_url == f"sqlite:///{tmp_path / 'data' / 'beanlog.db'}"


@pytest.mark.sqlite_only("asserts the default SQLite file URL set by the fixture; PostgreSQL URL validation: tests/test_pg_config.py")
def test_database_url_takes_precedence_over_data_dir(tmp_path):
    s = build()  # fixture sets both
    assert s.resolved_database_url == f"sqlite:///{tmp_path / 'data' / 'test.db'}"


@pytest.mark.sqlite_only("asserts the default SQLite file URL set by the fixture; PostgreSQL URL validation: tests/test_pg_config.py")
def test_real_env_beats_dotenv_file(monkeypatch, tmp_path):
    envfile = tmp_path / "x.env"
    envfile.write_text("BEANLOG_ENV=production\nBEANLOG_DATABASE_URL=sqlite:////from/dotenv.db\n")
    monkeypatch.setenv("BEANLOG_ENV", "test")
    s = Settings(_env_file=envfile)
    assert s.env == "test"  # env var wins
    assert s.database_url and "test.db" in s.database_url  # fixture env var wins
    monkeypatch.delenv("BEANLOG_ENV")
    assert Settings(_env_file=envfile).env == "production"  # .env used when no env var


def test_relative_data_dir_rejected(monkeypatch):
    monkeypatch.delenv("BEANLOG_DATABASE_URL")
    monkeypatch.setenv("BEANLOG_DATA_DIR", "relative/dir")
    with pytest.raises(ConfigError, match="absolute"):
        _ = build().resolved_data_dir


def test_missing_data_dir_rejected(monkeypatch, tmp_path):
    monkeypatch.setenv("BEANLOG_DATA_DIR", str(tmp_path / "nope"))
    with pytest.raises(ConfigError, match="existing directory"):
        _ = build().resolved_data_dir
    assert not (tmp_path / "nope").exists()  # explicit dir never created


def test_data_dir_is_file_rejected(monkeypatch, tmp_path):
    f = tmp_path / "afile"
    f.write_text("x")
    monkeypatch.setenv("BEANLOG_DATA_DIR", str(f))
    with pytest.raises(ConfigError):
        _ = build().resolved_data_dir


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_unwritable_data_dir_rejected(monkeypatch, tmp_path):
    d = tmp_path / "ro"
    d.mkdir()
    d.chmod(0o500)
    try:
        monkeypatch.setenv("BEANLOG_DATA_DIR", str(d))
        with pytest.raises(ConfigError, match="not writable"):
            _ = build().resolved_data_dir
    finally:
        d.chmod(stat.S_IRWXU)


@pytest.mark.parametrize(
    "url",
    [
        "sqlite:///relative/path.db",
        "sqlite:///:memory:",
        "sqlite://",
        "postgresql://u:secret@h/db",
        "sqlite+aiosqlite:////abs/x.db",
        "not a url at all",
    ],
)
def test_invalid_database_urls_rejected(monkeypatch, url):
    monkeypatch.setenv("BEANLOG_DATABASE_URL", url)
    with pytest.raises(ConfigError) as exc:
        _ = build().resolved_database_url
    assert "secret" not in str(exc.value)


def test_import_is_lazy_no_engine_no_file(tmp_path):
    db = tmp_path / "data" / "test.db"
    assert not is_engine_initialized()
    assert not db.exists()
    get_engine()
    assert is_engine_initialized()


def test_fresh_import_creates_no_files(tmp_path):
    code = (
        "import app.main, app.db.session as s\n"
        "from app.core.config import get_settings\n"
        "assert get_settings.cache_info().currsize == 0\n"
        "assert not s.is_engine_initialized()\n"
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith("BEANLOG_")}
    env["BEANLOG_DATA_DIR"] = str(tmp_path / "data")
    (tmp_path / "data").mkdir(exist_ok=True)
    subprocess.run(
        [sys.executable, "-c", code], cwd=BACKEND_DIR, env=env, check=True
    )
    assert list((tmp_path / "data").iterdir()) == []


def test_get_settings_is_cached():
    assert get_settings() is get_settings()
    reset_db_state()
