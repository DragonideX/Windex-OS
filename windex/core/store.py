"""Small SQLite state store with numbered, forward-only migrations."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from windex.core.errors import StoreMigrationError

_SCHEMA_VERSION = 1


class Store:
    """Own a SQLite connection and expose a minimal JSON key/value store."""

    def __init__(self, database: Path, *, timeout: float = 5.0) -> None:
        self.path = database
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            self._connection = sqlite3.connect(
                self.path, timeout=timeout, isolation_level=None
            )
            self._connection.row_factory = sqlite3.Row
            self._connection.execute("PRAGMA foreign_keys = ON")
            self._connection.execute("PRAGMA busy_timeout = 5000")
            self._connection.execute("PRAGMA journal_mode = WAL")
            try:
                self.path.chmod(0o600)
            except OSError:
                pass
            self.migrate()
        except StoreMigrationError:
            connection = getattr(self, "_connection", None)
            if connection is not None:
                connection.close()
            raise
        except (sqlite3.Error, OSError) as exc:
            connection = getattr(self, "_connection", None)
            if connection is not None:
                connection.close()
            raise StoreMigrationError(
                "Windex could not initialize its local state database.",
                detail=f"{self.path}: {exc}",
            ) from exc

    @property
    def schema_version(self) -> int:
        """Return the latest successfully applied schema version."""
        row = self._connection.execute(
            "SELECT COALESCE(MAX(version), 0) AS version FROM schema_migrations"
        ).fetchone()
        return 0 if row is None else int(row["version"])

    def migrate(self) -> None:
        """Apply pending migrations in order, atomically and without downgrades."""
        try:
            self._connection.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations "
                "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT "
                "(strftime('%Y-%m-%dT%H:%M:%fZ','now')))"
            )
            current = self.schema_version
            if current > _SCHEMA_VERSION:
                raise StoreMigrationError(
                    "The Windex database was created by a newer version.",
                    detail=f"database={current}, supported={_SCHEMA_VERSION}",
                )
            migrations = {
                1: (
                    "CREATE TABLE IF NOT EXISTS kv "
                    "(key TEXT PRIMARY KEY, value_json TEXT NOT NULL, "
                    "updated_at TEXT NOT NULL DEFAULT "
                    "(strftime('%Y-%m-%dT%H:%M:%fZ','now')))"
                )
            }
            for version in range(current + 1, _SCHEMA_VERSION + 1):
                statement = migrations.get(version)
                if statement is None:
                    raise StoreMigrationError(
                        "A required Windex database migration is missing.",
                        detail=f"version={version}",
                    )
                self._connection.execute("BEGIN IMMEDIATE")
                try:
                    self._connection.execute(statement)
                    self._connection.execute(
                        "INSERT INTO schema_migrations(version) VALUES (?)", (version,)
                    )
                    self._connection.execute("COMMIT")
                except sqlite3.Error:
                    self._connection.execute("ROLLBACK")
                    raise
        except StoreMigrationError:
            raise
        except sqlite3.Error as exc:
            raise StoreMigrationError(
                "Windex could not migrate its local state database.",
                detail=str(exc),
            ) from exc

    def set(self, key: str, value: Any) -> None:
        """Store a JSON-serializable value under ``key``."""
        if not key:
            raise ValueError("Store keys must not be empty.")
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        self._connection.execute(
            "INSERT INTO kv(key, value_json) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, "
            "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')",
            (key, encoded),
        )

    def get(self, key: str, default: Any = None) -> Any:
        """Return a decoded value, or ``default`` when the key is absent."""
        row = self._connection.execute(
            "SELECT value_json FROM kv WHERE key = ?", (key,)
        ).fetchone()
        return default if row is None else json.loads(row["value_json"])

    def delete(self, key: str) -> bool:
        """Delete ``key`` and return whether a row was removed."""
        cursor = self._connection.execute("DELETE FROM kv WHERE key = ?", (key,))
        return cursor.rowcount > 0

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._connection.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()
