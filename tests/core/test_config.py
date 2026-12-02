from pathlib import Path

import pytest

from windex.core.config import load_config
from windex.core.errors import ConfigError


def test_missing_config_uses_defaults(tmp_path: Path) -> None:
    config = load_config(tmp_path / "missing.toml", environ={})
    assert config.log_level == "INFO"
    assert config.debug is False
    assert config.max_parallel_runs == 2


def test_loads_and_preserves_unknown_keys(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        '[general]\nlog_level="debug"\ndebug=true\nfuture_option="kept"\n'
        '[future_section]\nanswer=42\n',
        encoding="utf-8",
    )
    config = load_config(path, environ={})
    assert config.log_level == "DEBUG"
    assert config.debug is True
    assert config.extra["future_section"]["answer"] == 42
    assert config.extra["general"]["future_option"] == "kept"


def test_environment_overrides_file(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[general]\nlog_level="INFO"\nmax_parallel_runs=2\n', encoding="utf-8")
    config = load_config(
        path,
        environ={"WINDEX_GENERAL__LOG_LEVEL": '"WARNING"', "WINDEX_GENERAL__MAX_PARALLEL_RUNS": "4"},
    )
    assert config.log_level == "WARNING"
    assert config.max_parallel_runs == 4


def test_flat_environment_override_is_supported(tmp_path: Path) -> None:
    config = load_config(tmp_path / "missing.toml", environ={"WINDEX_DEBUG": "true"})
    assert config.debug is True


@pytest.mark.parametrize(
    "body",
    ['[general]\nlog_level="LOUD"\n', '[general]\ndebug="yes"\n', '[general]\nmax_parallel_runs=0\n'],
)
def test_rejects_invalid_known_values(tmp_path: Path, body: str) -> None:
    path = tmp_path / "config.toml"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(ConfigError) as caught:
        load_config(path, environ={})
    assert caught.value.code == "CONFIG_INVALID"
