"""Tests for windex.models (Agent 02)."""

from datetime import datetime, timezone
from pathlib import Path

import pytest

from windex.models import (
    AppLogEntry,
    AppRecord,
    Architecture,
    CompatibilityIssue,
    CompatibilityStatus,
    CoreError,
    InstallStatus,
    IssueCode,
    LogLevel,
    RuntimeKind,
    RuntimeSettings,
    UserPreferences,
    ValidationError,
    generate_app_id,
    is_sensitive_key,
    levels_at_least,
    validate_app_id,
)


def make_record(**overrides):
    base = dict(
        app_id="notepad-1a2b3c4d",
        name="Notepad++",
        executable_path="/home/u/prefix/drive_c/np.exe",
        installer_path="/home/u/Downloads/npp-setup.exe",
        prefix_path="/home/u/prefix",
        architecture="x64",
        install_status="installed",
        compat_status="supported",
        compat_issues=[{"code": "drm", "message": "Uses unsupported DRM"}],
        runtime=RuntimeSettings(
            kind="wine", dxvk=True, dll_overrides={"d3d9": "n,b"}, env={"WINEDEBUG": "-all"}
        ),
        launch_args=["--portable", "file one.txt"],
        metadata={"publisher": "Example", "tags": ["editor"]},
    )
    base.update(overrides)
    return AppRecord(**base)


def test_record_coerces_strings_to_enums_and_paths():
    r = make_record()
    assert r.architecture is Architecture.X64
    assert r.install_status is InstallStatus.INSTALLED
    assert r.compat_status is CompatibilityStatus.SUPPORTED
    assert r.runtime.kind is RuntimeKind.WINE
    assert isinstance(r.executable_path, Path)
    assert r.compat_issues[0].code is IssueCode.DRM


def test_record_dict_round_trip():
    r = make_record()
    again = AppRecord.from_dict(r.to_dict())
    assert again == r
    assert again.created_at.tzinfo is not None


def test_from_dict_rejects_unknown_keys_and_missing_required():
    data = make_record().to_dict()
    data["colour"] = "red"
    with pytest.raises(ValidationError, match="unknown key"):
        AppRecord.from_dict(data)
    with pytest.raises(ValidationError, match="app_id"):
        AppRecord.from_dict({"name": "x"})


@pytest.mark.parametrize(
    "bad", ["", "UPPER", "../etc", "a/b", ".hidden", "-lead", "x" * 65, None, 5]
)
def test_invalid_app_ids(bad):
    with pytest.raises(ValidationError):
        validate_app_id(bad)


def test_generate_app_id_is_valid_and_unique():
    ids = {generate_app_id("Wéird  Name!! ★") for _ in range(50)}
    assert len(ids) == 50
    for i in ids:
        validate_app_id(i)
    validate_app_id(generate_app_id(""))
    validate_app_id(generate_app_id("x" * 500))


def test_relative_and_nul_paths_rejected():
    with pytest.raises(ValidationError, match="absolute"):
        make_record(executable_path="relative/app.exe")
    with pytest.raises(ValidationError):
        make_record(prefix_path="/tmp/a\x00b")


@pytest.mark.parametrize(
    "field,value",
    [
        ("architecture", "mips"),
        ("install_status", "done"),
        ("compat_status", 7),
        ("name", "  "),
        ("name", "bad\nname"),
        ("launch_args", "not-a-list"),
        ("metadata", []),
    ],
)
def test_invalid_field_values(field, value):
    with pytest.raises(ValidationError) as info:
        make_record(**{field: value})
    assert info.value.details.get("field")


def test_enum_parse_is_case_insensitive():
    assert Architecture.parse(" X64 ") is Architecture.X64


@pytest.mark.parametrize(
    "kwargs",
    [
        {"dll_overrides": {"d3d9": "maybe"}},
        {"dll_overrides": {"bad name!": "n"}},
        {"dll_overrides": {"d3d9": "n,b,d"}},
        {"env": {"1BAD": "x"}},
        {"env": {"MY_PASSWORD": "hunter2"}},
        {"env": {"GITHUB_TOKEN": "x"}},
        {"env": {"PROXY": "http://user:pw@host/"}},
        {"windows_version": "Win 10!"},
        {"dxvk": "yes"},
    ],
)
def test_runtime_settings_rejects_bad_input(kwargs):
    with pytest.raises(ValidationError):
        RuntimeSettings(**kwargs)


