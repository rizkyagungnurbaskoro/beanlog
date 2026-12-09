"""Photo storage consistency report.

    python -m app.photos.maintenance            # report only (never changes anything)
    python -m app.photos.maintenance --delete   # also remove orphan files and stale partial uploads

Prefer running it with the app stopped. While the app runs, files younger than
``--min-age`` seconds (default 3600) are ignored, so an upload that is between
its rename and its commit is never mistaken for an orphan.

Orphan files (on disk, no row) come from a crash between the file rename and the
commit, or a failed unlink after delete. Missing files (row, no file) indicate
storage loss, e.g. restoring the database without the matching photo directory;
they are reported only and never auto-deleted.
"""

import argparse
import sys

from sqlalchemy import inspect, select

from app.db.ownership import mark_system
from app.db.session import get_admin_session_factory
from app.photos import storage
from app.photos.models import CoffeePhoto
from app.sensory.models import VisitPhoto


def check(min_age_s: float = 3600) -> tuple[set[str], set[str], list]:
    # Files first, rows second: a file whose row commits in between is not an orphan.
    old_files = storage.stored_keys(min_age_s)
    all_files = storage.stored_keys()
    stale = storage.stale_incoming(min_age_s)
    with get_admin_session_factory()() as db:
        mark_system(db)  # operator tool: storage is shared by every workspace
        rows = set(db.scalars(select(CoffeePhoto.storage_key)))
        if inspect(db.get_bind()).has_table("visit_photo"):  # absent after a downgrade past ADR-8
            rows |= set(db.scalars(select(VisitPhoto.storage_key)))  # shared storage (ADR-8)
    return old_files - rows, rows - all_files, stale


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--delete", action="store_true", help="remove orphan files and stale partial uploads")
    parser.add_argument("--min-age", type=float, default=3600, help="ignore files younger than this (seconds)")
    args = parser.parse_args(argv)
    orphans, missing, stale = check(args.min_age)
    print(f"orphan files: {len(orphans)}  missing files: {len(missing)}  stale partial uploads: {len(stale)}")
    for key in sorted(missing):
        print(f"  missing: {key}")
    if args.delete:
        storage.remove_quietly(sorted(orphans))
        for path in stale:
            path.unlink(missing_ok=True)
        print(f"removed {len(orphans)} orphan files and {len(stale)} partial uploads")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
