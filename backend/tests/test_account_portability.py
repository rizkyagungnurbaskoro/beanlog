"""Operator export and deletion of one account (Phase 8A), invite listing/revocation, unlock."""
import json
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from app.core.config import get_settings
from app.db.session import get_admin_session_factory, reset_db_state
from app.devtools import preview
from app.identity import admin, service
from app.ops import account_portability as portability
from app.photos import storage


@pytest.fixture
def seeded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    target = tmp_path / "preview"
    target.mkdir()
    monkeypatch.setenv("BEANLOG_DATA_DIR", str(target))
    monkeypatch.setenv("BEANLOG_DATABASE_URL", f"sqlite:///{target / 'beanlog.db'}")
    get_settings.cache_clear()
    reset_db_state()
    preview.init()
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")
    reset_db_state()
    preview.seed()
    fields = dict(line.split(": ", 1) for line in (target / preview.CREDENTIALS).read_text().splitlines() if ": " in line)
    return {"email": fields["email"], "dir": target, "db": target / "beanlog.db"}


def _count(db_path: Path, table: str, ws: int | None = None) -> int:
    con = sqlite3.connect(db_path)
    try:
        q = f"SELECT count(*) FROM {table}" + (f" WHERE workspace_id={ws}" if ws else "")
        return con.execute(q).fetchone()[0]
    finally:
        con.close()


def _other_workspace(seeded) -> int:
    """A second, populated workspace: another account with one coffee."""
    db = get_admin_session_factory()()
    try:
        service.create_account(db, "other@example.test", "a long unguessable pass", "Other")
    finally:
        db.close()
    con = sqlite3.connect(seeded["db"])
    try:
        return con.execute("SELECT id FROM workspace ORDER BY id DESC LIMIT 1").fetchone()[0]
    finally:
        con.close()


def test_export_contains_the_workspace_data_and_photos_and_no_secrets(seeded, tmp_path):
    db = get_admin_session_factory()()
    try:
        out = tmp_path / "export"
        result = portability.export_account(db, seeded["email"], out)
    finally:
        db.close()
    doc = json.loads((out / "export.json").read_text())
    assert doc["format"] == "beanlog-export-v1" and doc["account"]["email"] == seeded["email"]
    assert doc["tables"]["coffee"] and doc["tables"]["brew_session"] and doc["tables"]["inventory_event"]
    assert result.photos >= 1 and len(list((out / "photos").iterdir())) == result.photos
    blob = (out / "export.json").read_text()
    assert "password_hash" not in blob and "$argon2" not in blob and "token_hash" not in blob
    assert oct(out.stat().st_mode & 0o777) == "0o700" and oct((out / "export.json").stat().st_mode & 0o777) == "0o600"
    with pytest.raises(portability.PortabilityError):   # never overwrites
        db = get_admin_session_factory()()
        try:
            portability.export_account(db, seeded["email"], out)
        finally:
            db.close()


