from pathlib import Path

from windex.core.contracts import (
    AppProfile,
    Arch,
    Detection,
    DiagnosticReport,
    Event,
    GraphicsApi,
    HostCapabilities,
    InstallerKind,
    LaunchRequest,
    LaunchSpec,
    PrefixAction,
    PrefixSpec,
    RunResult,
    RunState,
    RunnerKind,
    RunnerRef,
    RuntimePlan,
    Decision,
    Severity,
)
from windex.core.serialize import dumps, from_dict, loads, to_primitive


def sample_profile() -> AppProfile:
    return AppProfile(
        app_id="0123456789abcdef",
        path=Path("/tmp/example.exe"),
        sha256="a" * 64,
        size_bytes=123,
        arch=Arch.X64,
        is_gui=True,
        product_name="Example",
        company=None,
        file_version="1.0",
        installer=InstallerKind.NONE,
        graphics=(GraphicsApi.D3D11, GraphicsApi.VULKAN),
        needs_dotnet=("8",),
        needs_vcredist=("2015-2022",),
        signed=False,
        detections=(Detection("runtime.dotnet8", 0.9, "import table"),),
        compat_entry=None,
        analyzer_version="test",
    )


def test_app_profile_round_trip() -> None:
    profile = sample_profile()
    decoded = loads(dumps(profile), AppProfile)
    assert decoded == profile
    assert decoded.path == Path("/tmp/example.exe")
    assert decoded.arch is Arch.X64
    assert decoded.graphics == (GraphicsApi.D3D11, GraphicsApi.VULKAN)


def test_runtime_plan_round_trip() -> None:
    plan = RuntimePlan(
        plan_id="plan-1",
        runner=RunnerRef(RunnerKind.PROTON_GE, "GE-Proton", Path("/opt/proton")),
        prefix_class="win64-default",
        dedicated_prefix=False,
        d3d_layers=("dxvk", "vkd3d-proton"),
        prefix_actions=(
            PrefixAction("dll_override:d3d11=native", "dll_override", {"dll": "d3d11"}),
        ),
        env={"WINEDEBUG": "-all"},
        launch_args=("--some-flag",),
        decisions=(Decision("runner", "proton_ge", "test"),),
        fallback_plan_id=None,
        resolver_version="1.0.0",
    )
    assert loads(dumps(plan), RuntimePlan) == plan


def test_primitive_contains_only_json_values() -> None:
    value = to_primitive(sample_profile())
    assert value["path"] == "/tmp/example.exe"
    assert value["arch"] == "x64"
    assert value["graphics"] == ["d3d11", "vulkan"]


def test_from_dict_ignores_future_fields() -> None:
    payload = to_primitive(sample_profile())
    payload["future"] = 1
    profile = from_dict(payload, AppProfile)
    assert profile == sample_profile()



def test_remaining_contract_types_round_trip() -> None:
    profile = sample_profile()
    runner = RunnerRef(RunnerKind.WINE_STAGING, "9.21", None)
    host = HostCapabilities(
        vulkan=True,
        vulkan_version="1.3.280",
        gpu_vendor="nvidia",
        has_32bit_libs=True,
        wayland=True,
        installed_runners=(runner,),
    )
    prefix = PrefixSpec(
        prefix_id="win64-default-a1b2c3d4",
        path=Path("/tmp/prefix"),
        arch=Arch.X64,
        runner=runner,
        applied_actions=("component:vcrun2022",),
        created_at="2026-12-02T12:00:00Z",
        schema_version=1,
    )
    plan = RuntimePlan(
        plan_id="plan-2",
        runner=runner,
        prefix_class="win64-default",
        dedicated_prefix=False,
        d3d_layers=("dxvk",),
        prefix_actions=(),
        env={},
        launch_args=(),
        decisions=(),
        fallback_plan_id=None,
        resolver_version="1.0.0",
    )
    launch = LaunchSpec(
        run_id="01JTEST0000000000000000000",
        app=profile,
        prefix=prefix,
        plan=plan,
        working_dir=Path("/tmp"),
        extra_args=("--test",),
    )
    result = RunResult(
        run_id=launch.run_id,
        exit_code=0,
        signal=None,
        duration_s=1.25,
        crashed=False,
        log_dir=Path("/tmp/logs"),
        last_stderr_lines=(),
    )
    request = LaunchRequest(path=profile.path, args=("--safe",), origin="cli")
    event = Event(
        run_id=launch.run_id,
        state=RunState.EXITED,
        ts="2026-12-02T12:00:02Z",
        message="Finished",
        progress=1.0,
        severity=Severity.INFO,
        data={"exit_code": "0"},
    )
    report = DiagnosticReport(
        run_id=launch.run_id,
        summary="Completed",
        likely_causes=(),
        suggested_actions=(),
        retry_plan_id=None,
        log_dir=Path("/tmp/logs"),
    )
    for value in (host, prefix, launch, result, request, event, report):
        assert loads(dumps(value), type(value)) == value
