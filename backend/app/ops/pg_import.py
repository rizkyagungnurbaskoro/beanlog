"""Transfer a BeanLog SQLite database (and its photographs) into an EMPTY PostgreSQL
database (Phase 7B).

Usage (the application stopped, ideally from a verified backup copy)::

    BEANLOG_MIGRATION_DATABASE_URL=postgresql+psycopg://beanlog_owner@host/beanlog?sslmode=verify-full \\
    BEANLOG_MIGRATION_DATABASE_PASSWORD_FILE=/run/secrets/owner \\
    python -m app.ops.pg_import --source /backup/beanlog.db \\
        --photos-from /backup/photos --photos-to /data/photos \\
        --manifest /backup/import-manifest.json [--dry-run]

What it guarantees:

* The source is opened read-only and must pass ``quick_check`` and ``foreign_key_check``
  at the current SQLite head; its file hash is compared before and after.
* The target must be at the PostgreSQL head with every required object, owned by the
  connecting role, and EMPTY (every table). The destination photo directory must be
  empty. Anything else is refused before a row is written.
* Rows are copied as they are: ids, public ids, workspaces (including an unclaimed
  legacy workspace), accounts and password hashes, every domain row, photo metadata,
  dates, UTC timestamps and integer money. Ledger events are copied, never replayed.
* Sign-in state does not travel: sessions arrive revoked (``operator``) with their
  token hashes cleared, refresh tokens and throttle counters are not copied, unused
  invites are expired. Everyone signs in again on the new deployment.
* Everything happens in ONE transaction. Triggers and FORCE ROW LEVEL SECURITY are
  suspended for that transaction only (transactional DDL; the source already satisfied
  them) and restored before the verification and the commit. Constraints and foreign
  keys stay active throughout.
* Before committing: row counts, a SHA-256 over every table's canonical rows (the rows
  sent vs the rows read back; conversion itself is covered by tests and by the ledger
  totals, which are compared with the SQLite source independently), ledger totals per bag, revoked sessions, sequences past every id, and
  photo files (SHA-256 of source, database and copy). Any mismatch rolls back.
* ``--dry-run`` does all of it, copies no photo, and rolls back.

Partial imports: the database part is atomic. Photo files are copied first, under
``.beanlog-import-incomplete`` in the destination; the marker is removed only after the
commit. A marker left behind means the import did not finish. Normally the database is still
empty (delete the destination photo directory and run again); if the import reported
that the commit outcome is unknown, check the database first. To undo a committed
import, drop and recreate the (previously empty) database and delete the copied photo
directory; the SQLite source is never modified.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

SQLITE_HEAD = "a3c9e1f47b20"
MARKER = ".beanlog-import-incomplete"
NOT_COPIED = ("auth_refresh_token", "auth_throttle")  # sign-in state does not travel
PHOTO_TABLES = ("coffee_photo", "visit_photo")


class ImportRefused(Exception):
    """A precondition failed; nothing was written."""


class VerificationFailed(Exception):
    """The copy did not match the source; the transaction was rolled back."""


@dataclass
class Manifest:
    status: str = "started"
    dry_run: bool = False
    started_at: str = ""
    finished_at: Optional[str] = None
    source: dict = field(default_factory=dict)
    target: dict = field(default_factory=dict)
    tables: dict = field(default_factory=dict)
    ledger: dict = field(default_factory=dict)
    identity: dict = field(default_factory=dict)
    photos: dict = field(default_factory=dict)
    sequences: dict = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(self.__dict__, indent=2, sort_keys=True)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --- values -----------------------------------------------------------------------------


def _to_pg(value: Any, data_type: str, where: str) -> Any:
    """SQLite storage value -> the Python value PostgreSQL stores for ``data_type``."""
    if value is None:
        return None
    try:
        if data_type == "timestamp with time zone":
            dt = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
            # BeanLog stores naive UTC in SQLite; an explicit offset is honoured.
            return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        if data_type == "date":
            return date.fromisoformat(str(value))
        if data_type == "boolean":
            if value not in (0, 1, True, False):
                raise ValueError("not a 0/1 flag")
            return bool(value)
        if data_type == "uuid":
            return str(uuid.UUID(str(value)))
        if data_type in ("integer", "bigint", "smallint"):
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError("not an integer")
            return value
        if data_type == "text":
            if not isinstance(value, str):
                raise ValueError("not text")
            if "\x00" in value:
                raise ValueError("NUL character")
            return value
    except (ValueError, TypeError) as exc:
        raise ImportRefused(f"{where}: cannot convert value ({exc})") from None
    raise ImportRefused(f"{where}: unsupported column type {data_type}")


def _canon(value: Any) -> str:
    if value is None:
        return "\x00N"
    if isinstance(value, bool):
        return "t" if value else "f"
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat(timespec="microseconds")
    if isinstance(value, (date, uuid.UUID, int)):
        return str(value)
    return str(value)


def _digest(rows: Iterable[tuple]) -> tuple[int, str]:
    h, n = hashlib.sha256(), 0
    for row in rows:
        n += 1
        h.update(("\x1f".join(_canon(v) for v in row) + "\x1e").encode("utf-8"))
    return n, h.hexdigest()


# --- source ------------------------------------------------------------------------------


def open_source(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise ImportRefused("source database not found")
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ImportRefused("source database fails quick_check")
        if con.execute("PRAGMA foreign_key_check").fetchall():
            raise ImportRefused("source database has foreign key violations")
        try:
            revision = con.execute("SELECT version_num FROM alembic_version").fetchone()
        except sqlite3.DatabaseError:
            revision = None
        if revision is None or revision[0] != SQLITE_HEAD:
            raise ImportRefused(f"source database must be at SQLite head {SQLITE_HEAD} (upgrade it first)")
    except Exception:
        con.close()
        raise
    return con


# --- target --------------------------------------------------------------------------------


def _columns(cur, table: str) -> list[tuple[str, str]]:
    return cur.execute(
        "SELECT column_name, data_type FROM information_schema.columns WHERE table_schema='public' AND table_name=%s"
        " ORDER BY ordinal_position", (table,),
    ).fetchall()


def _primary_key(cur, table: str) -> list[str]:
    return [r[0] for r in cur.execute(
        "SELECT a.attname FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey)"
        " WHERE i.indrelid = %s::regclass AND i.indisprimary ORDER BY array_position(i.indkey, a.attnum)", (table,),
    ).fetchall()]


def _load_order(cur) -> list[str]:
    """Tables in foreign-key dependency order (self references ignored)."""
    tables = [r[0] for r in cur.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename <> 'alembic_version' ORDER BY tablename"
    ).fetchall()]
    deps = {t: set() for t in tables}
    for child, parent in cur.execute(
        "SELECT conrelid::regclass::text, confrelid::regclass::text FROM pg_constraint WHERE contype='f'"
        " AND connamespace='public'::regnamespace"
    ).fetchall():
        if child != parent and child in deps:
            deps[child].add(parent)
    order: list[str] = []
    while deps:
        ready = sorted(t for t, d in deps.items() if not d - set(order))
        if not ready:
            raise ImportRefused("foreign-key cycle between tables")  # pragma: no cover - schema invariant
        order += ready
        for t in ready:
            deps.pop(t)
    return order


def check_target(cur) -> dict:
    from app.ops import pg_schema
    from app.ops.schema import expected_head

    row = cur.execute("SELECT current_user, rolsuper FROM pg_roles WHERE rolname = current_user").fetchone()
    revision = None
    if cur.execute("SELECT to_regclass('public.alembic_version')").fetchone()[0] is not None:
        revision = cur.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    if revision != expected_head():
        raise ImportRefused(f"target database must be migrated to {expected_head()} first (found {revision})")
    not_owned = cur.execute(
        "SELECT count(*) FROM pg_tables WHERE schemaname='public' AND tableowner <> current_user").fetchone()[0]
    if not_owned:
        raise ImportRefused("connect as the schema owner role (BEANLOG_MIGRATION_DATABASE_URL)")
    problems = _missing_objects(cur, pg_schema)
    if problems:
        raise ImportRefused("target schema is incomplete: " + ", ".join(problems[:5]))
    return {"role": row[0], "revision": revision}


def _missing_objects(cur, pg_schema) -> list[str]:
    names = {r[0]: r[1] for r in cur.execute(
        "SELECT t.tgname, t.tgenabled FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid"
        " JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname='public' AND NOT t.tgisinternal").fetchall()}
    problems = [f"trigger {t}" for t in sorted(pg_schema.ALL_REQUIRED_TRIGGERS) if names.get(t, "D") == "D"]
    forced = {r[0]: (r[1], r[2]) for r in cur.execute(
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
        "WHERE relkind='r' AND relnamespace='public'::regnamespace").fetchall()}
    problems += [f"rls {t}" for t in pg_schema.RLS_TABLES if forced.get(t) != (True, True)]
    return problems


def _require_empty(cur, tables: list[str]) -> None:
    non_empty = [t for t in tables if cur.execute(f"SELECT EXISTS (SELECT 1 FROM {t})").fetchone()[0]]
    if non_empty:
        raise ImportRefused(f"target database is not empty ({', '.join(non_empty[:5])}); import only into a new database")


def _read_rows(src: sqlite3.Connection, t: str, cols: list[tuple[str, str]], pk: list[str], now: datetime) -> list[tuple]:
    """One source table as the rows to copy, in the target's column order and types."""
    names = [c for c, _ in cols]
    rows = []
    for raw in src.execute(f"SELECT {', '.join(names)} FROM {t} ORDER BY {', '.join(pk)}"):
        row = {c: _to_pg(v, dt, f"{t}.{c}") for (c, dt), v in zip(cols, raw)}
        if t == "auth_session":
            if row["revoked_at"] is None:
                row["revoked_at"], row["revoke_reason"] = now, "operator"
            row["access_token_hash"] = row["previous_access_token_hash"] = None
        elif t in ("registration_invite", "recovery_token") and row["used_at"] is None:
            row["expires_at"] = min(row["expires_at"], now)
        rows.append(tuple(row[c] for c in names))
    return rows


