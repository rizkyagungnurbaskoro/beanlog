"""Production startup gate: mount, permissions, schema and the explicit migration flag."""

import sqlite3
from pathlib import Path

import pytest
from alembic import command

from app.core.config import get_settings
from app.ops import preflight
from app.ops.preflight import FAILED_MARKER, PreflightError, is_mount_point, run
from app.ops.readiness import check_ready
from app.ops.schema import SchemaState, alembic_config, expected_head, schema_state

PREVIOUS = "e3a9d7c41f58"  # photos revision, one before the sensory journal head


@pytest.fixture
def vol(tmp_path, monkeypatch):
    """A production-like data directory that mountinfo reports as a mount."""
    data = tmp_path / "vol"
    data.mkdir()
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(f"1 0 0:1 / {data.resolve()} rw - ext4 /dev/x rw\n")
    monkeypatch.setenv("BEANLOG_ENV", "production")
    monkeypatch.setenv("BEANLOG_DATA_DIR", str(data))
    monkeypatch.setenv("BEANLOG_DATABASE_URL", f"sqlite:///{data / 'beanlog.db'}")
    monkeypatch.setenv("BEANLOG_TIMEZONE", "Asia/Jakarta")
    monkeypatch.setattr(preflight.os, "geteuid", lambda: 10001)  # independent of the runner's uid
    get_settings.cache_clear()
    return data, str(mountinfo)


def _go(vol, migrate=False):
    data, mountinfo = vol
    run({"BEANLOG_MIGRATE": "1"} if migrate else {}, mountinfo)


def _upgrade(to):
    cfg = alembic_config()
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, to)
    get_settings.cache_clear()


def test_mount_point_detection_handles_escapes(tmp_path):
    d = tmp_path / "a b"
    d.mkdir()
    info = f"1 0 0:1 / {str(d.resolve()).replace(' ', chr(92) + '040')} rw - ext4 x rw\n"
    assert is_mount_point(d, info)
    assert not is_mount_point(tmp_path, info)


def test_refuses_outside_production(vol, monkeypatch):
    monkeypatch.setenv("BEANLOG_ENV", "development")
    with pytest.raises(PreflightError, match="production"):
        _go(vol)


def test_refuses_root(vol, monkeypatch):
    monkeypatch.setattr(preflight.os, "geteuid", lambda: 0)
    with pytest.raises(PreflightError, match="root"):
        _go(vol)


def test_refuses_unmounted_data_dir(vol, tmp_path):
    empty = tmp_path / "nomount"
    empty.write_text("")
    with pytest.raises(PreflightError, match="not a mounted volume"):
        run({}, str(empty))


def test_refuses_database_outside_data_dir(vol, monkeypatch, tmp_path):
    monkeypatch.setenv("BEANLOG_DATABASE_URL", f"sqlite:///{tmp_path / 'elsewhere.db'}")
    get_settings.cache_clear()
    with pytest.raises(PreflightError, match="share one volume"):
        _go(vol)


def test_refuses_invalid_timezone(vol, monkeypatch):
    monkeypatch.setenv("BEANLOG_TIMEZONE", "Nowhere/Land")
    get_settings.cache_clear()
    with pytest.raises(PreflightError, match="invalid configuration"):
        _go(vol)


def test_normal_mode_never_creates_or_migrates(vol):
    data, _ = vol
    with pytest.raises(PreflightError, match="BEANLOG_MIGRATE=1"):
        _go(vol)
    assert not (data / "beanlog.db").exists()


def test_migrate_initialises_empty_volume_then_normal_mode_passes(vol):
    data, _ = vol
    _go(vol, migrate=True)
    state, rev = schema_state(data / "beanlog.db")
    assert (state, rev) == (SchemaState.CURRENT, expected_head())
    assert (data / "photos").is_dir()
    get_settings.cache_clear()
    _go(vol)  # no flag: validates only


def test_migrate_refuses_nonempty_directory_without_database(vol):
    data, _ = vol
    (data / "stray.txt").write_text("x")
    with pytest.raises(PreflightError, match="not empty"):
        _go(vol, migrate=True)
    assert not (data / "beanlog.db").exists()


def test_behind_database_needs_flag_and_gets_a_copy(vol):
    data, _ = vol
    _upgrade(PREVIOUS)
    with pytest.raises(PreflightError, match="behind"):
        _go(vol)
    assert schema_state(data / "beanlog.db")[1] == PREVIOUS  # untouched
    get_settings.cache_clear()
    _go(vol, migrate=True)
    assert schema_state(data / "beanlog.db")[0] is SchemaState.CURRENT
    copies = list((data / "backups").glob(f"pre-migrate-{PREVIOUS}-*.db"))
    assert len(copies) == 1
    assert sqlite3.connect(copies[0]).execute("SELECT version_num FROM alembic_version").fetchone()[0] == PREVIOUS


@pytest.mark.parametrize("migrate", [False, True])
def test_unknown_revision_is_refused(vol, migrate):
    data, _ = vol
    conn = sqlite3.connect(data / "beanlog.db")
    conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
    conn.execute("INSERT INTO alembic_version VALUES ('ffffffffffff')")
    conn.commit()
    conn.close()
    with pytest.raises(PreflightError, match="unknown"):
        _go(vol, migrate=migrate)
    assert not (data / FAILED_MARKER).exists()


def test_unversioned_database_is_refused(vol):
    data, _ = vol
    conn = sqlite3.connect(data / "beanlog.db")
    conn.execute("CREATE TABLE other (id INTEGER)")
    conn.commit()
    conn.close()
    with pytest.raises(PreflightError, match="unversioned"):
        _go(vol, migrate=True)


def test_failed_migration_blocks_every_later_start(vol, monkeypatch):
    data, _ = vol
    _upgrade(PREVIOUS)

    def boom(*_a, **_k):
        raise RuntimeError("SECRET-DETAIL")

    real = preflight.command.upgrade
    monkeypatch.setattr(preflight.command, "upgrade", boom)
    with pytest.raises(PreflightError, match="migration failed") as info:
        _go(vol, migrate=True)
    assert "SECRET-DETAIL" not in str(info.value)
    assert (data / FAILED_MARKER).exists()
    monkeypatch.setattr(preflight.command, "upgrade", real)
    with pytest.raises(PreflightError, match="previous migration failed"):
        _go(vol, migrate=True)




def test_production_readiness_requires_head_and_never_creates_database(vol):
    data, _ = vol
    assert check_ready() is False
    assert not (data / "beanlog.db").exists()
    _upgrade(PREVIOUS)
    assert check_ready() is False
    _upgrade("head")
    assert check_ready() is True


def test_photos_directory_is_recreated_when_missing(vol):
    data, _ = vol
    _go(vol, migrate=True)
    (data / "photos").rmdir()
    get_settings.cache_clear()
    _go(vol)
    assert (data / "photos").is_dir()


def test_corrupt_database_exits_cleanly_without_traceback(vol, capsys):
    data, mountinfo = vol
    (data / "beanlog.db").write_bytes(b"this is not a sqlite database" * 50)
    import os

    os.environ["BEANLOG_MIGRATE"] = ""
    try:
        code = preflight.main(mountinfo_path=mountinfo)
    finally:
        os.environ.pop("BEANLOG_MIGRATE", None)
    err = capsys.readouterr().err
    assert code == 1 and "Traceback" not in err
