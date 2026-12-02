from windex.core.errors import ConfigError, StoreMigrationError
from windex.core.contracts import WindexError


def test_config_error_uses_stable_code() -> None:
    error = ConfigError("bad config", detail="line 2")
    assert isinstance(error, WindexError)
    assert error.code == "CONFIG_INVALID"
    assert error.user_message == "bad config"
    assert error.detail == "line 2"


def test_store_error_uses_stable_code() -> None:
    assert StoreMigrationError("failed").code == "STORE_MIGRATION_FAILED"
