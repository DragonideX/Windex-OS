"""Tests for windex.config (Agent 02)."""

import json
import os
import stat

import pytest

from windex.config import (
    CONFIG_FILE_NAME,
    CURRENT_CONFIG_SCHEMA_VERSION,
    WindexConfig,
    WindexPaths,
    load_config,
    migrate_config_data,
    save_config,
)
from windex.models import (
    ConfigError,
    MigrationError,
    RuntimeSettings,
    ThemePreference,
    UserPreferences,
)


@pytest.fixture
def cfg_path(tmp_path):
    return tmp_path / "config" / CONFIG_FILE_NAME


def test_missing_file_returns_defaults_and_writes_nothing(cfg_path):
    result = load_config(cfg_path)
    assert result.source == "defaults"
    assert result.config == WindexConfig()
    assert not cfg_path.exists()
    assert not cfg_path.parent.exists()


def test_save_and_load_round_trip(cfg_path):
    config = WindexConfig(
        preferences=UserPreferences(
            language="fr_FR",
            theme="dark",
            default_runtime="proton",
            log_retention_per_app=50,
            show_advanced_options=True,
        ),
        default_runtime=RuntimeSettings(kind="wine", dxvk=True, env={"WINEDEBUG": "-all"}),
    )
    save_config(config, cfg_path)
    result = load_config(cfg_path)
    assert result.source == "file"
    assert result.migrated_from is None
    assert result.config == config
    assert result.config.preferences.theme is ThemePreference.DARK


def test_saved_file_is_private_and_leaves_no_temp_files(cfg_path):
    save_config(WindexConfig(), cfg_path)
    mode = stat.S_IMODE(os.stat(cfg_path).st_mode)
    assert mode == 0o600
    assert [p.name for p in cfg_path.parent.iterdir()] == [CONFIG_FILE_NAME]


def test_failed_save_keeps_old_file_intact(cfg_path, monkeypatch):
    save_config(WindexConfig(preferences=UserPreferences(language="de")), cfg_path)
    before = cfg_path.read_bytes()

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(ConfigError, match="disk full"):
        save_config(WindexConfig(preferences=UserPreferences(language="es")), cfg_path)
    monkeypatch.undo()
    assert cfg_path.read_bytes() == before
    assert [p.name for p in cfg_path.parent.iterdir()] == [CONFIG_FILE_NAME]


def test_save_rejects_invalid_config(cfg_path):
    config = WindexConfig()
    config.preferences.log_retention_per_app = -5
    with pytest.raises(Exception):
        save_config(config, cfg_path)
    assert not cfg_path.exists()


@pytest.mark.parametrize(
    "content,needle",
    [
        (b"{not json", "not valid JSON"),
        (b"[1, 2]", "JSON object"),
        (b"\xff\xfe\x00", "UTF-8"),
        (json.dumps({"schema_version": 1, "preferences": {"theme": "neon"}}).encode(), "theme"),
        (json.dumps({"schema_version": 1, "preferences": []}).encode(), "preferences"),
        (json.dumps({"schema_version": 1, "colour": 1}).encode(), "unknown key"),
        (json.dumps({"schema_version": "one"}).encode(), "schema_version"),
        (json.dumps({"schema_version": True}).encode(), "schema_version"),
        (json.dumps({"schema_version": -1}).encode(), "schema_version"),
        (
            json.dumps(
                {"schema_version": 1, "default_runtime": {"env": {"API_TOKEN": "x"}}}
            ).encode(),
            "credential",
        ),
    ],
)
def test_invalid_content_raises_config_error(cfg_path, content, needle):
    cfg_path.parent.mkdir(parents=True)
    cfg_path.write_bytes(content)
    with pytest.raises(ConfigError, match=needle):
        load_config(cfg_path)
    assert cfg_path.read_bytes() == content  # untouched


