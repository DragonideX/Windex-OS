"""Windex core data models, shared enums and structured core errors.

Owner: Agent 02 (Core Engineer).

This module is the single source of truth for the shapes that every other
Windex component exchanges: application records, runtime settings, user
preferences and log entries.  It has no dependencies outside the Python
standard library and performs no I/O.

Design rules
------------
* Every model validates itself on construction.  Strings are coerced to enums
  and ``Path`` objects, so callers may pass plain strings.
* Models are mutable dataclasses.  After mutating one, call ``validate()`` (the
  database layer always re-validates before writing).
* ``to_dict()`` returns JSON-safe data; ``from_dict()`` is strict and rejects
  unknown keys, so typos in hand-edited files are reported instead of ignored.
* Secrets are never stored.  Environment variable names, metadata keys and
  launch arguments that look like credentials are rejected.  This is a guard
  against accidental storage, not a guarantee that no secret can be smuggled in
  under an innocuous name.
"""

from __future__ import annotations

import json
import math
import os
import re
import secrets
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, List, Mapping, Optional

__all__ = [
    # errors
    "CoreError",
    "ValidationError",
    "ConfigError",
    "DatabaseError",
    "CorruptDatabaseError",
    "CorruptRecordError",
    "MigrationError",
    "DuplicateAppIdError",
    "AppNotFoundError",
    # enums
    "Architecture",
    "InstallStatus",
    "CompatibilityStatus",
    "RuntimeKind",
    "IssueCode",
    "LogLevel",
    "ThemePreference",
    # models
    "CompatibilityIssue",
    "RuntimeSettings",
    "UserPreferences",
    "AppRecord",
    "AppLogEntry",
    # helpers
    "generate_app_id",
    "validate_app_id",
    "is_sensitive_key",
    "utcnow",
    "levels_at_least",
]


# --------------------------------------------------------------------------
# Structured errors
# --------------------------------------------------------------------------


class CoreError(Exception):
    """Base class for all errors raised by the Windex core layer.

    Every error carries a stable machine-readable ``code`` and a ``details``
    mapping so the GUI/CLI can present it without parsing message text.
    """

    code = "core_error"

    def __init__(self, message: str, *, details: Optional[Mapping[str, Any]] = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = dict(details or {})

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "details": dict(self.details)}


class ValidationError(CoreError, ValueError):
    """A value failed validation.  ``details['field']`` names the field."""

    code = "validation_error"


class ConfigError(CoreError):
    """The configuration file is unreadable, invalid or from a newer Windex."""

    code = "config_error"


class DatabaseError(CoreError):
    """A database operation failed (not corruption)."""

    code = "database_error"


class CorruptDatabaseError(DatabaseError):
    """The database file is corrupt or is not a SQLite database."""

    code = "database_corrupt"


class CorruptRecordError(DatabaseError):
    """A single stored application row cannot be decoded."""

    code = "record_corrupt"


class MigrationError(CoreError):
    """A schema or configuration migration failed or is not possible."""

    code = "migration_error"


class DuplicateAppIdError(DatabaseError):
    """An application with the same identifier already exists."""

    code = "duplicate_app_id"


class AppNotFoundError(DatabaseError):
    """No application exists with the given identifier."""

    code = "app_not_found"


def _fail(field_name: str, message: str) -> ValidationError:
    return ValidationError(f"{field_name}: {message}", details={"field": field_name})


# --------------------------------------------------------------------------
# Enums
# --------------------------------------------------------------------------


class _ValueEnum(str, Enum):
    """String enum with a forgiving, error-reporting ``parse``."""

    def __str__(self) -> str:  # pragma: no cover - trivial
        return str(self.value)

    @classmethod
    def parse(cls, value: Any, *, field_name: str = "value"):
        if isinstance(value, cls):
            return value
        if isinstance(value, str):
            try:
                return cls(value.strip().lower())
            except ValueError:
                pass
        allowed = ", ".join(m.value for m in cls)
        raise _fail(field_name, f"{value!r} is not valid; expected one of: {allowed}")


class Architecture(_ValueEnum):
    """CPU architecture of the Windows application."""

    X86 = "x86"
    X64 = "x64"
    ARM32 = "arm32"
    ARM64 = "arm64"
    UNKNOWN = "unknown"


