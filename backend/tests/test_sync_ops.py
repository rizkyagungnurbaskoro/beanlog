"""Sync operations policy: restore expires cursors, tombstone compaction (Phase 7C)."""

import time
from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import get_settings
from app.ops import sync_compact
from tests import dbraw
from tests.helpers import make_coffee
from tests.sync_helpers import S, drain


def _url() -> str:
    s = get_settings()
    return s.resolved_admin_database_url if dbraw.is_pg() else s.resolved_database_url


def test_compaction_purges_old_tombstones_and_expires_older_cursors(api):
    keep = make_coffee(api, name="Keep")
    gone = make_coffee(api, name="Gone")
    _, old_cursor, _ = drain(api)
    assert api.delete(f"/api/v1/coffees/{gone['id']}").status_code == 204
    _, fresh_cursor, _ = drain(api)
    future = datetime.now(timezone.utc) + timedelta(days=200)
    dry = sync_compact.run(_url(), days=180, dry_run=True, now=future)
    assert sum(w["tombstones_purged"] for w in dry["workspaces"].values()) == 1
    assert dbraw.read("SELECT count(*) FROM sync_change WHERE deleted=1")[0][0] == 1
    sync_compact.run(_url(), days=180, now=future)
    assert dbraw.read("SELECT count(*) FROM sync_change WHERE deleted=1")[0][0] == 0
    r = api.get(f"{S}/changes", params={"cursor": old_cursor})
    assert r.status_code == 410 and r.json()["code"] == "cursor_expired"
    assert api.get(f"{S}/changes", params={"cursor": fresh_cursor}).status_code == 200
    changes, _, _ = drain(api)  # bootstrap still works and still has the live coffee
    assert [c["data"]["name"] for c in changes if c["type"] == "coffee"] == ["Keep"]
    assert sync_compact.run(_url(), days=180, now=datetime.now(timezone.utc))["workspaces"] == {}
    _ = keep


def test_compaction_refuses_zero_retention():
    with pytest.raises(ValueError):
        sync_compact.run("sqlite://", days=0)


def test_pg_options_default_to_the_database_timeouts_and_refuse_unbounded_waits():
    s = get_settings()
    opts = sync_compact._pg_options(None, None)
    assert f"-c lock_timeout={s.db_lock_timeout_ms}" in opts
    assert f"-c statement_timeout={s.db_statement_timeout_ms}" in opts
    assert "-c lock_timeout=250 " in sync_compact._pg_options(250, None)
    for bad in (0, -1):  # 0 means "wait forever" in PostgreSQL
        with pytest.raises(ValueError):
            sync_compact._pg_options(bad, None)
        with pytest.raises(ValueError):
            sync_compact._pg_options(None, bad)


@pytest.mark.parametrize("field, option, keyword", [
    ("db_lock_timeout_ms", "lock_timeout", "lock_timeout_ms"),
    ("db_statement_timeout_ms", "statement_timeout", "statement_timeout_ms"),
])
def test_timeout_overrides_accept_exactly_what_the_settings_accept(field, option, keyword):
    from pydantic import ValidationError

    from app.core.config import Settings

    low, high = sync_compact.timeout_bounds(field)
    for ok in (low, high):
        Settings(**{field: ok})  # the settings model takes the boundary value ...
        assert f"-c {option}={ok}" in sync_compact._pg_options(**{keyword: ok})  # ... and so does the tool
    for bad in (low - 1, high + 1):
        with pytest.raises(ValidationError):
            Settings(**{field: bad})  # the settings model refuses the value just outside ...
        with pytest.raises(ValueError, match=rf"between {low} and {high} ms"):
            sync_compact._pg_options(**{keyword: bad})  # ... and so does the tool


@pytest.mark.parametrize("flag, value", [
    ("--lock-timeout-ms", "99"), ("--lock-timeout-ms", "600001"), ("--lock-timeout-ms", "0"), ("--lock-timeout-ms", "abc"),
    ("--statement-timeout-ms", "99"), ("--statement-timeout-ms", "600001"), ("--statement-timeout-ms", "1.5"),
])
def test_cli_rejects_a_timeout_outside_the_settings_range_before_touching_the_database(monkeypatch, capsys, flag, value):
    monkeypatch.setattr(sync_compact, "run", lambda *_a, **_k: pytest.fail("run() must not be reached"))
    with pytest.raises(SystemExit) as stop:
        sync_compact.main([flag, value])
    assert stop.value.code == 2
    assert flag.lstrip("-").split("-")[0] in capsys.readouterr().err  # the message names the option


@pytest.mark.parametrize("sqlstate, expected", [("55P03", 2), ("57014", 2)])
def test_cli_reports_a_database_timeout_as_exit_2_and_leaves_other_errors_alone(monkeypatch, capsys, sqlstate, expected):
    from sqlalchemy.exc import OperationalError

    class _Orig(Exception):
        pass

    def _boom(*_a, **_k):
        err = _Orig("timeout")
        err.sqlstate = sqlstate
        raise OperationalError("DELETE ...", {}, err)

    monkeypatch.setattr(sync_compact, "run", _boom)
    assert sync_compact.main(["--days", "180"]) == expected
    assert "nothing was purged" in capsys.readouterr().err

    other = _Orig("connection refused")
    other.sqlstate = "08006"
    monkeypatch.setattr(sync_compact, "run", lambda *_a, **_k: (_ for _ in ()).throw(OperationalError("x", {}, other)))
    with pytest.raises(OperationalError):
        sync_compact.main(["--days", "180"])