def test_invalid_content_reset_quarantines_never_deletes(cfg_path):
    cfg_path.parent.mkdir(parents=True)
    cfg_path.write_bytes(b"{broken")
    result = load_config(cfg_path, on_invalid="reset")
    assert result.source == "reset"
    assert result.config == WindexConfig()
    assert result.warnings
    assert not cfg_path.exists()
    assert result.backup_path.read_bytes() == b"{broken"
    assert ".invalid-" in result.backup_path.name


def test_two_resets_do_not_overwrite_each_other(cfg_path, monkeypatch):
    cfg_path.parent.mkdir(parents=True)
    monkeypatch.setattr("windex.config._stamp", lambda: "FIXED")
    cfg_path.write_bytes(b"{one")
    first = load_config(cfg_path, on_invalid="reset").backup_path
    cfg_path.write_bytes(b"{two")
    second = load_config(cfg_path, on_invalid="reset").backup_path
    assert first != second
    assert first.read_bytes() == b"{one" and second.read_bytes() == b"{two"


def test_directory_in_place_of_file_raises_even_with_reset(cfg_path):
    cfg_path.mkdir(parents=True)
    with pytest.raises(ConfigError, match="not a regular file"):
        load_config(cfg_path, on_invalid="reset")


def test_oversized_file_rejected(cfg_path):
    cfg_path.parent.mkdir(parents=True)
    cfg_path.write_bytes(b" " * (1024 * 1024 + 1))
    with pytest.raises(ConfigError, match="larger"):
        load_config(cfg_path)


def test_unreadable_file_raises_config_error(cfg_path):
    if os.geteuid() == 0:
        pytest.skip("root bypasses file permissions")
    save_config(WindexConfig(), cfg_path)
    os.chmod(cfg_path, 0)
    try:
        with pytest.raises(ConfigError, match="Cannot read"):
            load_config(cfg_path, on_invalid="reset")
    finally:
        os.chmod(cfg_path, 0o600)


def test_newer_schema_refused_even_with_reset_and_file_untouched(cfg_path):
    cfg_path.parent.mkdir(parents=True)
    content = json.dumps(
        {"schema_version": CURRENT_CONFIG_SCHEMA_VERSION + 1, "from_the_future": True}
    ).encode()
    cfg_path.write_bytes(content)
    with pytest.raises(ConfigError, match="newer"):
        load_config(cfg_path, on_invalid="reset")
    assert cfg_path.read_bytes() == content
    assert [p.name for p in cfg_path.parent.iterdir()] == [CONFIG_FILE_NAME]


def test_unversioned_file_migrates_with_backup(cfg_path):
    cfg_path.parent.mkdir(parents=True)
    legacy = {"preferences": {"theme": "light"}, "unknown_legacy_key": 1}
    cfg_path.write_text(json.dumps(legacy))
    result = load_config(cfg_path)
    assert result.migrated_from == 0
    assert result.config.preferences.theme is ThemePreference.LIGHT
    assert json.loads(result.backup_path.read_text()) == legacy  # original preserved
    on_disk = json.loads(cfg_path.read_text())
    assert on_disk["schema_version"] == CURRENT_CONFIG_SCHEMA_VERSION
    assert "unknown_legacy_key" not in on_disk
    # second load: no migration needed
    assert load_config(cfg_path).migrated_from is None


def test_persist_migration_false_leaves_file_alone(cfg_path):
    cfg_path.parent.mkdir(parents=True)
    cfg_path.write_text(json.dumps({"preferences": {"theme": "dark"}}))
    before = cfg_path.read_bytes()
    result = load_config(cfg_path, persist_migration=False)
    assert result.migrated_from == 0 and result.warnings
    assert cfg_path.read_bytes() == before
    assert [p.name for p in cfg_path.parent.iterdir()] == [CONFIG_FILE_NAME]


def test_invalid_legacy_file_is_not_migrated_on_disk(cfg_path):
    cfg_path.parent.mkdir(parents=True)
    content = json.dumps({"preferences": {"theme": "neon"}}).encode()
    cfg_path.write_bytes(content)
    with pytest.raises(ConfigError):
        load_config(cfg_path)
    assert cfg_path.read_bytes() == content
    assert [p.name for p in cfg_path.parent.iterdir()] == [CONFIG_FILE_NAME]  # no backup made


