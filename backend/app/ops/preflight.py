"""Production startup gate. Run by the container entrypoint before the server.

    python -m app.ops.preflight

Normal mode (default) validates and never migrates. With ``BEANLOG_MIGRATE=1``
it runs ``alembic upgrade head`` first, then validates. The flag stays in the
container configuration across restarts, so a deployment that keeps it set
migrates again whenever a newer revision exists; remove it after initialising
or upgrading.

Any failure prints one line to stderr and exits non-zero, so the server never
starts. Nothing here downgrades or deletes data.
"""

import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Optional

from alembic import command
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from app.core.config import DATABASE_FILENAME, ConfigError, Settings
from app.ops.schema import (
    SchemaState,
    alembic_config,
    connect_readonly,
    expected_head,
    integrity_problems,
    missing_schema_objects,
    schema_state,
)

FAILED_MARKER = ".migration-failed"
BACKUP_DIRNAME = "backups"
MOUNTINFO = "/proc/self/mountinfo"
IGNORED_ENTRIES = {"lost+found"}


class PreflightError(Exception):
    """A startup precondition failed. The message is safe to print."""


def _unescape(field: str) -> str:
    return (
        field.replace("\\040", " ").replace("\\011", "\t").replace("\\012", "\n").replace("\\134", "\\")
    )


def is_mount_point(path: Path, mountinfo: str) -> bool:
    """True if ``path`` is exactly a mount point listed in mountinfo text."""
    target = str(path.resolve())
    for line in mountinfo.splitlines():
        fields = line.split()
        if len(fields) > 4 and _unescape(fields[4]) == target:
            return True
    return False


def _load_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        first = exc.errors()[0]
        raise PreflightError(f"invalid configuration: {first['loc'][0] if first['loc'] else 'settings'}") from None


def _database_path(settings: Settings, data_dir: Path) -> Path:
    try:
        raw = make_url(settings.resolved_database_url).database
    except ConfigError as exc:
        raise PreflightError(str(exc)) from None
    path = Path(raw or "")
    if path != data_dir / DATABASE_FILENAME:
        raise PreflightError(
            f"the database must be {data_dir / DATABASE_FILENAME}: "
            "database and photographs must share one volume"
        )
    return path


def _check_writable(data_dir: Path) -> None:
    try:
        with tempfile.NamedTemporaryFile(dir=data_dir, prefix=".preflight-"):
            pass
    except OSError:
        raise PreflightError(f"{data_dir} is not writable by uid {os.geteuid()}") from None


