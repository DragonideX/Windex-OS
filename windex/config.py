"""Windex configuration: standard paths, the config model, loading, validation,
migration and atomic saving.

Owner: Agent 02 (Core Engineer).  Standard library only.

Behaviour summary
-----------------
* A missing config file is not an error: defaults are returned and nothing is
  written until the caller calls :func:`save_config`.
* An unreadable file (permissions, directory in its place) always raises
  :class:`ConfigError`.
* A file whose *content* is invalid (bad JSON, wrong types, unknown keys)
  raises :class:`ConfigError` by default.  With ``on_invalid="reset"`` the bad
  file is renamed to ``config.json.invalid-<timestamp>`` (never deleted) and
  defaults are returned.
* A file written by a *newer* Windex (``schema_version`` above what this build
  understands) always raises :class:`ConfigError`, even with ``on_invalid="reset"``,
  because it is not invalid and must not be clobbered.
* Older files are migrated step by step.  Before the migrated file is written
  back, the original is copied to ``config.json.bak-v<old>[-N]``.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from .models import (
    ConfigError,
    MigrationError,
    RuntimeSettings,
    UserPreferences,
    ValidationError,
    _check_mapping,
    _reject_unknown,
)

__all__ = [
    "APP_DIR_NAME",
    "CONFIG_FILE_NAME",
    "DATABASE_FILE_NAME",
    "CURRENT_CONFIG_SCHEMA_VERSION",
    "MAX_CONFIG_BYTES",
    "WindexPaths",
    "WindexConfig",
    "ConfigLoadResult",
    "CONFIG_MIGRATIONS",
    "migrate_config_data",
    "load_config",
    "save_config",
]

APP_DIR_NAME = "windex"
CONFIG_FILE_NAME = "config.json"
DATABASE_FILE_NAME = "windex.db"
CURRENT_CONFIG_SCHEMA_VERSION = 1
MAX_CONFIG_BYTES = 1024 * 1024


# --------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class WindexPaths:
    """Where Windex keeps its files.  No path is hardcoded; all derive from
    environment variables or the user's home directory.

    ===============  =========================================  ==================
    Attribute        Default                                    Override
    ===============  =========================================  ==================
    ``config_dir``   ``$XDG_CONFIG_HOME/windex``                ``WINDEX_CONFIG_DIR``
    ``data_dir``     ``$XDG_DATA_HOME/windex``                  ``WINDEX_DATA_DIR``
    ``state_dir``    ``$XDG_STATE_HOME/windex``                 ``WINDEX_STATE_DIR``
    ===============  =========================================  ==================

    XDG variables that are empty or not absolute are ignored, per the XDG spec.
    """

    config_dir: Path
    data_dir: Path
    state_dir: Path

    @property
    def config_file(self) -> Path:
        return self.config_dir / CONFIG_FILE_NAME

    @property
    def database_file(self) -> Path:
        return self.data_dir / DATABASE_FILE_NAME

    @property
    def prefixes_dir(self) -> Path:
        """Parent directory for per-application Wine prefixes."""
        return self.data_dir / "prefixes"

    @property
    def logs_dir(self) -> Path:
        return self.state_dir / "logs"

    @classmethod
    def from_environment(
        cls, env: Optional[Mapping[str, str]] = None, home: Optional[Path] = None
    ) -> "WindexPaths":
        env = os.environ if env is None else env
        home = Path.home() if home is None else Path(home)

        def pick(override: str, xdg: str, fallback: Path) -> Path:
            for name in (override, xdg):
                raw = env.get(name, "")
                if raw and os.path.isabs(raw):
                    base = Path(raw)
                    return base if name == override else base / APP_DIR_NAME
            return fallback / APP_DIR_NAME

        return cls(
            config_dir=pick("WINDEX_CONFIG_DIR", "XDG_CONFIG_HOME", home / ".config"),
            data_dir=pick("WINDEX_DATA_DIR", "XDG_DATA_HOME", home / ".local" / "share"),
            state_dir=pick("WINDEX_STATE_DIR", "XDG_STATE_HOME", home / ".local" / "state"),
        )

    @classmethod
    def under(cls, root: Path) -> "WindexPaths":
        """Self-contained layout below ``root`` (tests, portable installs)."""
        root = Path(root)
        return cls(config_dir=root / "config", data_dir=root / "data", state_dir=root / "state")

    def ensure_dirs(self) -> None:
        """Create all directories with owner-only permissions (0700)."""
        for directory in (
            self.config_dir,
            self.data_dir,
            self.state_dir,
            self.prefixes_dir,
            self.logs_dir,
        ):
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)


# --------------------------------------------------------------------------
# Config model
# --------------------------------------------------------------------------


@dataclass
class WindexConfig:
    """Top-level configuration file contents."""

    preferences: UserPreferences = field(default_factory=UserPreferences)
    default_runtime: RuntimeSettings = field(default_factory=RuntimeSettings)
    schema_version: int = CURRENT_CONFIG_SCHEMA_VERSION

    _KEYS = ("schema_version", "preferences", "default_runtime")

    def validate(self) -> None:
        self.preferences.validate()
        self.default_runtime.validate()
        if self.schema_version != CURRENT_CONFIG_SCHEMA_VERSION:
            raise ValidationError(
                f"schema_version: expected {CURRENT_CONFIG_SCHEMA_VERSION}, "
                f"got {self.schema_version!r}",
                details={"field": "schema_version"},
            )

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "preferences": self.preferences.to_dict(),
            "default_runtime": self.default_runtime.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "WindexConfig":
        data = _check_mapping(data, "config")
        _reject_unknown(data, cls._KEYS, "config")
        config = cls(
            preferences=UserPreferences.from_dict(data.get("preferences", {})),
            default_runtime=RuntimeSettings.from_dict(data.get("default_runtime", {})),
            schema_version=data.get("schema_version", CURRENT_CONFIG_SCHEMA_VERSION),
        )
        config.validate()
        return config


# --------------------------------------------------------------------------
# Migrations
# --------------------------------------------------------------------------

ConfigMigration = Callable[[Dict[str, Any]], Dict[str, Any]]


def _migrate_0_to_1(data: Dict[str, Any]) -> Dict[str, Any]:
    """Unversioned file -> version 1.

    ASSUMPTION: the shape of any pre-existing v0.1 config file was not available
    when this was written.  This step therefore only keeps the top-level keys
    that version 1 defines (``preferences``, ``default_runtime``) and stamps the
    version; anything else is dropped from the migrated file.  The original is
    always preserved in the ``.bak-v0`` copy made by :func:`load_config`.  If the
    real v0.1 format carries data worth keeping, extend this function.
    """
    migrated: Dict[str, Any] = {k: data[k] for k in ("preferences", "default_runtime") if k in data}
    migrated["schema_version"] = 1
    return migrated


# Maps FROM-version -> function producing FROM-version + 1.
CONFIG_MIGRATIONS: Dict[int, ConfigMigration] = {0: _migrate_0_to_1}


def migrate_config_data(
    data: Dict[str, Any],
    *,
    migrations: Optional[Mapping[int, ConfigMigration]] = None,
    target: int = CURRENT_CONFIG_SCHEMA_VERSION,
) -> tuple:
    """Migrate raw config data to ``target``.

    Returns ``(new_data, applied_from_versions)``.  The input is not mutated.
    Raises :class:`MigrationError` if a step is missing, fails, or does not
    advance the version by exactly one.
    """
    migrations = CONFIG_MIGRATIONS if migrations is None else migrations
    current = _read_version(data)
    if current > target:
        raise ConfigError(
            f"Configuration schema version {current} is newer than this Windex "
            f"supports ({target}). Update Windex; the file was left untouched.",
            details={"found": current, "supported": target},
        )
    working: Dict[str, Any] = json.loads(json.dumps(data))
    applied: List[int] = []
    while current < target:
        step = migrations.get(current)
        if step is None:
            raise MigrationError(
                f"No configuration migration from version {current}",
                details={"from": current, "to": current + 1},
            )
        try:
            working = step(json.loads(json.dumps(working)))
        except Exception as exc:  # noqa: BLE001 - report any migration failure
            raise MigrationError(
                f"Configuration migration {current} -> {current + 1} failed: {exc}",
                details={"from": current, "to": current + 1},
            ) from exc
        if not isinstance(working, dict) or working.get("schema_version") != current + 1:
            raise MigrationError(
                f"Configuration migration {current} -> {current + 1} did not set "
                f"schema_version to {current + 1}",
                details={"from": current, "to": current + 1},
            )
        applied.append(current)
        current += 1
    return working, applied


def _read_version(data: Mapping[str, Any]) -> int:
    version = data.get("schema_version", 0)
    if isinstance(version, bool) or not isinstance(version, int) or version < 0:
        raise ValidationError(
            f"schema_version: expected a non-negative integer, got {version!r}",
            details={"field": "schema_version"},
        )
    return version


# --------------------------------------------------------------------------
# Load / save
# --------------------------------------------------------------------------


@dataclass
class ConfigLoadResult:
    """Outcome of :func:`load_config`.

    ``source`` is ``"file"``, ``"defaults"`` (no file existed) or ``"reset"``
    (file was invalid and quarantined).  ``backup_path`` is the pre-migration
    backup or the quarantined file, when one was made.
    """

    config: WindexConfig
    source: str
    migrated_from: Optional[int] = None
    backup_path: Optional[Path] = None
    warnings: List[str] = field(default_factory=list)


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _unique_path(base: Path) -> Path:
    if not base.exists():
        return base
    for n in range(1, 1000):
        candidate = base.with_name(f"{base.name}-{n}")
        if not candidate.exists():
            return candidate
    raise ConfigError(f"Could not find a free backup name next to {base}")


def load_config(
    path: Path,
    *,
    on_invalid: str = "raise",
    migrations: Optional[Mapping[int, ConfigMigration]] = None,
    persist_migration: bool = True,
) -> ConfigLoadResult:
    """Load, validate and (if needed) migrate the configuration file.

    :param on_invalid: ``"raise"`` (default) or ``"reset"``; see module docs.
    :param migrations: override the migration table (used by tests).
    :param persist_migration: write the migrated config back (after backing up
        the original).  When ``False`` the file on disk is never modified.
    """
    if on_invalid not in ("raise", "reset"):
        raise ValueError("on_invalid must be 'raise' or 'reset'")
    path = Path(path)

    if not path.exists():
        return ConfigLoadResult(WindexConfig(), source="defaults")

    try:
        if not path.is_file():
            raise ConfigError(
                f"Configuration path is not a regular file: {path}", details={"path": str(path)}
            )
        if path.stat().st_size > MAX_CONFIG_BYTES:
            raise ConfigError(
                f"Configuration file is larger than {MAX_CONFIG_BYTES} bytes: {path}",
                details={"path": str(path)},
            )
        raw = path.read_bytes()
    except ConfigError:
        raise
    except OSError as exc:
        raise ConfigError(
            f"Cannot read configuration file {path}: {exc}", details={"path": str(path)}
        ) from exc

    try:
        return _parse_and_migrate(path, raw, migrations, persist_migration)
    except ConfigError:
        raise  # includes "newer than supported": never reset
    except (ValidationError, MigrationError, ValueError) as exc:
        if on_invalid == "raise":
            details = {"path": str(path)}
            details.update(getattr(exc, "details", {}) or {})
            raise ConfigError(f"Invalid configuration in {path}: {exc}", details=details) from exc
        quarantine = _unique_path(path.with_name(f"{path.name}.invalid-{_stamp()}"))
        try:
            os.replace(path, quarantine)
        except OSError as os_exc:
            raise ConfigError(
                f"Configuration is invalid ({exc}) and could not be moved aside: {os_exc}",
                details={"path": str(path)},
            ) from os_exc
        return ConfigLoadResult(
            WindexConfig(),
            source="reset",
            backup_path=quarantine,
            warnings=[f"Invalid configuration moved to {quarantine}: {exc}"],
        )


def _parse_and_migrate(
    path: Path,
    raw: bytes,
    migrations: Optional[Mapping[int, ConfigMigration]],
    persist: bool,
) -> ConfigLoadResult:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValidationError(f"file is not valid UTF-8: {exc}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValidationError(f"file is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValidationError("top level of the file must be a JSON object")

    original_version = _read_version(data)  # ValidationError if malformed
    migrated, applied = migrate_config_data(data, migrations=migrations)
    config = WindexConfig.from_dict(migrated)  # validate BEFORE touching disk

    result = ConfigLoadResult(config, source="file")
    if applied:
        result.migrated_from = original_version
        if persist:
            backup = _unique_path(path.with_name(f"{path.name}.bak-v{original_version}"))
            try:
                shutil.copy2(path, backup)
                save_config(config, path)
            except OSError as exc:
                raise ConfigError(
                    f"Configuration was migrated in memory but could not be saved: {exc}",
                    details={"path": str(path)},
                ) from exc
            result.backup_path = backup
        else:
            result.warnings.append("Migrated in memory only; file on disk unchanged.")
    return result


def save_config(config: WindexConfig, path: Path) -> None:
    """Validate and atomically write ``config`` (mode 0600, fsync'd, then renamed)."""
    config.validate()
    path = Path(path)
    payload = (json.dumps(config.to_dict(), indent=2, sort_keys=True) + "\n").encode("utf-8")
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    except OSError as exc:
        raise ConfigError(
            f"Cannot write configuration file {path}: {exc}", details={"path": str(path)}
        ) from exc