# ----- migration engine with injected migrations ---------------------------


def test_migration_chain_runs_in_order_and_does_not_mutate_input():
    seen = []

    def m0(d):
        seen.append(0)
        d = dict(d, schema_version=1)
        return d

    def m1(d):
        seen.append(1)
        return dict(d, schema_version=2, renamed=d.get("old"))

    def m2(d):
        seen.append(2)
        return dict(d, schema_version=3)

    original = {"old": "v"}
    out, applied = migrate_config_data(original, migrations={0: m0, 1: m1, 2: m2}, target=3)
    assert applied == [0, 1, 2] and seen == [0, 1, 2]
    assert out == {"old": "v", "schema_version": 3, "renamed": "v"}
    assert original == {"old": "v"}


def test_migration_gap_and_failure_and_bad_version_bump():
    with pytest.raises(MigrationError, match="No configuration migration from version 1"):
        migrate_config_data({"schema_version": 1}, migrations={}, target=2)

    def explode(d):
        raise RuntimeError("kaboom")

    with pytest.raises(MigrationError, match="kaboom"):
        migrate_config_data({"schema_version": 1}, migrations={1: explode}, target=2)

    with pytest.raises(MigrationError, match="did not set"):
        migrate_config_data({"schema_version": 1}, migrations={1: lambda d: d}, target=2)


def test_failing_migration_leaves_file_untouched(cfg_path):
    cfg_path.parent.mkdir(parents=True)
    content = json.dumps({"preferences": {"theme": "dark"}}).encode()
    cfg_path.write_bytes(content)

    def explode(d):
        raise RuntimeError("kaboom")

    with pytest.raises(ConfigError, match="kaboom"):
        load_config(cfg_path, migrations={0: explode})
    assert cfg_path.read_bytes() == content
    assert [p.name for p in cfg_path.parent.iterdir()] == [CONFIG_FILE_NAME]


# ----- paths ----------------------------------------------------------------


def test_paths_from_xdg_environment(tmp_path):
    env = {
        "XDG_CONFIG_HOME": str(tmp_path / "c"),
        "XDG_DATA_HOME": str(tmp_path / "d"),
        "XDG_STATE_HOME": str(tmp_path / "s"),
    }
    p = WindexPaths.from_environment(env, home=tmp_path / "home")
    assert p.config_file == tmp_path / "c" / "windex" / "config.json"
    assert p.database_file == tmp_path / "d" / "windex" / "windex.db"
    assert p.prefixes_dir == tmp_path / "d" / "windex" / "prefixes"
    assert p.logs_dir == tmp_path / "s" / "windex" / "logs"


def test_paths_defaults_and_overrides_and_relative_xdg_ignored(tmp_path):
    home = tmp_path / "home"
    p = WindexPaths.from_environment({"XDG_DATA_HOME": "relative/dir"}, home=home)
    assert p.data_dir == home / ".local" / "share" / "windex"
    assert p.config_dir == home / ".config" / "windex"
    assert p.state_dir == home / ".local" / "state" / "windex"
    q = WindexPaths.from_environment(
        {"WINDEX_DATA_DIR": str(tmp_path / "exact"), "XDG_DATA_HOME": str(tmp_path / "x")},
        home=home,
    )
    assert q.data_dir == tmp_path / "exact"  # override is used verbatim, no extra 'windex'


def test_ensure_dirs_creates_private_tree(tmp_path):
    p = WindexPaths.under(tmp_path / "root")
    p.ensure_dirs()
    for d in (p.config_dir, p.data_dir, p.state_dir, p.prefixes_dir, p.logs_dir):
        assert d.is_dir()
        assert stat.S_IMODE(os.stat(d).st_mode) == 0o700
    p.ensure_dirs()  # idempotent
