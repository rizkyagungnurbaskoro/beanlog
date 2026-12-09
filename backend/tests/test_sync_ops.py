"""Sync operations policy: restore expires cursors, tombstone compaction (Phase 7C)."""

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
