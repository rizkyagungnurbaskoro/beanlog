"""Change feed, bootstrap, metadata and acknowledgements (docs/sync.md section 3).

Correctness argument (no skipped committed change):

1. Every change of a workspace is recorded by a trigger that first upserts the
   workspace's ``sync_workspace_state`` row (``last_rev + 1``). That row stays locked
   until the writing transaction ends, so a second writer of the same workspace cannot
   obtain a revision before the first has committed or rolled back (a rollback undoes
   its revision as well). Revisions therefore become visible in strictly increasing
   order, without gaps between visible ones: whenever revision n is visible, every
   revision below n that still exists is visible too.
2. A page is read in ONE snapshot (SQLite: a deferred ``BEGIN`` holds a shared lock;
   PostgreSQL: REPEATABLE READ, read-only), including the state row, so the page, the
   entity data and ``server_rev`` agree with each other.
3. The next cursor is the highest revision read (or ``server_rev`` of the same
   snapshot when the page is the last), never a revision that snapshot could not see.
4. An entity changed again moves to a higher revision (one row per entity), so it is
   delivered again later; nothing below the cursor can change any more. That includes
   deletion: an entity delivered on one bootstrap page and deleted before the next has a
   tombstone above the cursor, so only the FIRST page (cursor 0) may omit tombstones.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.db.ownership import bound_workspace
from app.db.session import read_snapshot, write_transaction
from app.identity.service import Principal
from app.sync import cursor as cursors
from app.sync import serialize, templates
from app.sync.models import SyncChange, SyncDevice, SyncWorkspaceState

DEFAULT_PAGE = 200
MAX_PAGE = 500
MAX_OPERATIONS = 50
MAX_REQUEST_BYTES = 1_048_576
TOMBSTONE_RETENTION_DAYS = 180
# Optional capabilities a client may rely on, as stable strings (sorted). A client sends a
# newer payload field only to a server that lists it: older servers refuse unknown fields.
FEATURES = ("review_rating_5",)


def state(db: Session) -> tuple[int, int, Optional[str]]:
    """(last_rev, floor_rev, epoch); a workspace that never changed has no row yet."""
    row = db.get(SyncWorkspaceState, bound_workspace(db))
    return (0, 0, None) if row is None else (row.last_rev, row.floor_rev, row.epoch)


# An unchanged workspace has no state row and thus no epoch; such cursors carry this one.
EMPTY_EPOCH = "00000000"


def meta(db: Session, principal: Principal) -> dict:
    read_snapshot(db)
    last, _, _ = state(db)
    reg = templates.registry()
    return dict(
        contract_version=1, workspace_id=principal.workspace_public_id, server_rev=last, server_time=clock.utcnow(),
        max_page_size=MAX_PAGE, max_operations_per_batch=MAX_OPERATIONS, max_request_bytes=MAX_REQUEST_BYTES,
        tombstone_retention_days=TOMBSTONE_RETENTION_DAYS, recipe_engine=reg.engine,
        recipe_engine_version=reg.engine_version, features=list(FEATURES),
        templates=[t.model_dump(include={"template_id", "name", "group", "kind", "dripper", "experimental",
                                         "method", "base_ratio_milli"}) for t in reg.templates],
    )


def _validated(db: Session, principal: Principal, text: Optional[str]) -> tuple[int, bool, int, str]:
    last, floor, epoch = state(db)
    epoch = epoch or EMPTY_EPOCH
    if text is None:
        return 0, True, last, epoch
    c = cursors.decode(text, principal.workspace_public_id)
    if c.epoch == EMPTY_EPOCH and c.rev == 0:
        return 0, c.bootstrap, last, epoch  # issued before the workspace's first change
    # A continuation page (bootstrap or not) needs every tombstone above its revision, so a
    # cursor below the compaction floor has lost history either way: bootstrap again.
    if c.epoch != epoch:
        raise cursors.CursorExpired("epoch_changed")  # restore or reset
    if c.rev > last:
        raise cursors.CursorExpired("ahead_of_server")
    if c.rev < floor:
        raise cursors.CursorExpired("below_floor")  # compaction
    return c.rev, c.bootstrap, last, epoch


def changes(db: Session, principal: Principal, cursor: Optional[str], limit: int) -> dict:
    read_snapshot(db)
    after, bootstrap, last, epoch = _validated(db, principal, cursor)
    rows = list(db.scalars(
        select(SyncChange).where(SyncChange.rev > after).order_by(SyncChange.rev).limit(limit + 1)
    ))
    has_more = len(rows) > limit
    rows = rows[:limit]
    by_type: dict[str, dict[str, int]] = {}
    for r in rows:
        if not r.deleted:
            by_type.setdefault(r.entity_type, {})[r.entity_public_id] = r.rev
    data: dict[tuple[str, str], dict] = {}
    for etype, rev_of in by_type.items():
        for pid, d in serialize.load(db, etype, rev_of.keys(), rev_of).items():
            data[(etype, pid)] = d
    out = []
    for r in rows:
        if r.deleted and after == 0:
            continue  # the first page: a fresh client has nothing to delete
        # Later pages carry tombstones even while bootstrapping: an entity delivered on an
        # earlier page and deleted since has moved above the cursor as a tombstone.
        d = None if r.deleted else data.get((r.entity_type, r.entity_public_id))
        out.append(dict(rev=r.rev, type=r.entity_type, id=r.entity_public_id, deleted=d is None, data=d))
    next_rev = rows[-1].rev if has_more else max(after, last)
    still_bootstrapping = bootstrap and has_more
    return dict(
        changes=out, has_more=has_more, bootstrap=bootstrap, server_rev=last,
        next_cursor=cursors.encode(cursors.Cursor(principal.workspace_public_id, epoch, next_rev, still_bootstrapping)),
    )


def touch_device(db: Session, device_id: str, label: Optional[str]) -> int:
    """Register or refresh a device (inside the caller's write transaction); its id."""
    device = db.scalar(select(SyncDevice).where(SyncDevice.device_id == device_id))
    now = clock.utcnow()
    if device is None:
        device = SyncDevice(device_id=device_id, label=label, last_ack_rev=0, created_at=now, last_seen_at=now)
        db.add(device)
    else:
        device.last_seen_at = now
        if label is not None:
            device.label = label
    db.flush()
    return device.id


def acknowledge(db: Session, principal: Principal, device_id: str, cursor: str) -> dict:
    """Record that a device applied everything up to the cursor (used for compaction)."""
    with write_transaction(db):
        rev, _, _, _ = _validated(db, principal, cursor)
        touch_device(db, device_id, None)
        device = db.scalar(select(SyncDevice).where(SyncDevice.device_id == device_id))
        device.last_ack_rev = max(device.last_ack_rev, rev)
        db.flush()
        acked = device.last_ack_rev
    return dict(device_id=device_id, acknowledged_rev=acked)