def test_delete_removes_everything_of_one_account_and_nothing_of_another(seeded):
    other_ws = _other_workspace(seeded)
    con = sqlite3.connect(seeded["db"])
    ws_a = con.execute("SELECT workspace_id FROM coffee LIMIT 1").fetchone()[0]
    triggers_before = sorted(r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='trigger'"))
    con.close()
    photo_files = [p for p in (seeded["dir"] / "photos").rglob("*") if p.is_file() and not p.parent.name.startswith(".")]
    assert photo_files

    db = get_admin_session_factory()()
    try:
        with pytest.raises(portability.PortabilityError):
            portability.delete_account(db, seeded["email"], confirm_email="wrong@example.test")
        dry = portability.delete_account(db, seeded["email"], confirm_email=seeded["email"], dry_run=True)
        assert dry.rows["coffee"] > 0 and _count(seeded["db"], "coffee", ws_a) > 0, "a dry run changes nothing"
        done = portability.delete_account(db, seeded["email"], confirm_email=seeded["email"])
    finally:
        db.close()
    assert done.rows["coffee"] == dry.rows["coffee"] and done.photos == len(photo_files)

    con = sqlite3.connect(seeded["db"])
    try:
        for table in ("coffee", "coffee_bag", "inventory_event", "brew_session", "coffee_photo", "recipe"):
            assert con.execute(f"SELECT count(*) FROM {table} WHERE workspace_id={ws_a}").fetchone()[0] == 0, table
        assert con.execute("SELECT count(*) FROM user_account WHERE email_normalized=?", (seeded["email"].lower(),)).fetchone()[0] == 0
        assert con.execute("SELECT count(*) FROM auth_session WHERE workspace_id=?", (ws_a,)).fetchone()[0] == 0
        assert con.execute("SELECT name FROM workspace WHERE id=?", (ws_a,)).fetchone()[0] == "deleted"
        assert con.execute("SELECT count(*) FROM user_account WHERE email_normalized='other@example.test'").fetchone()[0] == 1
        assert sorted(r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='trigger'")) == triggers_before, \
            "every protective trigger is back"
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("SELECT count(*) FROM auth_event WHERE event_type='account_deleted'").fetchone()[0] == 1
    finally:
        con.close()
    assert not any(p.exists() for p in photo_files)
    assert _other_workspace is not None and other_ws != ws_a


def test_the_delete_triggers_still_protect_after_a_purge(seeded):
    db = get_admin_session_factory()()
    try:
        portability.delete_account(db, seeded["email"], confirm_email=seeded["email"])
    finally:
        db.close()
    con = sqlite3.connect(seeded["db"])
    try:
        con.execute("PRAGMA foreign_keys=ON")
        with pytest.raises(sqlite3.DatabaseError):
            con.execute("DELETE FROM workspace")
    finally:
        con.close()


def test_invites_can_be_listed_and_revoked_and_a_revoked_code_is_refused(seeded, monkeypatch):
    monkeypatch.setenv("BEANLOG_REGISTRATION", "invite")
    get_settings.cache_clear()
    db = get_admin_session_factory()()
    try:
        code = service.create_invite(db, "for Sam", timedelta(days=3))
        keep = service.create_invite(db, "for Lee", timedelta(days=3))
        rows = service.list_invites(db)
        db.rollback()   # a read ends before the next write (each CLI command is its own session)
        assert [r["state"] for r in rows] == ["open", "open"] and "for Sam" in [r["note"] for r in rows]
        assert code not in json.dumps(rows, default=str), "the code itself is never listed"
        first = rows[0]["id"]
        service.revoke_invite(db, first)
        assert [r["state"] for r in service.list_invites(db)] == ["revoked", "open"]
        db.rollback()
        with pytest.raises(service.AppError):
            service.register(db, email="sam@example.test", password="a long unguessable pass", invite_code=code,
                             display_name=None, client_addr="127.0.0.1")
        service.register(db, email="lee@example.test", password="a long unguessable pass", invite_code=keep,
                         display_name=None, client_addr="127.0.0.1")
        with pytest.raises(service.AppError):   # a used invite cannot be revoked
            service.revoke_invite(db, rows[1]["id"])
    finally:
        db.close()


def test_unlock_clears_a_locked_account(seeded):
    from app.db.session import get_session_factory

    db = get_session_factory()()
    try:
        for _ in range(service.LOGIN_ACCOUNT_LIMIT):
            with pytest.raises(service.AppError):
                service.login(db, email=seeded["email"], password="wrong wrong wrong", client="web", device_label=None, client_addr="10.0.0.9")
        with pytest.raises(service.TooManyAttempts):
            service.login(db, email=seeded["email"], password="wrong wrong wrong", client="web", device_label=None, client_addr="10.0.0.9")
        with get_admin_session_factory()() as operator:
            service.unlock_account(operator, seeded["email"])
        with pytest.raises(service.AppError) as e:
            service.login(db, email=seeded["email"], password="wrong wrong wrong", client="web", device_label=None, client_addr="10.0.0.8")
        assert not isinstance(e.value, service.TooManyAttempts)
    finally:
        db.close()


def test_cli_prints_counts_only(seeded, capsys):
    assert admin.main(["delete-account", "--email", seeded["email"], "--confirm-email", seeded["email"], "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Would delete") and seeded["email"] not in out
