from pathlib import Path

from windex.core.paths import WindexPaths, ensure_directories


def test_xdg_paths_are_respected(tmp_path: Path) -> None:
    paths = WindexPaths.discover(
        home=tmp_path,
        environ={
            "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
            "XDG_DATA_HOME": str(tmp_path / "data"),
            "XDG_STATE_HOME": str(tmp_path / "state"),
        },
    )
    assert paths.config_file == tmp_path / "cfg/windex/config.toml"
    assert paths.database_file == tmp_path / "data/windex/windex.db"
    assert paths.runs_dir == tmp_path / "state/windex/runs"


def test_relative_xdg_value_falls_back_to_home(tmp_path: Path) -> None:
    paths = WindexPaths.discover(home=tmp_path, environ={"XDG_DATA_HOME": "relative"})
    assert paths.data_dir == tmp_path / ".local/share/windex"


def test_ensure_directories_creates_only_user_paths(tmp_path: Path) -> None:
    paths = WindexPaths.discover(home=tmp_path, environ={})
    ensure_directories(paths)
    assert paths.prefixes_dir.is_dir()
    assert paths.user_compat_dir.is_dir()
    assert not paths.system_compat_dir.exists()
