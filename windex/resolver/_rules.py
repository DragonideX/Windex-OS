"""Pure selection rules used by the resolver engine."""

import re
from collections.abc import Sequence
from typing import Literal

from windex.core.contracts import (
    AppProfile,
    Arch,
    GraphicsApi,
    HostCapabilities,
    RunnerKind,
    RunnerRef,
)
from windex.resolver._errors import HostUnsupportedError, NoRunnerError

Layer = Literal["dxvk", "vkd3d-proton", "wined3d"]

MIN_VULKAN = (1, 3)

DXVK_APIS = (GraphicsApi.D3D8, GraphicsApi.D3D9, GraphicsApi.D3D10, GraphicsApi.D3D11)

DXVK_DLLS: dict[GraphicsApi, tuple[str, ...]] = {
    GraphicsApi.D3D8: ("d3d8", "d3d9"),
    GraphicsApi.D3D9: ("d3d9",),
    GraphicsApi.D3D10: ("d3d10core", "dxgi"),
    GraphicsApi.D3D11: ("d3d11", "dxgi"),
}

VKD3D_DLLS = ("d3d12", "d3d12core")

VCREDIST = {
    "2005": "vcrun2005",
    "2008": "vcrun2008",
    "2010": "vcrun2010",
    "2012": "vcrun2012",
    "2013": "vcrun2013",
    "2015": "vcrun2022",
    "2017": "vcrun2022",
    "2019": "vcrun2022",
    "2022": "vcrun2022",
    "2015-2022": "vcrun2022",
}

DOTNET_FRAMEWORK = {
    "2.0": "dotnet20",
    "3.5": "dotnet35",
    "4.0": "dotnet40",
    "4.5": "dotnet45",
    "4.6.2": "dotnet462",
    "4.7.2": "dotnet472",
    "4.8": "dotnet48",
    "4.8.1": "dotnet481",
}

DOTNET_DESKTOP = {
    "6": "dotnetdesktop6",
    "6.0": "dotnetdesktop6",
    "7": "dotnetdesktop7",
    "7.0": "dotnetdesktop7",
    "8": "dotnetdesktop8",
    "8.0": "dotnetdesktop8",
}


def check_host(profile: AppProfile, host: HostCapabilities) -> None:
    """Raise ``HostUnsupportedError`` if no plan could run ``profile`` on ``host``."""
    if profile.arch not in (Arch.X86, Arch.X64):
        raise HostUnsupportedError(
            "This application's processor type is not supported.",
            detail=f"arch={profile.arch.value}",
        )
    if profile.arch is Arch.X86 and not host.has_32bit_libs:
        raise HostUnsupportedError("32-bit support libraries are required for this application.")
    apis = set(profile.graphics)
    # An application that also offers another renderer is not blocked.
    if apis and apis <= {GraphicsApi.D3D12, GraphicsApi.VULKAN} and not vulkan_ok(host):
        raise HostUnsupportedError(
            "This application needs Vulkan 1.3 or newer, which this system does not provide.",
            detail=f"vulkan={host.vulkan} version={host.vulkan_version}",
        )


def vulkan_ok(host: HostCapabilities) -> bool:
    """Return whether the host's Vulkan is usable by DXVK and VKD3D-Proton.

    An unreported or unparseable version is trusted when ``host.vulkan`` is true.
    """
    if not host.vulkan:
        return False
    match = re.match(r"(\d+)\.(\d+)", host.vulkan_version or "")
    return match is None or (int(match[1]), int(match[2])) >= MIN_VULKAN


def _version_key(version: str) -> tuple[tuple[int, ...], str]:
    return tuple(int(part) for part in re.findall(r"\d+", version)), version


def rank_runners(profile: AppProfile, host: HostCapabilities) -> Sequence[RunnerRef]:
    """Return the best runner of each available kind, most preferred first.

    Installed runners beat not-yet-installed ones, then kind preference applies,
    then the highest version. Raises ``NoRunnerError`` if the host lists none.
    """
    if not host.installed_runners:
        raise NoRunnerError("No compatible Windows runtime is available.")
    if uses_3d(profile):
        order = (RunnerKind.PROTON_GE, RunnerKind.WINE_STAGING, RunnerKind.WINE_VANILLA)
    else:
        order = (RunnerKind.WINE_STAGING, RunnerKind.WINE_VANILLA, RunnerKind.PROTON_GE)
    best: list[RunnerRef] = []
    for kind in order:
        found = [ref for ref in host.installed_runners if ref.kind is kind]
        if found:
            best.append(
                max(
                    found,
                    key=lambda r: (r.path is not None, _version_key(r.version), str(r.path)),
                )
            )
    return sorted(best, key=lambda r: r.path is None)


def uses_3d(profile: AppProfile) -> bool:
    """Return whether the application uses a 3D graphics API."""
    return any(api is not GraphicsApi.GDI for api in profile.graphics)


def select_layers(profile: AppProfile, host: HostCapabilities, force_wined3d: bool) -> list[Layer]:
    """Return translation layers in a stable order."""
    apis = set(profile.graphics)
    accelerated = vulkan_ok(host)
    has_dx = bool(apis.intersection(DXVK_APIS))
    layers: list[Layer] = []
    if has_dx and accelerated and not force_wined3d:
        layers.append("dxvk")
    if GraphicsApi.D3D12 in apis and accelerated:
        layers.append("vkd3d-proton")
    if (has_dx and (force_wined3d or not accelerated)) or apis.intersection(
        (GraphicsApi.OPENGL, GraphicsApi.DDRAW)
    ):
        layers.append("wined3d")
    return layers