class InstallStatus(_ValueEnum):
    NOT_INSTALLED = "not_installed"
    INSTALLING = "installing"
    INSTALLED = "installed"
    FAILED = "failed"
    UNINSTALLING = "uninstalling"
    BROKEN = "broken"  # recorded as installed but files/prefix are missing or damaged


class CompatibilityStatus(_ValueEnum):
    UNKNOWN = "unknown"
    SUPPORTED = "supported"
    PARTIAL = "partial"
    UNSUPPORTED = "unsupported"


class RuntimeKind(_ValueEnum):
    """Compatibility runtime.  ``AUTO`` means Windex has not chosen yet."""

    AUTO = "auto"
    WINE = "wine"
    PROTON = "proton"
    UMU = "umu"


class IssueCode(_ValueEnum):
    """Why an application is partially or fully unsupported."""

    KERNEL_DRIVER = "kernel_driver"
    ANTICHEAT = "anticheat"
    DRM = "drm"
    WINDOWS_SERVICE = "windows_service"
    HARDWARE_DRIVER = "hardware_driver"
    MICROSOFT_COMPONENT = "microsoft_component"
    OTHER = "other"


class LogLevel(_ValueEnum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class ThemePreference(_ValueEnum):
    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


_LEVEL_ORDER = [LogLevel.DEBUG, LogLevel.INFO, LogLevel.WARNING, LogLevel.ERROR]


def levels_at_least(level: LogLevel) -> List[LogLevel]:
    """Return ``level`` and every more severe level."""
    return _LEVEL_ORDER[_LEVEL_ORDER.index(LogLevel.parse(level, field_name="level")) :]


# --------------------------------------------------------------------------
# Generic validators
# --------------------------------------------------------------------------

_APP_ID_RE = re.compile(r"^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$")
_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_DLL_NAME_RE = re.compile(r"^\*?[A-Za-z0-9_.+-]{1,64}$")
_DLL_MODES = {"n", "b", "d", "native", "builtin", "disabled"}
_WINVER_RE = re.compile(r"^[a-z0-9_.-]{1,32}$")
_LANG_RE = re.compile(r"^[A-Za-z]{2,3}(?:[_-][A-Za-z0-9]{2,8})*$")
_SENSITIVE_WORDS = (
    r"pass(?:word|wd|phrase)|secret|token|api[_-]?key|credential"
    r"|private[_-]?key|authorization|bearer"
)
_SENSITIVE_KEY_RE = re.compile(_SENSITIVE_WORDS, re.IGNORECASE)
_SENSITIVE_ARG_RE = re.compile(
    rf"^[-/]{{1,2}}[^=:\s]*(?:{_SENSITIVE_WORDS})[^=:\s]*[=:]", re.IGNORECASE
)
_URL_CREDENTIALS_RE = re.compile(r"://[^/\s:@]+:[^/\s@]+@")

MAX_LAUNCH_ARGS = 256
MAX_ARG_LENGTH = 4096
MAX_ENV_ENTRIES = 128
MAX_METADATA_BYTES = 64 * 1024


def is_sensitive_key(name: str) -> bool:
    """True if ``name`` looks like the name of a credential."""
    return bool(_SENSITIVE_KEY_RE.search(name))


def utcnow() -> datetime:
    """Current UTC time, timezone-aware, truncated to whole seconds."""
    return datetime.now(timezone.utc).replace(microsecond=0)


def _clean_text(
    value: Any, field_name: str, *, min_len: int = 0, max_len: int = 256, strip: bool = True
) -> str:
    if not isinstance(value, str):
        raise _fail(field_name, f"expected a string, got {type(value).__name__}")
    text = value.strip() if strip else value
    if len(text) < min_len:
        raise _fail(field_name, f"must be at least {min_len} character(s)")
    if len(text) > max_len:
        raise _fail(field_name, f"must be at most {max_len} characters")
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise _fail(field_name, "must not contain control characters")
    return text


def _opt_text(value: Any, field_name: str, *, max_len: int = 256) -> Optional[str]:
    if value is None:
        return None
    return _clean_text(value, field_name, min_len=1, max_len=max_len)


def _opt_bool(value: Any, field_name: str) -> Optional[bool]:
    if value is None or isinstance(value, bool):
        return value
    raise _fail(field_name, f"expected true, false or null, got {value!r}")


def _bool(value: Any, field_name: str) -> bool:
    if isinstance(value, bool):
        return value
    raise _fail(field_name, f"expected true or false, got {value!r}")


def _int_in_range(value: Any, field_name: str, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _fail(field_name, f"expected an integer, got {value!r}")
    if not lo <= value <= hi:
        raise _fail(field_name, f"must be between {lo} and {hi}")
    return value


def _opt_path(value: Any, field_name: str) -> Optional[Path]:
    if value is None:
        return None
    if not isinstance(value, (str, os.PathLike)):
        raise _fail(field_name, f"expected a path, got {type(value).__name__}")
    text = os.fspath(value)
    if not isinstance(text, str):
        raise _fail(field_name, "bytes paths are not supported")
    if text == "" or "\x00" in text or len(text) > 4096:
        raise _fail(field_name, "invalid path")
    path = Path(text)
    if not path.is_absolute():
        raise _fail(field_name, f"must be an absolute path, got {text!r}")
    return path


def _check_mapping(value: Any, field_name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise _fail(field_name, f"expected an object, got {type(value).__name__}")
    return value


def _reject_unknown(data: Mapping[str, Any], allowed: Iterable[str], context: str) -> None:
    unknown = sorted(set(data) - set(allowed))
    if unknown:
        raise _fail(context, f"unknown key(s): {', '.join(map(str, unknown))}")


def _parse_datetime(value: Any, field_name: str) -> datetime:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            raise _fail(field_name, f"{value!r} is not an ISO-8601 timestamp") from None
    else:
        raise _fail(field_name, f"expected a timestamp, got {type(value).__name__}")
    if dt.tzinfo is None:
        raise _fail(field_name, "timestamp must include a UTC offset")
    return dt.astimezone(timezone.utc).replace(microsecond=0)


def _format_datetime(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


# --------------------------------------------------------------------------
# Application identifiers
# --------------------------------------------------------------------------


def validate_app_id(app_id: Any) -> str:
    """Validate and return an application identifier.

    Identifiers are 1-64 chars of ``[a-z0-9._-]``, start and end with an
    alphanumeric, and are therefore safe to use as a directory name (no path
    separators, no ``.``/``..``).
    """
    if not isinstance(app_id, str) or not _APP_ID_RE.match(app_id):
        raise _fail(
            "app_id",
            f"{app_id!r} is invalid; use 1-64 chars of a-z, 0-9, '.', '_', '-', "
            "starting and ending with a letter or digit",
        )
    return app_id


def generate_app_id(name: str) -> str:
    """Create a new unique identifier: ``<slug-of-name>-<8 random hex chars>``."""
    slug = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:40].strip("-")
    return f"{slug or 'app'}-{secrets.token_hex(4)}"


# --------------------------------------------------------------------------
# Compatibility issues
# --------------------------------------------------------------------------


@dataclass
class CompatibilityIssue:
    """A concrete reason an application may not work, reported honestly."""

    code: IssueCode
    message: str

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        self.code = IssueCode.parse(self.code, field_name="compat_issue.code")
        self.message = _clean_text(self.message, "compat_issue.message", min_len=1, max_len=1000)

    def to_dict(self) -> dict:
        return {"code": self.code.value, "message": self.message}

    @classmethod
    def from_dict(cls, data: Any) -> "CompatibilityIssue":
        data = _check_mapping(data, "compat_issue")
        _reject_unknown(data, ("code", "message"), "compat_issue")
        if "code" not in data or "message" not in data:
            raise _fail("compat_issue", "'code' and 'message' are required")
        return cls(code=data["code"], message=data["message"])


# --------------------------------------------------------------------------
# Runtime settings
# --------------------------------------------------------------------------


def _validate_dll_overrides(value: Any) -> dict:
    overrides = _check_mapping(value, "runtime.dll_overrides")
    result = {}
    for name, mode in overrides.items():
        if not isinstance(name, str) or not _DLL_NAME_RE.match(name):
            raise _fail("runtime.dll_overrides", f"invalid DLL name {name!r}")
        if not isinstance(mode, str):
            raise _fail("runtime.dll_overrides", f"mode for {name!r} must be a string")
        cleaned = mode.strip().lower().replace(" ", "")
        parts = cleaned.split(",") if cleaned else []
        if len(parts) > 2 or any(p not in _DLL_MODES for p in parts):
            raise _fail(
                "runtime.dll_overrides",
                f"invalid mode {mode!r} for {name!r}; use n, b, d, native, builtin, "
                "disabled, optionally two comma-separated, or empty",
            )
        result[name] = cleaned
    return result


def _validate_env(value: Any) -> dict:
    env = _check_mapping(value, "runtime.env")
    if len(env) > MAX_ENV_ENTRIES:
        raise _fail("runtime.env", f"at most {MAX_ENV_ENTRIES} entries")
    result = {}
    for name, val in env.items():
        if not isinstance(name, str) or not _ENV_NAME_RE.match(name):
            raise _fail("runtime.env", f"invalid variable name {name!r}")
        if is_sensitive_key(name):
            raise _fail(
                "runtime.env",
                f"{name!r} looks like a credential; Windex does not store secrets",
            )
        if not isinstance(val, str) or "\x00" in val or len(val) > 8192:
            raise _fail("runtime.env", f"invalid value for {name!r}")
        if _URL_CREDENTIALS_RE.search(val):
            raise _fail("runtime.env", f"value of {name!r} contains URL credentials")
        result[name] = val
    return result


@dataclass
class RuntimeSettings:
    """Per-application (or default) compatibility runtime settings.

    Tri-state flags (``True``/``False``/``None``): ``None`` means "let the runtime
    manager decide".  ``runtime_version`` is an opaque label (for example
    ``"wine-9.22"`` or ``"GE-Proton9-20"``) interpreted by the runtime manager.
    """

    kind: RuntimeKind = RuntimeKind.AUTO
    runtime_version: Optional[str] = None
    dxvk: Optional[bool] = None
    vkd3d: Optional[bool] = None
    esync: Optional[bool] = None
    fsync: Optional[bool] = None
    windows_version: Optional[str] = None
    dll_overrides: dict = field(default_factory=dict)
    env: dict = field(default_factory=dict)

    _FIELDS = (
        "kind",
        "runtime_version",
        "dxvk",
        "vkd3d",
        "esync",
        "fsync",
        "windows_version",
        "dll_overrides",
        "env",
    )

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        self.kind = RuntimeKind.parse(self.kind, field_name="runtime.kind")
        self.runtime_version = _opt_text(
            self.runtime_version, "runtime.runtime_version", max_len=128
        )
        self.dxvk = _opt_bool(self.dxvk, "runtime.dxvk")
        self.vkd3d = _opt_bool(self.vkd3d, "runtime.vkd3d")
        self.esync = _opt_bool(self.esync, "runtime.esync")
        self.fsync = _opt_bool(self.fsync, "runtime.fsync")
        winver = _opt_text(self.windows_version, "runtime.windows_version", max_len=32)
        if winver is not None:
            winver = winver.lower()
            if not _WINVER_RE.match(winver):
                raise _fail("runtime.windows_version", f"invalid value {winver!r}")
        self.windows_version = winver
        self.dll_overrides = _validate_dll_overrides(self.dll_overrides)
        self.env = _validate_env(self.env)

    def to_dict(self) -> dict:
        return {
            "kind": self.kind.value,
            "runtime_version": self.runtime_version,
            "dxvk": self.dxvk,
            "vkd3d": self.vkd3d,
            "esync": self.esync,
            "fsync": self.fsync,
            "windows_version": self.windows_version,
            "dll_overrides": dict(self.dll_overrides),
            "env": dict(self.env),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "RuntimeSettings":
        data = _check_mapping(data, "runtime")
        _reject_unknown(data, cls._FIELDS, "runtime")
        return cls(**{k: data[k] for k in cls._FIELDS if k in data})


# --------------------------------------------------------------------------
# User preferences
# --------------------------------------------------------------------------


@dataclass
class UserPreferences:
    """User-level preferences.

    Deliberately absent: any switch that disables the untrusted-file warning or
    confirmation.  Those are mandatory by project requirement 5.
    """

    language: Optional[str] = None
    theme: ThemePreference = ThemePreference.SYSTEM
    default_runtime: RuntimeKind = RuntimeKind.AUTO
    log_retention_per_app: int = 1000
    show_advanced_options: bool = False

    _FIELDS = (
        "language",
        "theme",
        "default_runtime",
        "log_retention_per_app",
        "show_advanced_options",
    )

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        if self.language is not None:
            lang = _clean_text(self.language, "preferences.language", min_len=2, max_len=32)
            if not _LANG_RE.match(lang):
                raise _fail(
                    "preferences.language", f"{lang!r} is not a locale such as 'en' or 'pt_BR'"
                )
            self.language = lang
        self.theme = ThemePreference.parse(self.theme, field_name="preferences.theme")
        self.default_runtime = RuntimeKind.parse(
            self.default_runtime, field_name="preferences.default_runtime"
        )
        self.log_retention_per_app = _int_in_range(
            self.log_retention_per_app, "preferences.log_retention_per_app", 0, 100_000
        )
        self.show_advanced_options = _bool(
            self.show_advanced_options, "preferences.show_advanced_options"
        )

    def to_dict(self) -> dict:
        return {
            "language": self.language,
            "theme": self.theme.value,
            "default_runtime": self.default_runtime.value,
            "log_retention_per_app": self.log_retention_per_app,
            "show_advanced_options": self.show_advanced_options,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "UserPreferences":
        data = _check_mapping(data, "preferences")
        _reject_unknown(data, cls._FIELDS, "preferences")
        return cls(**{k: data[k] for k in cls._FIELDS if k in data})


# --------------------------------------------------------------------------
# Application record
# --------------------------------------------------------------------------


def _validate_launch_args(value: Any) -> List[str]:
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
        raise _fail("launch_args", "expected a list of strings")
    if len(value) > MAX_LAUNCH_ARGS:
        raise _fail("launch_args", f"at most {MAX_LAUNCH_ARGS} arguments")
    args = []
    for i, arg in enumerate(value):
        if not isinstance(arg, str) or "\x00" in arg or len(arg) > MAX_ARG_LENGTH:
            raise _fail("launch_args", f"argument {i} is invalid")
        if _SENSITIVE_ARG_RE.match(arg) or _URL_CREDENTIALS_RE.search(arg):
            raise _fail(
                "launch_args",
                f"argument {i} looks like it carries a credential; Windex does not store secrets",
            )
        args.append(arg)
    return args


def _validate_json_value(value: Any, where: str, depth: int = 0) -> Any:
    if depth > 6:
        raise _fail(where, "nested too deeply")
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _fail(where, "NaN and infinity are not allowed")
        return value
    if isinstance(value, (list, tuple)):
        return [_validate_json_value(v, where, depth + 1) for v in value]
    if isinstance(value, Mapping):
        out = {}
        for k, v in value.items():
            if not isinstance(k, str):
                raise _fail(where, f"keys must be strings, got {k!r}")
            if is_sensitive_key(k):
                raise _fail(
                    where, f"key {k!r} looks like a credential; Windex does not store secrets"
                )
            out[k] = _validate_json_value(v, where, depth + 1)
        return out
    raise _fail(where, f"unsupported value of type {type(value).__name__}")


@dataclass
class AppRecord:
    """One managed Windows application.

    ``executable_path``, ``installer_path`` and ``prefix_path`` are absolute
    paths on the *host* filesystem (for an installed app the executable normally
    lives under the prefix's ``drive_c``).
    """

    app_id: str
    name: str
    executable_path: Optional[Path] = None
    installer_path: Optional[Path] = None
    prefix_path: Optional[Path] = None
    architecture: Architecture = Architecture.UNKNOWN
    install_status: InstallStatus = InstallStatus.NOT_INSTALLED
    compat_status: CompatibilityStatus = CompatibilityStatus.UNKNOWN
    compat_issues: List[CompatibilityIssue] = field(default_factory=list)
    runtime: RuntimeSettings = field(default_factory=RuntimeSettings)
    launch_args: List[str] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)

    _FIELDS = (
        "app_id",
        "name",
        "executable_path",
        "installer_path",
        "prefix_path",
        "architecture",
        "install_status",
        "compat_status",
        "compat_issues",
        "runtime",
        "launch_args",
        "metadata",
        "created_at",
        "updated_at",
    )

    def __post_init__(self) -> None:
        self.validate()

    @classmethod
    def new(cls, name: str, **kwargs: Any) -> "AppRecord":
        """Create a record with a freshly generated identifier."""
        kwargs.setdefault("app_id", generate_app_id(name))
        return cls(name=name, **kwargs)

    def validate(self) -> None:
        self.app_id = validate_app_id(self.app_id)
        self.name = _clean_text(self.name, "name", min_len=1, max_len=128)
        self.executable_path = _opt_path(self.executable_path, "executable_path")
        self.installer_path = _opt_path(self.installer_path, "installer_path")
        self.prefix_path = _opt_path(self.prefix_path, "prefix_path")
        self.architecture = Architecture.parse(self.architecture, field_name="architecture")
        self.install_status = InstallStatus.parse(self.install_status, field_name="install_status")
        self.compat_status = CompatibilityStatus.parse(
            self.compat_status, field_name="compat_status"
        )
        if not isinstance(self.compat_issues, (list, tuple)):
            raise _fail("compat_issues", "expected a list")
        self.compat_issues = [
            i if isinstance(i, CompatibilityIssue) else CompatibilityIssue.from_dict(i)
            for i in self.compat_issues
        ]
        for issue in self.compat_issues:
            issue.validate()
        if isinstance(self.runtime, Mapping):
            self.runtime = RuntimeSettings.from_dict(self.runtime)
        if not isinstance(self.runtime, RuntimeSettings):
            raise _fail("runtime", "expected RuntimeSettings")
        self.runtime.validate()
        self.launch_args = _validate_launch_args(self.launch_args)
        meta = _check_mapping(self.metadata, "metadata")
        self.metadata = _validate_json_value(dict(meta), "metadata")
        if len(json.dumps(self.metadata, ensure_ascii=False).encode("utf-8")) > MAX_METADATA_BYTES:
            raise _fail("metadata", f"larger than {MAX_METADATA_BYTES} bytes")
        self.created_at = _parse_datetime(self.created_at, "created_at")
        self.updated_at = _parse_datetime(self.updated_at, "updated_at")

    def copy_with(self, **changes: Any) -> "AppRecord":
        """Return a validated copy with the given fields replaced."""
        return replace(self, **changes)

    def to_dict(self) -> dict:
        return {
            "app_id": self.app_id,
            "name": self.name,
            "executable_path": str(self.executable_path) if self.executable_path else None,
            "installer_path": str(self.installer_path) if self.installer_path else None,
            "prefix_path": str(self.prefix_path) if self.prefix_path else None,
            "architecture": self.architecture.value,
            "install_status": self.install_status.value,
            "compat_status": self.compat_status.value,
            "compat_issues": [i.to_dict() for i in self.compat_issues],
            "runtime": self.runtime.to_dict(),
            "launch_args": list(self.launch_args),
            "metadata": dict(self.metadata),
            "created_at": _format_datetime(self.created_at),
            "updated_at": _format_datetime(self.updated_at),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "AppRecord":
        data = _check_mapping(data, "app")
        _reject_unknown(data, cls._FIELDS, "app")
        for required in ("app_id", "name"):
            if required not in data:
                raise _fail("app", f"'{required}' is required")
        return cls(**{k: data[k] for k in cls._FIELDS if k in data})


# --------------------------------------------------------------------------
# Log entries
# --------------------------------------------------------------------------

MAX_LOG_MESSAGE_CHARS = 16 * 1024


@dataclass
class AppLogEntry:
    """One stored log line for an application.

    The core does **not** redact log text.  Producers must not log secrets.
    """

    app_id: str
    message: str
    level: LogLevel = LogLevel.INFO
    source: str = "windex"
    timestamp: datetime = field(default_factory=utcnow)
    entry_id: Optional[int] = None  # assigned by the database

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        self.app_id = validate_app_id(self.app_id)
        self.level = LogLevel.parse(self.level, field_name="log.level")
        self.source = _clean_text(self.source, "log.source", min_len=1, max_len=64)
        if not isinstance(self.message, str):
            raise _fail("log.message", "expected a string")
        message = self.message.replace("\x00", "")
        if len(message) > MAX_LOG_MESSAGE_CHARS:
            message = message[: MAX_LOG_MESSAGE_CHARS - 12] + " [truncated]"
        self.message = message
        self.timestamp = _parse_datetime(self.timestamp, "log.timestamp")

    def to_dict(self) -> dict:
        return {
            "entry_id": self.entry_id,
            "app_id": self.app_id,
            "timestamp": _format_datetime(self.timestamp),
            "level": self.level.value,
            "source": self.source,
            "message": self.message,
        }