def _premigration_copy(db: Path, data_dir: Path, revision: Optional[str]) -> Path:
    backups = data_dir / BACKUP_DIRNAME
    backups.mkdir(mode=0o700, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = backups / f"pre-migrate-{revision or 'unversioned'}-{stamp}.db"
    source = connect_readonly(db)
    try:
        dest = sqlite3.connect(target)
        try:
            source.backup(dest)
        finally:
            dest.close()
    finally:
        source.close()
    os.chmod(target, 0o600)
    return target


def _migrate(db: Path, data_dir: Path, state: SchemaState, revision: Optional[str]) -> None:
    if state is SchemaState.UNKNOWN or state is SchemaState.UNVERSIONED:
        raise PreflightError(
            f"refusing to migrate: database is {state.value}"
            + (f" (revision {revision})" if revision else "")
        )
    if state is SchemaState.MISSING:
        extra = {p.name for p in data_dir.iterdir()} - IGNORED_ENTRIES
        if extra:
            raise PreflightError(
                f"refusing to initialise: {data_dir} is not empty ({len(extra)} entries) but has no database"
            )
    if state is SchemaState.CURRENT:
        print(f"preflight: database already at {revision}; nothing to migrate")
        return
    if state is SchemaState.BEHIND:
        problems = integrity_problems(db)
        if problems:
            raise PreflightError("refusing to migrate: " + ", ".join(problems))
        copy = _premigration_copy(db, data_dir, revision)
        print(f"preflight: pre-migration copy of the database written to {copy}")
    print(f"preflight: migrating {revision or 'empty database'} -> {expected_head()}")
    try:
        command.upgrade(alembic_config(), "head")
        new_state, new_rev = schema_state(db)
        if new_state is not SchemaState.CURRENT:
            raise RuntimeError("revision after upgrade is not head")
        problems = integrity_problems(db)
        if problems:
            raise RuntimeError(", ".join(problems))
    except Exception as exc:
        marker = data_dir / FAILED_MARKER
        marker.write_text(
            f"{datetime.now(timezone.utc).isoformat()} migration failed ({type(exc).__name__}). "
            "Restore the backup, then remove this file.\n"
        )
        raise PreflightError(
            f"migration failed ({type(exc).__name__}); starts are blocked until {FAILED_MARKER} "
            "is removed after restoring the backup"
        ) from None
    (data_dir / "photos").mkdir(exist_ok=True)
    print(f"preflight: migrated to {new_rev}")


def _check_hardening(settings: Settings) -> None:
    """Unsafe production configuration (S-5): warnings are printed, errors (public https deployment) refuse to start."""
    from app.core.hardening import startup_problems

    problems = startup_problems(settings)
    for warning in problems.warnings:
        print(f"preflight: warning: {warning}", file=sys.stderr)
    if problems.errors:
        raise PreflightError("; ".join(problems.errors))
    if settings.database_backend == "postgresql":
        from sqlalchemy.engine import make_url

        try:
            root = make_url(settings.resolved_database_url).query.get("sslrootcert")
        except ConfigError as exc:
            raise PreflightError(str(exc)) from None
        if root and not Path(str(root)).is_file():
            raise PreflightError("the database CA file (sslrootcert) does not exist or is not a file")


def run(environ: Mapping[str, str], mountinfo_path: str = MOUNTINFO) -> None:
    settings = _load_settings()
    if settings.env != "production":
        raise PreflightError("BEANLOG_ENV must be production")
    _check_hardening(settings)
    if os.geteuid() == 0:
        raise PreflightError("refusing to run as root")
    if settings.data_dir is None:
        raise PreflightError("BEANLOG_DATA_DIR must be set")
    try:
        data_dir = settings.resolved_data_dir
        backend = settings.database_backend
    except ConfigError as exc:
        raise PreflightError(str(exc)) from None
    if backend == "postgresql":
        _run_postgresql(environ, settings, data_dir, mountinfo_path)
        return
    db = _database_path(settings, data_dir)

    try:
        mountinfo = Path(mountinfo_path).read_text()
    except OSError:
        raise PreflightError("cannot read mount information to verify the data volume") from None
    if not is_mount_point(data_dir, mountinfo):
        raise PreflightError(f"{data_dir} is not a mounted volume; mount the persistent volume there")
    _check_writable(data_dir)
    if (data_dir / FAILED_MARKER).exists():
        raise PreflightError(f"a previous migration failed ({FAILED_MARKER} exists); restore the backup first")

    state, revision = schema_state(db)
    if environ.get("BEANLOG_MIGRATE") == "1":
        _migrate(db, data_dir, state, revision)
        state, revision = schema_state(db)
    if state is not SchemaState.CURRENT:
        hint = " (deploy once with BEANLOG_MIGRATE=1 to initialise)" if state is SchemaState.MISSING else ""
        raise PreflightError(
            f"database schema is {state.value}"
            + (f" at revision {revision}" if revision else "")
            + f"; this image expects {expected_head()}{hint}"
        )
    problems = integrity_problems(db) + missing_schema_objects(db)
    if problems:
        raise PreflightError("database integrity: " + ", ".join(problems))
    (data_dir / "photos").mkdir(exist_ok=True)
    print(f"preflight: ok (schema {revision}, uid {os.geteuid()})")


def _check_volume(data_dir: Path, mountinfo_path: str) -> None:
    try:
        mountinfo = Path(mountinfo_path).read_text()
    except OSError:
        raise PreflightError("cannot read mount information to verify the data volume") from None
    if not is_mount_point(data_dir, mountinfo):
        raise PreflightError(f"{data_dir} is not a mounted volume; mount the persistent volume there")
    _check_writable(data_dir)


def _pg_connect(url: str, application_name: str):
    from sqlalchemy.pool import NullPool

    from app.db.session import create_db_engine

    return create_db_engine(url, poolclass=NullPool, application_name=application_name)


def _run_postgresql(environ: Mapping[str, str], settings: Settings, data_dir: Path, mountinfo_path: str) -> None:
    """PostgreSQL: the data volume still holds photographs; the database is external.

    Never creates a database or a role. With ``BEANLOG_MIGRATE=1`` it migrates with the
    owner role (``BEANLOG_MIGRATION_DATABASE_URL``, required) and refuses to upgrade a
    database that already holds a schema unless ``BEANLOG_MIGRATE_BACKUP=confirmed``
    states that a ``pg_dump`` was taken (the container has no pg_dump of its own).
    Then, as the runtime role, it checks the revision, the required triggers and
    row-level security, and that the runtime role cannot bypass RLS."""
    from sqlalchemy import text
    from sqlalchemy.exc import SQLAlchemyError

    from app.ops import pg_schema
    from app.ops.schema import classify

    _check_volume(data_dir, mountinfo_path)
    try:
        runtime_url = settings.resolved_database_url
        migration_url = settings.resolved_migration_database_url
    except ConfigError as exc:
        raise PreflightError(str(exc)) from None
    try:
        if environ.get("BEANLOG_MIGRATE") == "1":
            if migration_url is None:
                raise PreflightError("BEANLOG_MIGRATE=1 on PostgreSQL needs BEANLOG_MIGRATION_DATABASE_URL (owner role)")
            engine = _pg_connect(migration_url, "beanlog-preflight")
            try:
                with engine.connect() as conn:
                    revision = pg_schema.read_revision(conn)
            finally:
                engine.dispose()
            state = classify(revision)
            if state is SchemaState.UNKNOWN:
                raise PreflightError(f"refusing to migrate: database is at unknown revision {revision}")
            if state is SchemaState.BEHIND and environ.get("BEANLOG_MIGRATE_BACKUP") != "confirmed":
                raise PreflightError("refusing to migrate an existing schema without BEANLOG_MIGRATE_BACKUP=confirmed (take a pg_dump first)")
            if state is not SchemaState.CURRENT:
                print(f"preflight: migrating {revision or 'empty database'} -> {expected_head()}")
                cfg = alembic_config()
                cfg.set_main_option("sqlalchemy.url", migration_url.replace("%", "%%"))
                try:
                    command.upgrade(cfg, "head")
                except Exception as exc:
                    raise PreflightError(f"migration failed ({type(exc).__name__}); the transaction was rolled back") from None
        engine = _pg_connect(runtime_url, "beanlog-preflight")
        try:
            with engine.connect() as conn:
                revision = pg_schema.read_revision(conn)
                state = classify(revision)
                if state is not SchemaState.CURRENT:
                    hint = " (deploy once with BEANLOG_MIGRATE=1 to initialise)" if revision is None else ""
                    raise PreflightError(
                        f"database schema is {state.value}" + (f" at revision {revision}" if revision else "")
                        + f"; this image expects {expected_head()}{hint}"
                    )
                problems = pg_schema.runtime_role_problems(conn) + pg_schema.missing_objects(conn)
                for setting in ("log_parameter_max_length", "log_parameter_max_length_on_error"):
                    if conn.scalar(text("SELECT current_setting(:setting)"), {"setting": setting}) != "0":
                        problems.append(f"{setting} must be 0")
        finally:
            engine.dispose()
    except SQLAlchemyError as exc:
        raise PreflightError(f"database unavailable ({type(exc).__name__})") from None
    if problems:
        raise PreflightError("database security/integrity: " + ", ".join(problems))
    (data_dir / "photos").mkdir(exist_ok=True)
    print(f"preflight: ok (PostgreSQL schema {revision}, uid {os.geteuid()})")


def main(mountinfo_path: str = MOUNTINFO) -> int:
    try:
        run(os.environ, mountinfo_path)
    except PreflightError as exc:
        print(f"preflight: refusing to start: {exc}", file=sys.stderr)
        return 1
    except (sqlite3.Error, OSError) as exc:
        print(f"preflight: refusing to start: storage error ({type(exc).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
