"""Stable platform-layer errors for Windex OS."""

from windex.core.contracts import WindexError


class CoreError(WindexError):
    """Base class for platform-foundation errors."""


class ConfigError(CoreError):
    """Invalid or unreadable configuration (``CONFIG_INVALID``)."""

    code = "CONFIG_INVALID"


class StoreMigrationError(CoreError):
    """A database migration failed (``STORE_MIGRATION_FAILED``)."""

    code = "STORE_MIGRATION_FAILED"
