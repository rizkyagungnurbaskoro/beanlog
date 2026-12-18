"""Coordinated stopped-application backup and restore of the BeanLog data directory.

    python -m app.ops.backup  --src /data --dest /backup [--image IMAGE_ID]
    python -m app.ops.restore --src /backup/beanlog-<stamp> --dest /data

The database and the photographs are captured together in one directory with
metadata and SHA256SUMS. Run with the application stopped: a leftover SQLite
journal means a writer was interrupted, and the backup refuses. Restore only
writes into an empty mounted volume and never overwrites an existing database.
"""

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from app.ops.schema import SchemaState, connect_readonly, integrity_problems, schema_state

DB_NAME = "beanlog.db"
PHOTOS = "photos"
SKIP_DIRS = {".incoming"}


class BackupError(Exception):
    """Safe-to-print failure."""


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _photo_files(root: Path) -> list[Path]:
    base = root / PHOTOS
    if not base.is_dir():
        return []
    return sorted(
        p for p in base.rglob("*") if p.is_file() and not (set(p.relative_to(base).parts) & SKIP_DIRS)
    )


def missing_photo_files(db: Path, photos_root: Path) -> list[str]:
    """Storage keys recorded in the database with no file under ``photos_root``."""
    conn = connect_readonly(db)
    try:
        keys: set[str] = set()
        for table in ("coffee_photo", "visit_photo"):
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                keys |= {r[0] for r in conn.execute(f"SELECT storage_key FROM {table}")}
    finally:
        conn.close()
    present = {p.name for p in (photos_root / PHOTOS).rglob("*") if p.is_file()} if (photos_root / PHOTOS).is_dir() else set()
    return sorted(keys - present)


def backup(src: Path, dest_root: Path, image: Optional[str] = None) -> Path:
    db = src / DB_NAME
    if (src / f"{DB_NAME}-journal").exists() or (src / f"{DB_NAME}-wal").exists():
        raise BackupError("a SQLite journal exists: stop the application and let it exit cleanly first")
    state, revision = schema_state(db)
    if state in (SchemaState.MISSING, SchemaState.UNVERSIONED):
        raise BackupError(f"nothing to back up: database is {state.value}")
    problems = integrity_problems(db)
    if problems:
        raise BackupError("source database integrity: " + ", ".join(problems))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = dest_root / f"beanlog-{stamp}"
    out.mkdir(mode=0o700, parents=True)
    # Database via SQLite's backup API from a read-only connection.
    source = connect_readonly(db)
    try:
        target = sqlite3.connect(out / DB_NAME)
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()
    (out / DB_NAME).chmod(0o600)
    # Photographs after the database: files are only added or removed, never changed.
    for path in _photo_files(src):
        rel = path.relative_to(src)
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, out / rel)
        (out / rel).chmod(0o600)
    (out / PHOTOS).mkdir(exist_ok=True)
    problems = integrity_problems(out / DB_NAME)
    if problems:
        raise BackupError("backup database integrity: " + ", ".join(problems))
    missing = missing_photo_files(out / DB_NAME, out)
    if missing:
        raise BackupError(f"{len(missing)} photographs are recorded but missing from storage")
    sums = {str(p.relative_to(out)): _sha256(p) for p in sorted(out.rglob("*")) if p.is_file()}
    (out / "SHA256SUMS").write_text("".join(f"{h}  {name}\n" for name, h in sums.items()))
    meta = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "schema_revision": revision,
        "schema_state": state.value,
        "image": image,
        "photo_files": len(_photo_files(out)),
        "database_bytes": (out / DB_NAME).stat().st_size,
        "files": len(sums),
    }
    (out / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
    return out


def verify_backup(directory: Path) -> dict:
    """Check SHA256SUMS and database integrity of a backup directory; return its metadata."""
    sums_file = directory / "SHA256SUMS"
    if not sums_file.is_file() or not (directory / "metadata.json").is_file():
        raise BackupError("not a BeanLog backup directory (missing SHA256SUMS or metadata.json)")
    listed = {}
    for line in sums_file.read_text().splitlines():
        digest, _, name = line.partition("  ")
        listed[name] = digest
    actual = {str(p.relative_to(directory)) for p in directory.rglob("*") if p.is_file()} - {"SHA256SUMS", "metadata.json"}
    if set(listed) != actual:
        raise BackupError("file list does not match SHA256SUMS")
    for name, digest in listed.items():
        if _sha256(directory / name) != digest:
            raise BackupError(f"checksum mismatch: {name}")
    problems = integrity_problems(directory / DB_NAME)
    if problems:
        raise BackupError("backup database integrity: " + ", ".join(problems))
    return json.loads((directory / "metadata.json").read_text())


def restore(src: Path, dest: Path, require_mount: bool = True) -> dict:
    meta = verify_backup(src)
    if require_mount:
        from app.ops.preflight import MOUNTINFO, is_mount_point

        try:
            mounted = is_mount_point(dest, Path(MOUNTINFO).read_text())
        except OSError:
            raise BackupError("cannot read mount information to verify the destination volume") from None
        if not mounted:
            raise BackupError(f"{dest} is not a mounted volume")
    existing = {p.name for p in dest.iterdir()} - {"lost+found"}
    if existing:
        raise BackupError(f"refusing to restore: {dest} is not empty")
    shutil.copy2(src / DB_NAME, dest / DB_NAME)
    for path in _photo_files(src):
        rel = path.relative_to(src)
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest / rel)
    (dest / PHOTOS).mkdir(exist_ok=True)
    revoked = _revoke_restored_sessions(dest / DB_NAME)
    epochs = rotate_sync_epochs(dest / DB_NAME)
    problems = integrity_problems(dest / DB_NAME)
    if problems:
        raise BackupError("restored database integrity: " + ", ".join(problems))
    missing = missing_photo_files(dest / DB_NAME, dest)
    if missing:
        raise BackupError(f"{len(missing)} photographs missing after restore")
    state, revision = schema_state(dest / DB_NAME)
    meta["restored_schema_state"] = state.value
    meta.setdefault("schema_revision", revision)
    meta.setdefault("photo_files", len(_photo_files(dest)))
    meta["sessions_revoked"] = revoked
    meta["sync_epochs_rotated"] = epochs
    return meta


