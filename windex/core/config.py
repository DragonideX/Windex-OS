"""Typed TOML configuration with forward-compatible unknown-key preservation."""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from windex.core.errors import ConfigError
from windex.core.paths import WindexPaths, get_paths

_ALLOWED_LOG_LEVELS = frozenset({"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"})
_ALLOWED_RUNNERS = frozenset({"auto", "proton_ge", "wine_staging", "wine_vanilla"})


@dataclass(frozen=True, slots=True)
class WindexConfig:
    """Validated application settings plus preserved unknown TOML values."""

    log_level: str = "INFO"
    debug: bool = False
    default_runner: str = "auto"
    max_parallel_runs: int = 2
    extra: Mapping[str, Any] = field(default_factory=dict)


def _parse_env_value(value: str) -> Any:
    """Parse an environment override as a TOML scalar where possible."""
    try:
        parsed = tomllib.loads(f"value = {value}")
        return parsed["value"]
    except (tomllib.TOMLDecodeError, KeyError):
        return value


def _merge_environment(raw: dict[str, Any], environ: Mapping[str, str]) -> None:
    """Apply WINDEX_SECTION__KEY environment overrides in-place."""
    for name, value in environ.items():
        if not name.startswith("WINDEX_") or name == "WINDEX_":
            continue
        parts = [part.lower() for part in name[7:].split("__") if part]
        if not parts:
            continue
        if len(parts) == 1 and parts[0] in {
            "log_level", "debug", "default_runner", "max_parallel_runs"
        }:
            parts.insert(0, "general")
        target = raw
        for part in parts[:-1]:
            child = target.get(part)
            if not isinstance(child, dict):
                child = {}
                target[part] = child
            target = child
        target[parts[-1]] = _parse_env_value(value)


def load_config(
    path: Path | None = None,
    *,
    paths: WindexPaths | None = None,
    environ: Mapping[str, str] | None = None,
) -> WindexConfig:
    """Load and validate TOML configuration.

    Missing files produce defaults. Invalid TOML, known-key type errors, or
    unsupported values raise ``ConfigError`` with code ``CONFIG_INVALID``.
    Unknown keys are retained in ``extra`` for round-trip compatibility.
    """
    env = os.environ if environ is None else environ
    config_path = path or (paths or get_paths()).config_file
    raw: dict[str, Any] = {}
    if config_path.exists():
        try:
            loaded = tomllib.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(
                "Windex configuration could not be read.",
                detail=f"{config_path}: {exc}",
            ) from exc
        if not isinstance(loaded, dict):
            raise ConfigError("Windex configuration must be a TOML table.")
        raw = loaded

    _merge_environment(raw, env)
    general = raw.get("general", {})
    if not isinstance(general, dict):
        raise ConfigError("The [general] configuration section must be a table.")

    log_level = general.get("log_level", "INFO")
    debug = general.get("debug", False)
    default_runner = general.get("default_runner", "auto")
    max_parallel_runs = general.get("max_parallel_runs", 2)

    if not isinstance(log_level, str) or log_level.upper() not in _ALLOWED_LOG_LEVELS:
        raise ConfigError("general.log_level must be CRITICAL, ERROR, WARNING, INFO, or DEBUG.")
    if not isinstance(debug, bool):
        raise ConfigError("general.debug must be true or false.")
    if not isinstance(default_runner, str) or default_runner not in _ALLOWED_RUNNERS:
        raise ConfigError("general.default_runner is not a supported runner selection.")
    if (
        isinstance(max_parallel_runs, bool)
        or not isinstance(max_parallel_runs, int)
        or not 1 <= max_parallel_runs <= 32
    ):
        raise ConfigError("general.max_parallel_runs must be an integer from 1 to 32.")

    known = {"log_level", "debug", "default_runner", "max_parallel_runs"}
    extras = {key: value for key, value in raw.items() if key != "general"}
    extras["general"] = {key: value for key, value in general.items() if key not in known}
    return WindexConfig(
        log_level=log_level.upper(),
        debug=debug,
        default_runner=default_runner,
        max_parallel_runs=max_parallel_runs,
        extra=extras,
    )
