import logging

from windex.core.logging import WindexLoggerAdapter, configure_logging, get_logger, redact_mapping


def test_logger_adapter_attaches_context(caplog) -> None:
    logger = get_logger("windex.test", run_id="run-1", app_id="app-1")
    with caplog.at_level(logging.INFO, logger="windex.test"):
        logger.info("hello")
    assert caplog.records[-1].run_id == "run-1"
    assert caplog.records[-1].app_id == "app-1"


def test_redact_mapping_hides_secret_values() -> None:
    assert redact_mapping({"API_TOKEN": "abc", "LANG": "en"}) == {
        "API_TOKEN": "<redacted>",
        "LANG": "en",
    }


def test_configure_logging_accepts_debug(tmp_path) -> None:
    logger = configure_logging(level="INFO", debug=True, log_file=tmp_path / "logs/run.log")
    assert logger.level == logging.DEBUG
    assert (tmp_path / "logs").is_dir()