@pytest.mark.postgresql_only("lock_timeout is a PostgreSQL setting; SQLite has its own busy timeout")
def test_compaction_gives_up_when_a_writer_holds_the_workspace_counter_and_purges_nothing(api):
    from sqlalchemy.exc import OperationalError

    gone = make_coffee(api, name="Gone")
    assert api.delete(f"/api/v1/coffees/{gone['id']}").status_code == 204
    future = datetime.now(timezone.utc) + timedelta(days=200)
    floor_before = dbraw.read("SELECT floor_rev FROM sync_workspace_state")
    holder = dbraw.raw(role="owner")  # a writer in the middle of its transaction
    try:
        holder.execute("UPDATE sync_workspace_state SET last_rev = last_rev")  # takes the row locks
        started = time.monotonic()
        with pytest.raises(OperationalError) as caught:
            sync_compact.run(_url(), days=180, now=future, lock_timeout_ms=300)
        waited = time.monotonic() - started
        assert getattr(caught.value.orig, "sqlstate", None) == "55P03"  # lock_not_available
        assert waited < 10  # bounded by the timeout, not by the holder
    finally:
        holder.rollback()
        holder.con.close()
    assert dbraw.read("SELECT count(*) FROM sync_change WHERE deleted = 1")[0][0] == 1  # nothing purged
    assert dbraw.read("SELECT floor_rev FROM sync_workspace_state") == floor_before  # no floor raised
    # Once the writer is gone the same call succeeds.
    done = sync_compact.run(_url(), days=180, now=future, lock_timeout_ms=300)
    assert sum(w["tombstones_purged"] for w in done["workspaces"].values()) == 1


@pytest.mark.postgresql_only("statement_timeout and transactional rollback are PostgreSQL mechanics")
def test_statement_timeout_exits_2_and_rolls_back_an_earlier_workspace_purge(api, monkeypatch, capsys):
    from tests.auth_helpers import authed_client, workspace_id_of

    gone = make_coffee(api, name="First workspace tombstone")
    assert api.delete(f"/api/v1/coffees/{gone['id']}").status_code == 204
    with authed_client() as other:
        other_gone = make_coffee(other, name="Later workspace tombstone")
        assert other.delete(f"/api/v1/coffees/{other_gone['id']}").status_code == 204
        other_workspace = workspace_id_of(other.account_email)
    assert other_workspace != 1

    # The second deleted row belongs to the later workspace, whichever workspace the
    # GROUP BY returns first. Sleeping there proves the first DELETE is rolled back too.
    con = dbraw.raw(role="owner")
    try:
        con.execute("CREATE SEQUENCE public.sync_compact_timeout_sequence")
        con.execute("""
            CREATE FUNCTION public.sync_compact_timeout_on_second_delete()
            RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
            SET search_path = pg_catalog, public AS $$
            BEGIN
                IF nextval('public.sync_compact_timeout_sequence') = 2 THEN
                    PERFORM pg_sleep(1);
                END IF;
                RETURN OLD;
            END;
            $$
        """)
        con.execute("""
            CREATE TRIGGER sync_compact_timeout_on_second_delete
            BEFORE DELETE ON public.sync_change FOR EACH ROW
            EXECUTE FUNCTION public.sync_compact_timeout_on_second_delete()
        """)
        con.commit()
    finally:
        con.close()

    floor_before = dbraw.read("SELECT workspace_id, floor_rev FROM sync_workspace_state ORDER BY workspace_id")
    future = datetime.now(timezone.utc) + timedelta(days=200)
    real_run = sync_compact.run

    def run_at_future(url, days, dry_run, **kwargs):
        return real_run(url, days, dry_run, now=future, **kwargs)

    monkeypatch.setattr(sync_compact, "run", run_at_future)
    assert sync_compact.main(["--statement-timeout-ms", "100"]) == 2
    assert "nothing was purged" in capsys.readouterr().err
    owner = dbraw.raw(role="owner")
    try:
        # Sequence increments survive rollback: 2 proves the first DELETE completed
        # and the second workspace's trigger raised the statement timeout.
        assert owner.execute("SELECT last_value FROM public.sync_compact_timeout_sequence").fetchone()[0] == 2
    finally:
        owner.close()
    tombstones = dbraw.read(
        "SELECT workspace_id, count(*) FROM sync_change WHERE deleted = 1 GROUP BY workspace_id"
    )
    assert dict(tombstones) == {1: 1, other_workspace: 1}
    assert dbraw.read("SELECT workspace_id, floor_rev FROM sync_workspace_state ORDER BY workspace_id") == floor_before


@pytest.mark.sqlite_only("SQLite file restore path; PostgreSQL: pg_post_restore (test_pg_backup)")
def test_restore_rotation_expires_every_cursor(api):
    from pathlib import Path

    from app.ops.backup import rotate_sync_epochs

    make_coffee(api)
    _, cursor, _ = drain(api)
    path = Path(get_settings().resolved_database_url.removeprefix("sqlite:///"))
    assert rotate_sync_epochs(path) == 1
    r = api.get(f"{S}/changes", params={"cursor": cursor})
    assert r.status_code == 410 and r.json()["code"] == "cursor_expired"
    changes, _, _ = drain(api)
    assert changes  # a fresh bootstrap works


def test_cursor_of_future_revision_expires(api):
    make_coffee(api)
    _, cursor, _ = drain(api)
    con = dbraw.raw(role="owner")
    con.execute("UPDATE sync_workspace_state SET last_rev = last_rev - 1")
    con.commit()
    con.close()
    assert api.get(f"{S}/changes", params={"cursor": cursor}).status_code == 410
