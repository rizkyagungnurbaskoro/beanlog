"""The engine-level workspace guard (app/db/ownership.check_statement), tested directly."""

import re
from pathlib import Path

import pytest

from app.db.ownership import WorkspaceContextError, check_statement

BOUND = {"beanlog_workspace": 7}
UNBOUND = {"beanlog_unbound": True}


@pytest.mark.parametrize("sql,params", [
    ("SELECT coffee.id FROM coffee WHERE coffee.workspace_id = ?", (7,)),
    ("SELECT c.id FROM coffee AS c JOIN roaster ON roaster.id = c.roaster_id "
     "AND roaster.workspace_id = ? WHERE c.workspace_id = ?", (7, 7)),
    ("UPDATE coffee SET name=? WHERE coffee.id = ? AND coffee.workspace_id = ?", ("x", 1, 7)),
    ("INSERT INTO roaster (workspace_id, name) VALUES (?, ?)", (7, "x")),
    ("SELECT 1 FROM workspace WHERE workspace.id = ?", (3,)),  # not an owned table
])
def test_accepts_scoped_statements(sql, params):
    check_statement(sql, BOUND, params)


@pytest.mark.parametrize("sql,params,why", [
    ("SELECT coffee.id FROM coffee", (), "no predicate"),
    ("SELECT coffee.id FROM coffee WHERE coffee.workspace_id = ?", (8,), "another workspace's id"),
    ("SELECT coffee.id FROM coffee WHERE coffee.workspace_id = roaster.workspace_id", (7,), "column comparison only"),
    ("SELECT roaster.id FROM roaster, coffee WHERE roaster.workspace_id = ?", (7,), "second comma-joined table"),
    ("SELECT r.id FROM roaster AS r, coffee AS c WHERE r.workspace_id = ?", (7,), "aliased comma join"),
    ("UPDATE coffee SET name=? WHERE coffee.id = ?", ("x", 1), "unscoped update"),
    ("INSERT INTO roaster (name) VALUES (?)", ("x",), "insert without workspace"),
])
def test_refuses_unscoped_statements(sql, params, why):
    with pytest.raises(WorkspaceContextError):
        check_statement(sql, BOUND, params)


def test_unbound_sessions_cannot_touch_owned_tables():
    with pytest.raises(WorkspaceContextError):
        check_statement("SELECT coffee.id FROM coffee WHERE coffee.workspace_id = ?", UNBOUND, (7,))
    check_statement("SELECT user_account.id FROM user_account", UNBOUND, ())
    check_statement("SELECT coffee.id FROM coffee", {}, ())  # system / untagged: not this guard's job


def test_product_code_never_bypasses_the_guard():
    """Raw connection SQL fires no ORM event, so the guard cannot see it. Only the
    transaction plumbing in app/db/session.py may issue it."""
    app = Path(__file__).resolve().parents[1] / "app"
    pattern = re.compile(r"exec_driver_sql|\.connection\(\)\s*\.\s*execute|\bsa\.text\(|(?<![\w.])text\(")
    offenders = []
    for path in app.rglob("*.py"):
        rel = path.relative_to(app).as_posix()
        # models: DDL only; devtools/pgdev.py: creates/drops disposable databases and roles
        # with an administrator URL, never touches tenant rows (Phase 7B).
        if rel in {"db/session.py", "db/ownership.py", "devtools/pgdev.py"} or rel.startswith("ops/") or rel.endswith("models.py"):
            continue
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if pattern.search(line) and not line.lstrip().startswith("#"):
                offenders.append(f"{rel}:{n}: {line.strip()}")
    assert offenders == []
