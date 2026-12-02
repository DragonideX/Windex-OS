from dataclasses import replace
from pathlib import Path

import pytest

from windex.core.contracts import (
    ERROR_CODES,
    AppProfile,
    Arch,
    Detection,
    GraphicsApi,
    HostCapabilities,
    InstallerKind,
    RunnerKind,
    RunnerRef,
    RuntimePlan,
)
from windex.resolver import HostUnsupportedError, NoRunnerError, resolve, resolve_chain

PROTON = RunnerRef(RunnerKind.PROTON_GE, "GE-Proton9-20", Path("/r/proton"))
STAGING = RunnerRef(RunnerKind.WINE_STAGING, "9.21-staging", Path("/r/staging"))
VANILLA = RunnerRef(RunnerKind.WINE_VANILLA, "9.0", Path("/r/vanilla"))

PROFILE = AppProfile(
    app_id="abc",
    path=Path("/apps/a.exe"),
    sha256="0" * 64,
    size_bytes=1,
    arch=Arch.X64,
    is_gui=True,
    product_name=None,
    company=None,
    file_version=None,
    installer=InstallerKind.NONE,
    graphics=(GraphicsApi.D3D11,),
    needs_dotnet=(),
    needs_vcredist=(),
    signed=False,
    detections=(),
    compat_entry=None,
    analyzer_version="1",
)
HOST = HostCapabilities(True, "1.3.280", "amd", True, True, (VANILLA, STAGING, PROTON))
NO_VULKAN = replace(HOST, vulkan=False, vulkan_version=None)


def ids(plan: RuntimePlan) -> set[str]:
    return {action.id for action in plan.prefix_actions}


def test_d3d11_game_uses_proton_and_dxvk() -> None:
    plan = resolve(PROFILE, HOST)
    assert plan.runner == PROTON
    assert plan.d3d_layers == ("dxvk",)
    assert plan.prefix_class == "win64-default"
    assert ids(plan) == {"winver:win10"}


def test_deterministic_regardless_of_input_order() -> None:
    profile = replace(PROFILE, graphics=(GraphicsApi.D3D9, GraphicsApi.D3D12))
    reordered = replace(profile, graphics=tuple(reversed(profile.graphics)))
    host = replace(HOST, installed_runners=tuple(reversed(HOST.installed_runners)))
    assert resolve_chain(profile, HOST) == resolve_chain(reordered, host)


@pytest.mark.parametrize("graphics", [(), (GraphicsApi.GDI,)])
def test_plain_application_prefers_wine_staging(graphics: tuple[GraphicsApi, ...]) -> None:
    plan = resolve(replace(PROFILE, graphics=graphics), HOST)
    assert plan.runner == STAGING
    assert plan.d3d_layers == ()


def test_wine_runner_gets_layer_components_and_overrides() -> None:
    profile = replace(PROFILE, graphics=(GraphicsApi.D3D11, GraphicsApi.D3D12))
    plan = resolve(profile, replace(HOST, installed_runners=(STAGING,)))
    assert plan.d3d_layers == ("dxvk", "vkd3d-proton")
    assert {"component:dxvk", "component:vkd3d", "dll_override:d3d12=native"} <= ids(plan)


@pytest.mark.parametrize("host", [NO_VULKAN, replace(HOST, vulkan_version="1.1.0")])
def test_falls_back_to_wined3d_without_usable_vulkan(host: HostCapabilities) -> None:
    plan = resolve(PROFILE, host)
    assert plan.d3d_layers == ("wined3d",)
    assert plan.env == {"PROTON_USE_WINED3D": "1"}


def test_unreported_vulkan_version_is_trusted() -> None:
    assert resolve(PROFILE, replace(HOST, vulkan_version=None)).d3d_layers == ("dxvk",)


def test_wined3d_on_wine_gets_dedicated_prefix() -> None:
    plan = resolve(PROFILE, replace(NO_VULKAN, installed_runners=(STAGING,)))
    assert plan.dedicated_prefix and plan.prefix_class == "dedicated"


def test_legacy_ddraw_title() -> None:
    plan = resolve(replace(PROFILE, arch=Arch.X86, graphics=(GraphicsApi.DDRAW,)), HOST)
    assert plan.d3d_layers == ("wined3d",)
    assert "winver:winxp" in ids(plan)
    assert plan.dedicated_prefix


