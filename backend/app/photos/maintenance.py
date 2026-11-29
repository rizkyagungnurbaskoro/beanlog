"""Photo storage consistency report.

    python -m app.photos.maintenance            # report only (never changes anything)
    python -m app.photos.maintenance --delete   # also remove orphan files and stale partial uploads

Orphan files (on disk, no row) come from a crash between the file rename and the
commit, or a failed unlink after delete. Missing files (row, no file) indicate
storage loss, e.g. restoring the database without the matching photo directory;
they are reported only and never auto-deleted.
"""

import argparse
import sys

from sqlalchemy import select

from app.db.session import get_session_factory
from app.photos import storage
from app.photos.models import CoffeePhoto


def check() -> tuple[set[str], set[str], list]:
    with get_session_factory()() as db:
        rows = set(db.scalars(select(CoffeePhoto.storage_key)))
    files = storage.stored_keys()
    return files - rows, rows - files, storage.stale_incoming()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--delete", action="store_true", help="remove orphan files and stale partial uploads")
    args = parser.parse_args(argv)
    orphans, missing, stale = check()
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