def rotate_sync_epochs(db_path: Path) -> int:
    """A restored database is a point in the past: a device cursor taken after the backup
    would name revisions that no longer exist, or that are reissued for other changes.
    A new epoch per workspace makes every cursor expire (410), so each device bootstraps
    again (docs/sync.md, cursor expiry)."""
    con = sqlite3.connect(db_path)
    try:
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sync_workspace_state'").fetchone() is None:
            return 0
        with con:
            return con.execute("UPDATE sync_workspace_state SET epoch = lower(hex(randomblob(16)))").rowcount
    finally:
        con.close()


def _revoke_restored_sessions(db_path: Path) -> int:
    """A backup brings back sessions and refresh tokens that were revoked or rotated
    after it was taken (ADR-10): end them all, so everyone signs in again."""
    con = sqlite3.connect(db_path)
    try:
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='auth_session'").fetchone() is None:
            return 0
        restored_at = datetime.now(timezone.utc).replace(tzinfo=None)
        now = restored_at.isoformat(sep=" ")
        cutoff = (restored_at - timedelta(minutes=1)).isoformat(sep=" ")
        with con:
            cur = con.execute(
                "UPDATE auth_session SET revoked_at = ?, revoke_reason = 'operator', access_token_hash = NULL "
                "WHERE revoked_at IS NULL",
                (now,),
            )
            # A small backward clock step must not revive an unused credential.
            for table in ("registration_invite", "recovery_token"):
                if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                    con.execute(f"UPDATE {table} SET expires_at = ? WHERE used_at IS NULL AND expires_at > ?",
                                (cutoff, cutoff))
        return cur.rowcount
    finally:
        con.close()


def main(argv: Optional[list[str]] = None, mode: str = "backup") -> int:
    parser = argparse.ArgumentParser(prog=f"python -m app.ops.{mode}")
    parser.add_argument("--src", required=True, type=Path)
    parser.add_argument("--dest", required=True, type=Path)
    if mode == "backup":
        parser.add_argument("--image", default=None, help="image ID recorded in the metadata")
    args = parser.parse_args(argv)
    try:
        if mode == "backup":
            out = backup(args.src, args.dest, args.image)
            print(f"backup written: {out.name}")
            print((out / "metadata.json").read_text())
        else:
            meta = restore(args.src, args.dest)
            print(f"restored backup (schema {meta['schema_revision']}, {meta['photo_files']} photos, state {meta['restored_schema_state']})")
    except (BackupError, sqlite3.Error, OSError) as exc:
        print(f"{mode}: failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