def test_runtime_settings_normalises_dll_modes_and_defaults_are_independent():
    a = RuntimeSettings(dll_overrides={"d3d9": "Native, Builtin"})
    assert a.dll_overrides == {"d3d9": "native,builtin"}
    b = RuntimeSettings()
    b.env["X"] = "1"
    assert RuntimeSettings().env == {}


@pytest.mark.parametrize(
    "args",
    [
        ["--password=hunter2"],
        ["/token:abc"],
        ["--api-key=zzz"],
        ["https://user:pw@example.com/x"],
    ],
)
def test_launch_args_reject_credentials(args):
    with pytest.raises(ValidationError, match="credential"):
        make_record(launch_args=args)


def test_launch_args_allow_ordinary_flags():
    r = make_record(launch_args=["--fullscreen", "-w", "1920", "--user=alice"])
    assert r.launch_args[-1] == "--user=alice"


def test_metadata_rejects_secret_keys_and_non_json_values():
    with pytest.raises(ValidationError, match="credential"):
        make_record(metadata={"nested": {"api_key": "x"}})
    with pytest.raises(ValidationError):
        make_record(metadata={"p": Path("/x")})
    with pytest.raises(ValidationError):
        make_record(metadata={"n": float("nan")})
    with pytest.raises(ValidationError, match="larger"):
        make_record(metadata={"blob": "x" * 70_000})


def test_is_sensitive_key():
    assert is_sensitive_key("DB_PASSWORD")
    assert is_sensitive_key("apiKey")  # matching is case-insensitive
    assert is_sensitive_key("api_key")
    assert not is_sensitive_key("WINEDEBUG")


def test_copy_with_revalidates():
    r = make_record()
    assert r.copy_with(name="Other").name == "Other"
    with pytest.raises(ValidationError):
        r.copy_with(architecture="bogus")


def test_mutation_then_validate():
    r = make_record()
    r.install_status = "failed"
    r.validate()
    assert r.install_status is InstallStatus.FAILED


def test_naive_datetimes_rejected_and_z_suffix_accepted():
    with pytest.raises(ValidationError, match="UTC offset"):
        make_record(created_at=datetime(2026, 1, 1))
    r = make_record(created_at="2026-01-01T00:00:00Z")
    assert r.created_at == datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_preferences_defaults_and_validation():
    p = UserPreferences()
    assert p.theme.value == "system" and p.log_retention_per_app == 1000
    assert UserPreferences.from_dict(p.to_dict()) == p
    with pytest.raises(ValidationError):
        UserPreferences(log_retention_per_app=-1)
    with pytest.raises(ValidationError):
        UserPreferences(log_retention_per_app=True)
    with pytest.raises(ValidationError):
        UserPreferences(language="not a locale")
    with pytest.raises(ValidationError, match="unknown key"):
        UserPreferences.from_dict({"skip_untrusted_warning": True})


def test_log_entry_truncates_and_strips_nul():
    e = AppLogEntry(app_id="a1", message="x\x00" + "y" * 20_000)
    assert "\x00" not in e.message
    assert len(e.message) <= 16 * 1024
    assert e.message.endswith("[truncated]")


def test_levels_at_least():
    assert levels_at_least(LogLevel.WARNING) == [LogLevel.WARNING, LogLevel.ERROR]


def test_errors_are_structured():
    with pytest.raises(CoreError) as info:
        make_record(architecture="mips")
    payload = info.value.to_dict()
    assert payload["code"] == "validation_error"
    assert payload["details"]["field"] == "architecture"
    assert isinstance(info.value, ValueError)


def test_compat_issue_roundtrip_and_validation():
    i = CompatibilityIssue(code="kernel_driver", message="Needs a Windows kernel driver")
    assert CompatibilityIssue.from_dict(i.to_dict()) == i
    with pytest.raises(ValidationError):
        CompatibilityIssue(code="nonsense", message="x")
    with pytest.raises(ValidationError):
        CompatibilityIssue(code="drm", message="")
