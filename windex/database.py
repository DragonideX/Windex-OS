"""SQLite storage for Windex applications and application logs.

Owner: Agent 02 (Core Engineer).  Standard library (``sqlite3``) only.

Guarantees
----------
* Schema version lives in ``PRAGMA user_version``.  Migrations run in order,
  each inside its own transaction; a failing migration rolls back and leaves the
  database at the previous version.  Before any migration of a database that
  already holds data, a consistent backup copy is written next to it
  (``<name>.bak-v<old>-<timestamp>``).
* A database written by a *newer* Windex is never modified.
* Corruption is detected on open.  By default :class:`CorruptDatabaseError` is
  raised and the file is left untouched; with ``on_corrupt="quarantine"`` the
  damaged file is renamed to ``<name>.corrupt-<timestamp>`` and a fresh database
  is created (:attr:`Database.recovered_from` reports where the old one went).
* Application identifiers are unique; adding a duplicate raises
  :class:`DuplicateAppIdError` and changes nothing.
* The database stores no credentials (see ``models``).  Log text is stored as
  given and is not redacted.
* Deleting an application record deletes its log rows, but never touches files
  on disk (prefixes, installers): user data is preserved.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator, List, Optional, Sequence, Tuple, Union

from .models import (
    AppLogEntry,
    AppNotFoundError,
    AppRecord,
    CompatibilityIssue,
    CompatibilityStatus,
    CoreError,
    CorruptDatabaseError,
    CorruptRecordError,
    DatabaseError,
    DuplicateAppIdError,
    InstallStatus,
    LogLevel,
    MigrationError,
    ValidationError,
    levels_at_least,
    utcnow,
    validate_app_id,
)

__all__ = [
    "Database",
    "Migration",
    "DEFAULT_MIGRATIONS",
    "LATEST_SCHEMA_VERSION",
]

MEMORY = ":memory:"


# --------------------------------------------------------------------------
# Migrations
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Migration:
    """One schema step.  ``apply`` receives a connection that is already inside
    a transaction; it must run statements with ``conn.execute`` (never
    ``executescript``, which would commit) and must not commit or roll back.
    """

    version: int
    description: str
    apply: Callable[[sqlite3.Connection], None]


_SCHEMA_V1: Tuple[str, ...] = (
    """CREATE TABLE apps (
        app_id             TEXT PRIMARY KEY,
        name               TEXT NOT NULL,
        executable_path    TEXT,
        installer_path     TEXT,
        prefix_path        TEXT,
        architecture       TEXT NOT NULL,
        install_status     TEXT NOT NULL,
        compat_status      TEXT NOT NULL,
        compat_issues_json TEXT NOT NULL,
        runtime_json       TEXT NOT NULL,
        launch_args_json   TEXT NOT NULL,
        metadata_json      TEXT NOT NULL,
        created_at         TEXT NOT NULL,
        updated_at         TEXT NOT NULL
    )""",
    "CREATE INDEX idx_apps_name ON apps(name COLLATE NOCASE)",
    """CREATE TABLE app_logs (
        id      INTEGER PRIMARY KEY AUTOINCREMENT,
        app_id  TEXT NOT NULL REFERENCES apps(app_id) ON DELETE CASCADE,
        ts      TEXT NOT NULL,
        level   TEXT NOT NULL,
        source  TEXT NOT NULL,
        message TEXT NOT NULL
    )""",
    "CREATE INDEX idx_app_logs_app ON app_logs(app_id, id)",
)


def _migration_1(conn: sqlite3.Connection) -> None:
    for statement in _SCHEMA_V1:
        conn.execute(statement)


DEFAULT_MIGRATIONS: Tuple[Migration, ...] = (
    Migration(1, "initial schema: apps, app_logs", _migration_1),
)
LATEST_SCHEMA_VERSION = DEFAULT_MIGRATIONS[-1].version


def _validate_migrations(migrations: Sequence[Migration]) -> None:
    for expected, migration in enumerate(migrations, start=1):
        if migration.version != expected:
            raise MigrationError(
                "Migrations must be numbered 1..N without gaps; "
                f"found version {migration.version} at position {expected}"
            )


# --------------------------------------------------------------------------
# File helpers
# --------------------------------------------------------------------------


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _unique_path(base: Path) -> Path:
    if not base.exists():
        return base
    for n in range(1, 1000):
        candidate = base.with_name(f"{base.name}-{n}")
        if not candidate.exists():
            return candidate
    raise DatabaseError(f"Could not find a free file name next to {base}")


_SIDECARS = ("", "-wal", "-shm", "-journal")


def _jdump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------


class Database:
    """Thread-safe (single shared connection + lock) application store.

    >>> db = Database(paths.database_file)            # doctest: +SKIP
    >>> db.add_app(AppRecord.new("Notepad++"))        # doctest: +SKIP
    >>> db.close()                                    # doctest: +SKIP

    Also usable as a context manager.
    """

    def __init__(
        self,
        path: Union[str, Path],
        *,
        on_corrupt: str = "raise",
        migrations: Optional[Sequence[Migration]] = None,
        backup_before_migrate: bool = True,
    ) -> None:
        if on_corrupt not in ("raise", "quarantine"):
            raise ValueError("on_corrupt must be 'raise' or 'quarantine'")
        self._migrations: Tuple[Migration, ...] = tuple(
            DEFAULT_MIGRATIONS if migrations is None else migrations
        )
        _validate_migrations(self._migrations)
        self._latest = self._migrations[-1].version if self._migrations else 0
        self._in_memory = str(path) == MEMORY
        self._path: Union[str, Path] = MEMORY if self._in_memory else Path(path)
        self._on_corrupt = on_corrupt
        self._backup_before_migrate = backup_before_migrate
        self._lock = threading.RLock()
        self._tx_depth = 0
        self._conn: Optional[sqlite3.Connection] = None
        self.recovered_from: Optional[Path] = None
        self.last_backup: Optional[Path] = None
        self._open()

    # ----- lifecycle -------------------------------------------------------

    @property
    def path(self) -> Union[str, Path]:
        return self._path

    @property
    def schema_version(self) -> int:
        with self._lock:
            return self._user_version(self._require_conn())

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise DatabaseError("Database is closed")
        return self._conn

    # ----- opening, corruption handling, migration -------------------------

    def _open(self) -> None:
        with self._lock:
            if not self._in_memory:
                Path(self._path).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            try:
                self._connect_and_check()
            except CorruptDatabaseError:
                if self._on_corrupt != "quarantine" or self._in_memory:
                    raise
                self.recovered_from = self._quarantine()
                self._connect_and_check()
            self._migrate()

    def _connect_and_check(self) -> None:
        target = MEMORY if self._in_memory else str(self._path)
        try:
            conn = sqlite3.connect(
                target, isolation_level=None, check_same_thread=False, timeout=5.0
            )
        except sqlite3.Error as exc:
            raise DatabaseError(
                f"Cannot open database {target}: {exc}", details={"path": target}
            ) from exc
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            rows = conn.execute("PRAGMA quick_check").fetchall()
            if rows != [("ok",)]:
                problems = [str(r[0]) for r in rows[:5]]
                raise CorruptDatabaseError(
                    f"Database failed its integrity check: {'; '.join(problems)}",
                    details={"path": target, "problems": problems},
                )
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except CorruptDatabaseError:
            conn.close()
            raise
        except sqlite3.OperationalError as exc:  # locked, unreadable, no space...
            conn.close()
            raise DatabaseError(
                f"Cannot use database {target}: {exc}", details={"path": target}
            ) from exc
        except sqlite3.DatabaseError as exc:  # "file is not a database", "malformed"
            conn.close()
            raise CorruptDatabaseError(
                f"Database file is corrupt or not a SQLite database: {exc}",
                details={"path": target},
            ) from exc
        self._conn = conn
        if not self._in_memory:
            try:
                os.chmod(self._path, 0o600)
            except OSError:
                pass

    def _quarantine(self) -> Path:
        base = Path(self._path)
        destination = _unique_path(base.with_name(f"{base.name}.corrupt-{_stamp()}"))
        try:
            for suffix in _SIDECARS:
                source = base.with_name(base.name + suffix)
                if source.exists():
                    os.replace(source, destination.with_name(destination.name + suffix))
        except OSError as exc:
            raise DatabaseError(
                f"Database is corrupt and could not be moved aside: {exc}",
                details={"path": str(base)},
            ) from exc
        return destination

    @staticmethod
    def _user_version(conn: sqlite3.Connection) -> int:
        return int(conn.execute("PRAGMA user_version").fetchone()[0])

    def _migrate(self) -> None:
        conn = self._require_conn()
        current = self._user_version(conn)
        if current > self._latest:
            self.close()
            raise MigrationError(
                f"Database schema version {current} is newer than this Windex "
                f"supports ({self._latest}). Update Windex; the database was not modified.",
                details={"found": current, "supported": self._latest},
            )
        if current == 0:
            table_count = conn.execute(
                "SELECT count(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchone()[0]
            if table_count:
                self.close()
                raise DatabaseError(
                    "Database contains tables but no Windex schema version; refusing to modify it.",
                    details={"path": str(self._path)},
                )
        pending = [m for m in self._migrations if m.version > current]
        if not pending:
            return
        if current > 0 and self._backup_before_migrate and not self._in_memory:
            self.last_backup = self._backup(current)
        for migration in pending:
            try:
                conn.execute("BEGIN IMMEDIATE")
                migration.apply(conn)
                conn.execute(f"PRAGMA user_version = {int(migration.version)}")
                conn.execute("COMMIT")
            except Exception as exc:  # noqa: BLE001
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                at = self._user_version(conn)
                self.close()
                raise MigrationError(
                    f"Database migration to version {migration.version} "
                    f"({migration.description}) failed: {exc}. "
                    f"Database remains at version {at}.",
                    details={
                        "to": migration.version,
                        "remains_at": at,
                        "backup": str(self.last_backup) if self.last_backup else None,
                    },
                ) from exc

    def _backup(self, version: int) -> Path:
        conn = self._require_conn()
        base = Path(self._path)
        destination = _unique_path(base.with_name(f"{base.name}.bak-v{version}-{_stamp()}"))
        try:
            target = sqlite3.connect(str(destination))
            try:
                conn.backup(target)
            finally:
                target.close()
            os.chmod(destination, 0o600)
        except (sqlite3.Error, OSError) as exc:
            self.close()
            raise MigrationError(
                f"Could not back up the database before migrating: {exc}",
                details={"path": str(base)},
            ) from exc
        return destination

    # ----- transactions ----------------------------------------------------

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Group several operations atomically.  Nested uses join the outer
        transaction; any exception leaving the outermost block rolls back all."""
        with self._lock:
            conn = self._require_conn()
            if self._tx_depth > 0:
                self._tx_depth += 1
                try:
                    yield
                finally:
                    self._tx_depth -= 1
                return
            try:
                conn.execute("BEGIN IMMEDIATE")
            except sqlite3.Error as exc:
                raise DatabaseError(f"Cannot start transaction: {exc}") from exc
            self._tx_depth = 1
            try:
                yield
            except BaseException as exc:
                self._tx_depth = 0
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                if isinstance(exc, sqlite3.Error) and not isinstance(exc, CoreError):
                    raise DatabaseError(f"Database operation failed: {exc}") from exc
                raise
            else:
                self._tx_depth = 0
                try:
                    conn.execute("COMMIT")
                except sqlite3.Error as exc:
                    raise DatabaseError(f"Commit failed: {exc}") from exc

    def _query(self, sql: str, params: Sequence = ()) -> List[tuple]:
        with self._lock:
            try:
                return self._require_conn().execute(sql, params).fetchall()
            except sqlite3.Error as exc:
                raise DatabaseError(f"Database query failed: {exc}") from exc

    # ----- row <-> record --------------------------------------------------

    @staticmethod
    def _record_to_row(record: AppRecord) -> tuple:
        data = record.to_dict()
        return (
            data["app_id"],
            data["name"],
            data["executable_path"],
            data["installer_path"],
            data["prefix_path"],
            data["architecture"],
            data["install_status"],
            data["compat_status"],
            _jdump(data["compat_issues"]),
            _jdump(data["runtime"]),
            _jdump(data["launch_args"]),
            _jdump(data["metadata"]),
            data["created_at"],
            data["updated_at"],
        )

    _COLUMNS = (
        "app_id, name, executable_path, installer_path, prefix_path, architecture, "
        "install_status, compat_status, compat_issues_json, runtime_json, "
        "launch_args_json, metadata_json, created_at, updated_at"
    )

    @staticmethod
    def _row_to_record(row: tuple) -> AppRecord:
        app_id = row[0]
        try:
            return AppRecord.from_dict(
                {
                    "app_id": row[0],
                    "name": row[1],
                    "executable_path": row[2],
                    "installer_path": row[3],
                    "prefix_path": row[4],
                    "architecture": row[5],
                    "install_status": row[6],
                    "compat_status": row[7],
                    "compat_issues": json.loads(row[8]),
                    "runtime": json.loads(row[9]),
                    "launch_args": json.loads(row[10]),
                    "metadata": json.loads(row[11]),
                    "created_at": row[12],
                    "updated_at": row[13],
                }
            )
        except (ValueError, TypeError, ValidationError) as exc:
            raise CorruptRecordError(
                f"Stored record {app_id!r} cannot be decoded: {exc}",
                details={"app_id": app_id},
            ) from exc

    # ----- applications ----------------------------------------------------

    def add_app(self, record: AppRecord) -> AppRecord:
        """Insert a new application.  Raises :class:`DuplicateAppIdError` if the
        identifier exists.  ``updated_at`` is set to now.  Returns the stored record."""
        record.validate()
        stored = record.copy_with(updated_at=utcnow())
        with self.transaction():
            conn = self._require_conn()
            if conn.execute("SELECT 1 FROM apps WHERE app_id = ?", (stored.app_id,)).fetchone():
                raise DuplicateAppIdError(
                    f"An application with id {stored.app_id!r} already exists",
                    details={"app_id": stored.app_id},
                )
            try:
                conn.execute(
                    f"INSERT INTO apps ({self._COLUMNS}) VALUES ({','.join('?' * 14)})",
                    self._record_to_row(stored),
                )
            except sqlite3.IntegrityError as exc:
                raise DuplicateAppIdError(
                    f"An application with id {stored.app_id!r} already exists",
                    details={"app_id": stored.app_id},
                ) from exc
        return stored

    def update_app(self, record: AppRecord) -> AppRecord:
        """Replace an existing application's data.  ``created_at`` is preserved
        from the database; ``updated_at`` is set to now.  Raises
        :class:`AppNotFoundError` if it does not exist."""
        record.validate()
        with self.transaction():
            conn = self._require_conn()
            existing = conn.execute(
                "SELECT created_at FROM apps WHERE app_id = ?", (record.app_id,)
            ).fetchone()
            if existing is None:
                raise AppNotFoundError(
                    f"No application with id {record.app_id!r}",
                    details={"app_id": record.app_id},
                )
            try:
                created = datetime.fromisoformat(existing[0])
            except ValueError:
                created = record.created_at
            stored = record.copy_with(created_at=created, updated_at=utcnow())
            row = self._record_to_row(stored)
            conn.execute(
                "UPDATE apps SET name=?, executable_path=?, installer_path=?, prefix_path=?, "
                "architecture=?, install_status=?, compat_status=?, compat_issues_json=?, "
                "runtime_json=?, launch_args_json=?, metadata_json=?, updated_at=? "
                "WHERE app_id=?",
                row[1:12] + (row[13], row[0]),
            )
        return stored

    def get_app(self, app_id: str) -> AppRecord:
        """Return one application.  Raises :class:`AppNotFoundError` or
        :class:`CorruptRecordError`."""
        app_id = validate_app_id(app_id)
        rows = self._query(f"SELECT {self._COLUMNS} FROM apps WHERE app_id = ?", (app_id,))
        if not rows:
            raise AppNotFoundError(f"No application with id {app_id!r}", details={"app_id": app_id})
        return self._row_to_record(rows[0])

    def has_app(self, app_id: str) -> bool:
        return bool(self._query("SELECT 1 FROM apps WHERE app_id = ?", (app_id,)))

    def list_apps(
        self,
        *,
        install_status: Optional[InstallStatus] = None,
        compat_status: Optional[CompatibilityStatus] = None,
        skip_invalid: bool = False,
    ) -> List[AppRecord]:
        """List applications sorted by name (case-insensitive), then id.

        With ``skip_invalid=True`` undecodable rows are skipped instead of
        raising :class:`CorruptRecordError`; use :meth:`invalid_rows` to see them.
        """
        clauses, params = [], []
        if install_status is not None:
            clauses.append("install_status = ?")
            params.append(InstallStatus.parse(install_status, field_name="install_status").value)
        if compat_status is not None:
            clauses.append("compat_status = ?")
            params.append(
                CompatibilityStatus.parse(compat_status, field_name="compat_status").value
            )
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._query(
            f"SELECT {self._COLUMNS} FROM apps {where} ORDER BY name COLLATE NOCASE, app_id",
            params,
        )
        records = []
        for row in rows:
            try:
                records.append(self._row_to_record(row))
            except CorruptRecordError:
                if not skip_invalid:
                    raise
        return records

    def invalid_rows(self) -> List[Tuple[str, str]]:
        """Return ``(app_id, reason)`` for every row that cannot be decoded."""
        problems = []
        for row in self._query(f"SELECT {self._COLUMNS} FROM apps ORDER BY app_id"):
            try:
                self._row_to_record(row)
            except CorruptRecordError as exc:
                problems.append((str(row[0]), exc.message))
        return problems

    def delete_app(self, app_id: str) -> None:
        """Delete the record and its log rows.  Files on disk are not touched."""
        app_id = validate_app_id(app_id)
        with self.transaction():
            cursor = self._require_conn().execute("DELETE FROM apps WHERE app_id = ?", (app_id,))
            if cursor.rowcount == 0:
                raise AppNotFoundError(
                    f"No application with id {app_id!r}", details={"app_id": app_id}
                )

    def set_install_status(self, app_id: str, status: InstallStatus) -> AppRecord:
        record = self.get_app(app_id)
        record.install_status = InstallStatus.parse(status, field_name="install_status")
        return self.update_app(record)

    def set_compat_status(
        self,
        app_id: str,
        status: CompatibilityStatus,
        issues: Optional[Sequence[CompatibilityIssue]] = None,
    ) -> AppRecord:
        """Set compatibility status; ``issues`` (if given) replaces the issue list."""
        record = self.get_app(app_id)
        record.compat_status = CompatibilityStatus.parse(status, field_name="compat_status")
        if issues is not None:
            record.compat_issues = list(issues)
        return self.update_app(record)

    # ----- logs ------------------------------------------------------------

    def add_log(
        self,
        app_id: str,
        message: str,
        *,
        level: LogLevel = LogLevel.INFO,
        source: str = "windex",
    ) -> AppLogEntry:
        """Append a log line.  Raises :class:`AppNotFoundError` for unknown apps.
        Messages over 16 KiB are truncated.  The core does not redact text."""
        entry = AppLogEntry(app_id=app_id, message=message, level=level, source=source)
        with self.transaction():
            conn = self._require_conn()
            try:
                cursor = conn.execute(
                    "INSERT INTO app_logs (app_id, ts, level, source, message) VALUES (?,?,?,?,?)",
                    (
                        entry.app_id,
                        entry.to_dict()["timestamp"],
                        entry.level.value,
                        entry.source,
                        entry.message,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise AppNotFoundError(
                    f"No application with id {entry.app_id!r}", details={"app_id": entry.app_id}
                ) from exc
            entry.entry_id = cursor.lastrowid
        return entry

    def get_logs(
        self,
        app_id: str,
        *,
        limit: int = 200,
        min_level: Optional[LogLevel] = None,
        newest_first: bool = False,
    ) -> List[AppLogEntry]:
        """Return up to ``limit`` log entries.  By default the *latest* ``limit``
        entries are returned, in chronological order."""
        app_id = validate_app_id(app_id)
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            raise ValidationError(
                "limit: expected a non-negative integer", details={"field": "limit"}
            )
        sql = "SELECT id, ts, level, source, message FROM app_logs WHERE app_id = ?"
        params: list = [app_id]
        if min_level is not None:
            levels = [lv.value for lv in levels_at_least(min_level)]
            sql += f" AND level IN ({','.join('?' * len(levels))})"
            params.extend(levels)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        entries = []
        for entry_id, ts, level, source, message in self._query(sql, params):
            entries.append(
                AppLogEntry(
                    app_id=app_id,
                    message=message,
                    level=level,
                    source=source,
                    timestamp=ts,
                    entry_id=entry_id,
                )
            )
        if not newest_first:
            entries.reverse()
        return entries

    def prune_logs(self, app_id: str, keep: int) -> int:
        """Delete all but the newest ``keep`` log entries; return how many were deleted."""
        app_id = validate_app_id(app_id)
        if isinstance(keep, bool) or not isinstance(keep, int) or keep < 0:
            raise ValidationError(
                "keep: expected a non-negative integer", details={"field": "keep"}
            )
        with self.transaction():
            cursor = self._require_conn().execute(
                "DELETE FROM app_logs WHERE app_id = ? AND id NOT IN "
                "(SELECT id FROM app_logs WHERE app_id = ? ORDER BY id DESC LIMIT ?)",
                (app_id, app_id, keep),
            )
            return cursor.rowcount

    # ----- maintenance -----------------------------------------------------

    def integrity_check(self) -> List[str]:
        """Return SQLite's full integrity-check problems (empty list means healthy)."""
        rows = self._query("PRAGMA integrity_check")
        return [] if rows == [("ok",)] else [str(r[0]) for r in rows]
