"""Structured logging helpers built on Python's standard logging package."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

_SECRET_KEY = re.compile(r"(token|password|secret|credential|api[_-]?key)", re.IGNORECASE)


class WindexLoggerAdapter(logging.LoggerAdapter[logging.Logger]):
    """Attach stable Windex identifiers to log records."""

    def process(self, msg: Any, kwargs: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
        supplied = kwargs.get("extra", {})
        merged = dict(self.extra)
        if isinstance(supplied, Mapping):
            merged.update(supplied)
        kwargs["extra"] = merged
        return msg, kwargs


def get_logger(
    name: str,
    *,
    run_id: str | None = None,
    prefix_id: str | None = None,
    app_id: str | None = None,
) -> WindexLoggerAdapter:
    """Return a logger adapter carrying any supplied Windex identifiers."""
    context = {
        key: value
        for key, value in {
            "run_id": run_id,
            "prefix_id": prefix_id,
            "app_id": app_id,
        }.items()
        if value is not None
    }
    return WindexLoggerAdapter(logging.getLogger(name), context)


class _ContextDefaults(logging.Filter):
    """Ensure structured fields exist on every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        for field in ("run_id", "prefix_id", "app_id"):
            if not hasattr(record, field):
                setattr(record, field, None)
        return True


def configure_logging(
    *,
    level: str = "INFO",
    debug: bool = False,
    log_file: Path | None = None,
    stream: Any = None,
) -> logging.Logger:
    """Configure the ``windex`` logger once and optionally add a UTF-8 file sink."""
    selected = "DEBUG" if debug else level.upper()
    numeric_level = logging.getLevelName(selected)
    if not isinstance(numeric_level, int):
        raise ValueError(f"Unsupported logging level: {level}")

    root = logging.getLogger("windex")
    root.setLevel(numeric_level)
    root.propagate = False
    if not root.handlers:
        handler = logging.StreamHandler(stream)
        handler.addFilter(_ContextDefaults())
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)s %(name)s "
                "run=%(run_id)s prefix=%(prefix_id)s app=%(app_id)s %(message)s"
            )
        )
        root.addHandler(handler)
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not any(
            isinstance(handler, logging.FileHandler)
            and Path(handler.baseFilename) == log_file.resolve()
            for handler in root.handlers
        ):
            file_handler = logging.FileHandler(log_file, encoding="utf-8")
            file_handler.addFilter(_ContextDefaults())
            file_handler.setFormatter(
                logging.Formatter(
                    "%(asctime)s %(levelname)s %(name)s "
                    "run=%(run_id)s prefix=%(prefix_id)s app=%(app_id)s %(message)s"
                )
            )
            root.addHandler(file_handler)
    return root


def redact_mapping(values: Mapping[str, str]) -> dict[str, str]:
    """Return a safe copy with values for secret-looking keys redacted."""
    return {
        key: "<redacted>" if _SECRET_KEY.search(key) else value
        for key, value in values.items()
    }
