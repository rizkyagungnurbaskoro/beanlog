"""Coordinated database + photograph backup and restore."""

import sqlite3

import pytest
from alembic import command

from app.core.config import get_settings
from app.ops.backup import BackupError, backup, restore, verify_backup
from app.ops.schema import SchemaState, alembic_config, schema_state

pytestmark = pytest.mark.sqlite_only("SQLite file backup/restore (app.ops.backup); PostgreSQL uses pg_dump/pg_restore: tests/test_pg_backup.py")


@pytest.fixture
def data(tmp_path):
    root = tmp_path / "data"
    (root / "photos").mkdir(parents=True)
    cfg = alembic_config()
    cfg.attributes["configure_logger"] = False
    import os

    os.environ["BEANLOG_DATABASE_URL"] = f"sqlite:///{root / 'beanlog.db'}"
    get_settings.cache_clear()
    command.upgrade(cfg, "head")
    (root / "photos" / ("a" * 32 + ".png")).write_bytes(b"PNGDATA-1")
    return root


def test_backup_then_restore_into_empty_directory(data, tmp_path):
    out = backup(data, tmp_path / "backups", image="sha256:abc")
    meta = verify_backup(out)
    assert meta["schema_revision"] and meta["image"] == "sha256:abc" and meta["photo_files"] == 1
    target = tmp_path / "restore"
    target.mkdir()
    result = restore(out, target, require_mount=False)
    assert result["restored_schema_state"] == SchemaState.CURRENT.value
    assert (target / "photos" / ("a" * 32 + ".png")).read_bytes() == b"PNGDATA-1"
    assert schema_state(target / "beanlog.db")[0] is SchemaState.CURRENT


def test_restore_refuses_non_empty_destination(data, tmp_path):
    out = backup(data, tmp_path / "b")
    with pytest.raises(BackupError, match="not empty"):
        restore(out, data, require_mount=False)


def test_restore_requires_a_mount_by_default(data, tmp_path):
    out = backup(data, tmp_path / "b")
    empty = tmp_path / "e"
    empty.mkdir()
    with pytest.raises(BackupError, match="mount"):
        restore(out, empty)


def test_tampered_backup_is_rejected(data, tmp_path):
    out = backup(data, tmp_path / "b")
    (out / "photos" / ("a" * 32 + ".png")).write_bytes(b"tampered")
    with pytest.raises(BackupError, match="checksum mismatch"):
        verify_backup(out)


def test_backup_refuses_journal_and_missing_database(data, tmp_path):
    (data / "beanlog.db-journal").write_bytes(b"x")
    with pytest.raises(BackupError, match="journal"):
        backup(data, tmp_path / "b")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(BackupError, match="nothing to back up"):
        backup(empty, tmp_path / "b")


def test_backup_skips_incoming_and_never_modifies_source(data, tmp_path):
    (data / "photos" / ".incoming").mkdir()
    (data / "photos" / ".incoming" / "partial").write_bytes(b"x")
    before = (data / "beanlog.db").stat().st_mtime_ns
    out = backup(data, tmp_path / "b")
    assert not (out / "photos" / ".incoming").exists()
    assert (data / "beanlog.db").stat().st_mtime_ns == before


def test_restored_invites_and_recovery_tokens_have_clock_margin(data, tmp_path):
    from contextlib import closing
    from app.db.session import get_admin_session_factory, reset_db_state
    from app.identity import service
    from tests.auth_helpers import new_account

    email = new_account()
    with get_admin_session_factory()() as db:
        service.create_invite(db)
        service.issue_recovery(db, email)
    reset_db_state()
    out = backup(data, tmp_path / "backups")
    target = tmp_path / "restore"
    target.mkdir()
    restore(out, target, require_mount=False)
    for root, expected in ((data, 0), (target, 1)):
        with closing(sqlite3.connect(root / "beanlog.db")) as con:
            for table in ("registration_invite", "recovery_token"):
                assert con.execute(
                    f"SELECT expires_at <= datetime('now', '-59 seconds') FROM {table} WHERE used_at IS NULL"
                ).fetchall() == [(expected,)]
