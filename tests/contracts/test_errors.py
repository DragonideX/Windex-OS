from windex.core.contracts import (
    ERROR_CODES,
    AnalysisError,
    PrefixBusyError,
    WindexError,
)


EXPECTED_ERROR_CODES = {
    "ANALYZE_UNREADABLE", "ANALYZE_NOT_PE", "ANALYZE_UNSUPPORTED_ARCH",
    "RESOLVE_NO_RUNNER", "RESOLVE_HOST_UNSUPPORTED", "PREFIX_BUSY",
    "PREFIX_CORRUPT", "PREFIX_ACTION_FAILED", "PREFIX_NOT_FOUND",
    "RUNNER_DOWNLOAD_FAILED", "RUNNER_CHECKSUM_MISMATCH", "LAUNCH_FAILED",
    "LAUNCH_TIMEOUT", "CONFIG_INVALID", "STORE_MIGRATION_FAILED",
}


def test_error_code_registry_contains_frozen_codes() -> None:
    assert EXPECTED_ERROR_CODES <= ERROR_CODES


def test_contract_errors_expose_stable_codes_and_safe_messages() -> None:
    error = WindexError("Safe user-facing message", detail="diagnostic detail")
    assert error.code == "WINDEX_ERROR"
    assert error.user_message == "Safe user-facing message"
    assert error.detail == "diagnostic detail"
    assert AnalysisError.code == "ANALYZE_UNREADABLE"
    assert PrefixBusyError.code == "PREFIX_BUSY"