def test_32bit_shared_prefix() -> None:
    assert resolve(replace(PROFILE, arch=Arch.X86), HOST).prefix_class == "win32-legacy"


def test_runtime_dependencies() -> None:
    profile = replace(
        PROFILE, needs_vcredist=("2015-2022", "2019", "1999"), needs_dotnet=("4.8", "8", "99")
    )
    plan = resolve(profile, HOST)
    assert {"component:vcrun2022", "component:dotnet48", "component:dotnetdesktop8"} <= ids(plan)
    assert plan.dedicated_prefix
    keys = {d.key for d in plan.decisions}
    assert {"skipped.vcredist.1999", "skipped.dotnet.99"} <= keys
    framework = next(a for a in plan.prefix_actions if a.id == "component:dotnet48")
    assert not framework.reversible


def test_every_action_and_env_value_has_a_reason() -> None:
    profile = replace(
        PROFILE, graphics=(GraphicsApi.D3D8, GraphicsApi.D3D12), needs_vcredist=("2013",)
    )
    for host in (HOST, replace(HOST, installed_runners=(STAGING,))):
        for plan in resolve_chain(profile, host):
            reasons = {d.key: d.reason for d in plan.decisions}
            assert all(reasons[a.id] for a in plan.prefix_actions)
            assert all(reasons[f"env.{name}"] for name in plan.env)


def test_fallback_chain_is_linked_and_bounded() -> None:
    chain = resolve_chain(PROFILE, HOST)
    assert len(chain) == 3
    assert len({p.plan_id for p in chain}) == 3
    assert [p.fallback_plan_id for p in chain] == [chain[1].plan_id, chain[2].plan_id, None]
    assert chain[2].d3d_layers == ("wined3d",)


def test_single_runner_without_dxvk_has_no_fallback() -> None:
    plan = resolve(replace(PROFILE, graphics=()), replace(HOST, installed_runners=(VANILLA,)))
    assert plan.fallback_plan_id is None


def test_installed_then_newest_runner_wins() -> None:
    old = replace(PROTON, version="GE-Proton9-2")
    missing = replace(PROTON, version="GE-Proton10-1", path=None)
    plan = resolve(PROFILE, replace(HOST, installed_runners=(old, missing, PROTON)))
    assert plan.runner == PROTON
    only_missing = resolve(PROFILE, replace(HOST, installed_runners=(missing,)))
    assert only_missing.runner == missing


def test_anticheat_and_compat_entry_are_explained() -> None:
    profile = replace(
        PROFILE,
        detections=(Detection("anticheat.easyanticheat", 0.9, "dll"),),
        compat_entry="example-app",
    )
    keys = {d.key for d in resolve(profile, HOST).decisions}
    assert {"warning.anticheat.easyanticheat", "compat_entry"} <= keys


@pytest.mark.parametrize(
    "profile,host",
    [
        (replace(PROFILE, arch=Arch.ARM64), HOST),
        (replace(PROFILE, arch=Arch.UNKNOWN), HOST),
        (replace(PROFILE, arch=Arch.X86), replace(HOST, has_32bit_libs=False)),
        (replace(PROFILE, graphics=(GraphicsApi.D3D12,)), NO_VULKAN),
        (replace(PROFILE, graphics=(GraphicsApi.VULKAN,)), NO_VULKAN),
    ],
)
def test_unsupported_host(profile: AppProfile, host: HostCapabilities) -> None:
    with pytest.raises(HostUnsupportedError) as caught:
        resolve(profile, host)
    assert caught.value.code == "RESOLVE_HOST_UNSUPPORTED" in ERROR_CODES


def test_no_runner() -> None:
    with pytest.raises(NoRunnerError) as caught:
        resolve(PROFILE, replace(HOST, installed_runners=()))
    assert caught.value.code == "RESOLVE_NO_RUNNER" in ERROR_CODES


def test_ddraw_alongside_d3d9_keeps_dxvk_enabled() -> None:
    profile = replace(PROFILE, graphics=(GraphicsApi.DDRAW, GraphicsApi.D3D9))
    plan = resolve(profile, HOST)
    assert plan.d3d_layers == ("dxvk", "wined3d")
    assert plan.env == {}
