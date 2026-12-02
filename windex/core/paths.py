"""Canonical, XDG-aware filesystem locations owned by Windex OS."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


def _absolute_env_path(value: str | None, fallback: Path) -> Path:
    """Return an absolute environment path, or the supplied fallback."""
    if not value:
        return fallback
    candidate = Path(value).expanduser()
    return candidate if candidate.is_absolute() else fallback


@dataclass(frozen=True, slots=True)
class WindexPaths:
    """All filesystem locations used by Windex.

    Paths are calculated without creating directories. Call
    :func:`ensure_directories` at an explicit application startup boundary.
    """

    config_dir: Path
    config_file: Path
    data_dir: Path
    state_dir: Path
    prefixes_dir: Path
    runtimes_dir: Path
    database_file: Path
    runs_dir: Path
    user_compat_dir: Path
    system_compat_dir: Path

    @classmethod
    def discover(
        cls,
        *,
        home: Path | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> WindexPaths:
        """Resolve standard Windex paths, allowing deterministic test inputs."""
        env = os.environ if environ is None else environ
        user_home = (home or Path(env.get("HOME", str(Path.home())))).expanduser()
        config_home = _absolute_env_path(env.get("XDG_CONFIG_HOME"), user_home / ".config")
        data_home = _absolute_env_path(env.get("XDG_DATA_HOME"), user_home / ".local/share")
        state_home = _absolute_env_path(env.get("XDG_STATE_HOME"), user_home / ".local/state")

        config_dir = config_home / "windex"
        data_dir = data_home / "windex"
        state_dir = state_home / "windex"
        return cls(
            config_dir=config_dir,
            config_file=config_dir / "config.toml",
            data_dir=data_dir,
            state_dir=state_dir,
            prefixes_dir=data_dir / "prefixes",
            runtimes_dir=data_dir / "runtimes",
            database_file=data_dir / "windex.db",
            runs_dir=state_dir / "runs",
            user_compat_dir=config_dir / "compat.d",
            system_compat_dir=Path("/usr/share/windex/compat"),
        )


def get_paths() -> WindexPaths:
    """Return paths for the current process environment."""
    return WindexPaths.discover()


def ensure_directories(paths: WindexPaths | None = None) -> WindexPaths:
    """Create Windex-owned user directories with owner-only permissions."""
    resolved = paths or get_paths()
    for directory in (
        resolved.config_dir,
        resolved.data_dir,
        resolved.state_dir,
        resolved.prefixes_dir,
        resolved.runtimes_dir,
        resolved.runs_dir,
        resolved.user_compat_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            directory.chmod(0o700)
        except OSError:
            # Some filesystems do not support POSIX permission changes.
            pass
    return resolved
