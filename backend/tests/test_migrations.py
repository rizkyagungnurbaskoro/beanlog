import logging
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND = Path(__file__).resolve().parents[1]
INI = BACKEND / "alembic.ini"


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "mig.db"


@pytest.fixture
def cfg(db_path):
    c = Config(str(INI))
    c.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    c.attributes["configure_logger"] = False  # keep the test process's logging intact
    return c


def head(cfg):
    return ScriptDirectory.from_config(cfg).get_current_head()


def versions(db_path):
    if not db_path.exists():
        return None
    con = sqlite3.connect(db_path)
    try:
        try:
            return [r[0] for r in con.execute("SELECT version_num FROM alembic_version")]
        except sqlite3.OperationalError:
            return None
    finally:
        con.close()


def test_single_head_and_script_location(cfg):
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1
    assert Path(script.dir).resolve() == (BACKEND / "alembic").resolve()


def test_ini_has_no_hardcoded_url():
    for line in INI.read_text().splitlines():
        s = line.strip()
        assert not (s.startswith("sqlalchemy.url") and not s.startswith("#"))


def tables(db_path):
    con = sqlite3.connect(db_path)
    try:
        return {
            r[0]
            for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
    finally:
        con.close()


def test_baseline_creates_no_application_tables(cfg, db_path):
    assert ScriptDirectory.from_config(cfg).get_revision(head(cfg)).down_revision is None
    command.upgrade(cfg, "head")
    assert tables(db_path) == {"alembic_version"}
    command.downgrade(cfg, "base")
    assert tables(db_path) <= {"alembic_version"}


def test_in_process_migration_leaves_logging_untouched(cfg):
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    command.upgrade(cfg, "head")
    assert root.handlers == handlers
    assert root.level == level


def test_upgrade_downgrade_cycle(cfg, db_path):
    h = head(cfg)
    assert versions(db_path) is None
    command.upgrade(cfg, "head")
    assert versions(db_path) == [h]
    command.upgrade(cfg, "head")  # idempotent
    assert versions(db_path) == [h]
    command.current(cfg)
    command.downgrade(cfg, "base")
    assert versions(db_path) in ([], None)
    command.upgrade(cfg, "head")
    assert versions(db_path) == [h]


def test_upgrade_via_env_only(db_path, monkeypatch):
    monkeypatch.setenv("BEANLOG_DATABASE_URL", f"sqlite:///{db_path}")
    from app.core.config import get_settings

    get_settings.cache_clear()
    c = Config(str(INI))
    c.attributes["configure_logger"] = False
    assert not c.get_main_option("sqlalchemy.url")
    command.upgrade(c, "head")
    assert versions(db_path) == [head(c)]


def test_cwd_independent(cfg, db_path, tmp_path, monkeypatch):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    command.upgrade(cfg, "head")
    assert versions(db_path) == [head(cfg)]
