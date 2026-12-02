from windex.core.contracts import (
    Arch,
    GraphicsApi,
    InstallerKind,
    RunState,
    RunnerKind,
    Severity,
)


def test_arch_values_are_stable() -> None:
    assert [item.value for item in Arch] == ["x86", "x64", "arm64", "unknown"]


def test_installer_values_are_stable() -> None:
    assert [item.value for item in InstallerKind] == [
        "none", "msi", "nsis", "inno", "installshield", "wix", "squirrel",
        "self_extracting", "unknown",
    ]


def test_graphics_values_are_stable() -> None:
    assert [item.value for item in GraphicsApi] == [
        "d3d8", "d3d9", "d3d10", "d3d11", "d3d12", "vulkan", "opengl", "ddraw", "gdi",
    ]


def test_runner_and_state_values_are_stable() -> None:
    assert [item.value for item in RunnerKind] == ["proton_ge", "wine_staging", "wine_vanilla"]
    assert [item.value for item in RunState] == [
        "queued", "analyzing", "resolving", "preparing", "launching", "running",
        "exited", "failed", "cancelled",
    ]
    assert [item.value for item in Severity] == ["info", "warning", "error"]