# --- photos -------------------------------------------------------------------------------


def _photo_path(root: Path, key: str) -> Path:
    from app.photos.storage import _KEY

    if _KEY.fullmatch(key) is None:
        raise ImportRefused("photo row with an invalid storage key")
    return root / key[:2] / key


def _check_photo_destination(dest: Optional[Path]) -> None:
    if dest is None:
        return
    if (dest / MARKER).exists():
        raise ImportRefused(f"{dest} holds an unfinished import ({MARKER}); delete the directory and retry")
    if dest.exists() and any(p.name != ".incoming" for p in dest.iterdir()):
        raise ImportRefused(f"{dest} is not empty")


def _remove_partial_copies(dest: Path) -> None:
    """After a rolled-back import: remove interrupted ``.part`` files and the (now empty)
    two-character key directories this import created, so a retry finds the destination
    empty again. The destination was verified empty before the import began."""
    if not dest.is_dir():
        return
    for d in dest.iterdir():
        if d.is_dir() and len(d.name) == 2:
            for part in d.glob("*.part"):
                part.unlink(missing_ok=True)
            try:
                d.rmdir()
            except OSError:
                pass  # not empty: leave anything we did not create


def _copy_photo(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part")
    with src.open("rb") as fi, tmp.open("wb") as fo:
        shutil.copyfileobj(fi, fo, 1 << 20)
        fo.flush()
        os.fsync(fo.fileno())
    os.replace(tmp, dst)


# --- the import ---------------------------------------------------------------------------


def run(source: Path, target_url: str, photos_from: Optional[Path], photos_to: Optional[Path],
        dry_run: bool = False) -> Manifest:
    import psycopg
    from sqlalchemy.engine import make_url

    from app.ops import pg_schema

    m = Manifest(dry_run=dry_run, started_at=_now().isoformat())
    if photos_to is not None and photos_from is None:
        raise ImportRefused("--photos-to needs --photos-from")
    if not dry_run and photos_from is not None and photos_to is None:
        raise ImportRefused("--photos-from needs --photos-to")
    _check_photo_destination(None if dry_run else photos_to)
    source_hash = _sha256_file(source) if source.is_file() else None
    src = open_source(source)
    m.source = {"path": str(source), "sha256": source_hash, "revision": SQLITE_HEAD}
    u = make_url(target_url)
    copied: list[Path] = []
    committing = False
    try:
        with psycopg.connect(host=u.host, port=u.port, dbname=u.database, user=u.username, password=u.password,
                             options="-c TimeZone=UTC -c statement_timeout=0", client_encoding="UTF8",
                             application_name="beanlog-import", **dict(u.query)) as pg:
            cur = pg.cursor()
            m.target = {**check_target(cur), "database": u.database}
            order = _load_order(cur)
            for t in order:  # exclusive locks for the whole import
                cur.execute(f"LOCK TABLE {t} IN ACCESS EXCLUSIVE MODE")
            for t in order:  # transaction-scoped: any failure rolls these back too
                cur.execute(f"ALTER TABLE {t} DISABLE TRIGGER USER")
                cur.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
            # Only now, with FORCE RLS off, does the owner see every workspace's rows.
            _require_empty(cur, order)
            now = _now()
            expected: dict[str, tuple[int, str]] = {}
            for t in order:
                if t == "auth_login_attempt":  # PostgreSQL-only, no reservations travel
                    continue
                if t in NOT_COPIED:
                    m.tables[t] = {"source_rows": src.execute(f"SELECT count(*) FROM {t}").fetchone()[0], "copied": 0}
                    continue
                cols = _columns(cur, t)
                names = [c for c, _ in cols]
                pk = _primary_key(cur, t)
                rows = _read_rows(src, t, cols, pk, now)
                with cur.copy(f"COPY {t} ({', '.join(names)}) FROM STDIN") as copy:
                    for r in rows:
                        copy.write_row(r)
                expected[t] = _digest(rows)
                m.tables[t] = {"source_rows": len(rows), "copied": len(rows), "sha256": expected[t][1]}
            for t in order:
                cur.execute(f"ALTER TABLE {t} ENABLE TRIGGER USER")
            # Read back while the owner still bypasses RLS (no workspace context here).
            m.sequences = _advance_sequences(cur, order)
            _verify(cur, src, order, expected, m)
            photo_rows = _photo_rows(cur)
            # Restore every policy boundary before commit, including identity tables
            # which have no workspace_id and are outside the product policy.
            for t in pg_schema.RLS_TABLES:
                cur.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
            m.photos = _photos(photo_rows, photos_from, None if dry_run else photos_to, copied)
            if dry_run:
                pg.rollback()
                m.status = "dry-run-verified"
            else:
                committing = True
                pg.commit()
                committing = False
                m.status = "committed"
        if photos_to is not None and not dry_run:
            (photos_to / MARKER).unlink(missing_ok=True)
    except Exception as exc:
        if committing:
            # The COMMIT itself failed (e.g. the connection dropped): the server may have
            # committed. Keep the copied photos and the marker; the operator must check.
            raise VerificationFailed(
                "the commit outcome is unknown; photos and the incomplete-import marker were kept. "
                "Check whether the target database holds the data, then drop it or remove the marker."
            ) from exc
        for p in copied:  # the database part rolled back; take the copies back too
            p.unlink(missing_ok=True)
        if photos_to is not None and not dry_run:
            _remove_partial_copies(photos_to)
            (photos_to / MARKER).unlink(missing_ok=True)
        raise
    finally:
        src.close()
    after = _sha256_file(source)
    if after != source_hash:  # pragma: no cover - opened read-only
        raise VerificationFailed("the source database changed during the import (was the application running?)")
    m.finished_at = _now().isoformat()
    return m


def _identity_sequences(cur) -> list[tuple[str, str]]:
    """(table, sequence) for every identity ``id`` column."""
    return cur.execute(
        "SELECT c.relname, pg_get_serial_sequence(c.relname, a.attname) FROM pg_attribute a"
        " JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace"
        " WHERE n.nspname = 'public' AND a.attname = 'id' AND a.attidentity <> '' ORDER BY c.relname"
    ).fetchall()


def _advance_sequences(cur, order: list[str]) -> dict:
    out = {}
    for t, seq in _identity_sequences(cur):
        top = cur.execute(f"SELECT coalesce(max(id), 0) FROM {t}").fetchone()[0]
        cur.execute("SELECT setval(%s, %s, false)", (seq, top + 1))
        out[t] = top + 1
    return out


def _verify(cur, src: sqlite3.Connection, order: list[str], expected: dict, m: Manifest) -> None:
    for t, (n, digest) in expected.items():
        names = [c for c, _ in _columns(cur, t)]
        pk = _primary_key(cur, t)
        got = _digest(cur.execute(f"SELECT {', '.join(names)} FROM {t} ORDER BY {', '.join(pk)}"))
        if got != (n, digest):
            raise VerificationFailed(f"{t}: copy differs from the source ({got[0]} rows vs {n})")
    for t in (*NOT_COPIED, "auth_login_attempt"):
        if cur.execute(f"SELECT count(*) FROM {t}").fetchone()[0]:
            raise VerificationFailed(f"{t} must be empty after the import")
    src_ledger = dict(src.execute("SELECT bag_id, sum(delta_mg) FROM inventory_event GROUP BY bag_id").fetchall())
    pg_ledger = dict(cur.execute("SELECT bag_id, sum(delta_mg) FROM inventory_event GROUP BY bag_id").fetchall())
    if src_ledger != pg_ledger:
        raise VerificationFailed("ledger balances differ")
    if any(v < 0 for v in pg_ledger.values()):
        raise VerificationFailed("negative ledger balance")
    m.ledger = {"bags": len(pg_ledger), "total_remaining_mg": int(sum(pg_ledger.values())),
                "events": cur.execute("SELECT count(*) FROM inventory_event").fetchone()[0]}
    live = cur.execute("SELECT count(*) FROM auth_session WHERE revoked_at IS NULL OR access_token_hash IS NOT NULL"
                       " OR previous_access_token_hash IS NOT NULL").fetchone()[0]
    if live:
        raise VerificationFailed("an imported session is still usable")
    m.identity = {
        "accounts": cur.execute("SELECT count(*) FROM user_account").fetchone()[0],
        "workspaces": cur.execute("SELECT count(*) FROM workspace").fetchone()[0],
        "legacy_unclaimed_workspaces": cur.execute("SELECT count(*) FROM workspace WHERE legacy_unclaimed").fetchone()[0],
        "sessions_revoked": cur.execute("SELECT count(*) FROM auth_session").fetchone()[0],
        "refresh_tokens_dropped": m.tables.get("auth_refresh_token", {}).get("source_rows", 0),
        "open_invites_expired": cur.execute("SELECT count(*) FROM registration_invite WHERE used_at IS NULL").fetchone()[0],
    }
    for t, seq in _identity_sequences(cur):  # sequences: the next id is past every imported id
        nxt = cur.execute("SELECT CASE WHEN is_called THEN last_value + 1 ELSE last_value END FROM " + seq).fetchone()[0]
        top = cur.execute(f"SELECT coalesce(max(id), 0) FROM {t}").fetchone()[0]
        if nxt <= top:
            raise VerificationFailed(f"sequence of {t} would reuse an id")


def _photo_rows(cur) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for t in PHOTO_TABLES:
        rows += cur.execute(f"SELECT storage_key, sha256 FROM {t} ORDER BY id").fetchall()
    return rows


def _photos(rows: list[tuple[str, str]], photos_from: Optional[Path], photos_to: Optional[Path],
            copied: list[Path]) -> dict:
    if rows and photos_from is None:
        raise ImportRefused(f"{len(rows)} photo rows but no --photos-from directory")
    total = 0
    if photos_to is not None:
        photos_to.mkdir(parents=True, exist_ok=True)
        (photos_to / MARKER).write_text("import in progress\n")
    for key, digest in rows:
        assert photos_from is not None
        src = _photo_path(photos_from, key)
        if not src.is_file():
            raise VerificationFailed(f"photo file missing in the source ({key})")
        if _sha256_file(src) != digest:
            raise VerificationFailed(f"photo checksum mismatch in the source ({key})")
        total += src.stat().st_size
        if photos_to is not None:
            dst = _photo_path(photos_to, key)
            _copy_photo(src, dst)
            copied.append(dst)
            if _sha256_file(dst) != digest:
                raise VerificationFailed(f"photo copy checksum mismatch ({key})")
    referenced = {k for k, _ in rows}
    unreferenced = 0
    if photos_from is not None and photos_from.is_dir():
        unreferenced = sum(1 for p in photos_from.glob("??/*") if p.is_file() and p.name not in referenced)
    return {"files": len(rows), "bytes": total, "verified_sha256": len(rows),
            "copied": len(copied), "unreferenced_in_source_not_copied": unreferenced}


def main(argv: Optional[list[str]] = None) -> int:
    from app.core.config import ConfigError, get_settings

    p = argparse.ArgumentParser(prog="python -m app.ops.pg_import", description=__doc__.split("\n\n")[0])
    p.add_argument("--source", type=Path, required=True, help="SQLite database file (application stopped)")
    p.add_argument("--photos-from", type=Path, help="source photo directory (<data dir>/photos)")
    p.add_argument("--photos-to", type=Path, help="destination photo directory; must be empty")
    p.add_argument("--manifest", type=Path, help="write the manifest JSON here (default: stdout)")
    p.add_argument("--dry-run", action="store_true", help="verify everything, write nothing")
    args = p.parse_args(argv)
    try:
        url = get_settings().resolved_migration_database_url
    except ConfigError as exc:
        print(f"pg_import: {exc}", file=sys.stderr)
        return 2
    if url is None:
        print("pg_import: set BEANLOG_MIGRATION_DATABASE_URL (schema owner role)", file=sys.stderr)
        return 2
    try:
        manifest = run(args.source, url, args.photos_from, args.photos_to, args.dry_run)
    except (ImportRefused, VerificationFailed) as exc:
        print(f"pg_import: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # psycopg errors: type only, never the DSN
        print(f"pg_import: failed ({type(exc).__name__}); nothing was committed", file=sys.stderr)
        return 1
    text = manifest.to_json()
    if args.manifest:
        args.manifest.write_text(text + "\n")
    else:
        print(text)
    print(f"pg_import: {manifest.status}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
