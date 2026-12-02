"""Windex OS contracts, v1.0.0 (FROZEN). Owner: Agent 01.

Generated 1:1 from docs/contracts.md. Do not edit without an approved CCR.
"""
from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Literal, Protocol

CONTRACT_VERSION = "1.0.0"

# --- 1. Identifiers -------------------------------------------------------
AppId = str
PrefixId = str
RunId = str


# --- 2. Enumerations ------------------------------------------------------
class Arch(str, Enum):
    X86 = "x86"
    X64 = "x64"
    ARM64 = "arm64"
    UNKNOWN = "unknown"


class InstallerKind(str, Enum):
    NONE = "none"
    MSI = "msi"
    NSIS = "nsis"
    INNO = "inno"
    INSTALLSHIELD = "installshield"
    WIX = "wix"
    SQUIRREL = "squirrel"
    SELF_EXTRACTING = "self_extracting"
    UNKNOWN = "unknown"


class GraphicsApi(str, Enum):
    D3D8 = "d3d8"
    D3D9 = "d3d9"
    D3D10 = "d3d10"
    D3D11 = "d3d11"
    D3D12 = "d3d12"
    VULKAN = "vulkan"
    OPENGL = "opengl"
    DDRAW = "ddraw"
    GDI = "gdi"


class RunnerKind(str, Enum):
    PROTON_GE = "proton_ge"
    WINE_STAGING = "wine_staging"
    WINE_VANILLA = "wine_vanilla"


class RunState(str, Enum):
    QUEUED = "queued"
    ANALYZING = "analyzing"
    RESOLVING = "resolving"
    PREPARING = "preparing"
    LAUNCHING = "launching"
    RUNNING = "running"
    EXITED = "exited"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


# --- 3. Analysis ----------------------------------------------------------
@dataclass(frozen=True, slots=True)
class Detection:
    key: str
    confidence: float
    evidence: str


@dataclass(frozen=True, slots=True)
class AppProfile:
    app_id: AppId
    path: Path
    sha256: str
    size_bytes: int
    arch: Arch
    is_gui: bool
    product_name: str | None
    company: str | None
    file_version: str | None
    installer: InstallerKind
    graphics: Sequence[GraphicsApi]
    needs_dotnet: Sequence[str]
    needs_vcredist: Sequence[str]
    signed: bool
    detections: Sequence[Detection]
    compat_entry: str | None
    analyzer_version: str


# --- 4. Resolution --------------------------------------------------------
@dataclass(frozen=True, slots=True)
class RunnerRef:
    kind: RunnerKind
    version: str
    path: Path | None


@dataclass(frozen=True, slots=True)
class HostCapabilities:
    vulkan: bool
    vulkan_version: str | None
    gpu_vendor: Literal["amd", "nvidia", "intel", "other", "unknown"]
    has_32bit_libs: bool
    wayland: bool
    installed_runners: Sequence[RunnerRef]


@dataclass(frozen=True, slots=True)
class Decision:
    key: str
    value: str
    reason: str


@dataclass(frozen=True, slots=True)
class PrefixAction:
    id: str
    kind: Literal["component", "dll_override", "registry", "winver", "env", "file"]
    params: Mapping[str, str]
    reversible: bool = True


@dataclass(frozen=True, slots=True)
class RuntimePlan:
    plan_id: str
    runner: RunnerRef
    prefix_class: str
    dedicated_prefix: bool
    d3d_layers: Sequence[Literal["dxvk", "vkd3d-proton", "wined3d"]]
    prefix_actions: Sequence[PrefixAction]
    env: Mapping[str, str]
    launch_args: Sequence[str]
    decisions: Sequence[Decision]
    fallback_plan_id: str | None
    resolver_version: str


# --- 5. Prefix ------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class PrefixSpec:
    prefix_id: PrefixId
    path: Path
    arch: Arch
    runner: RunnerRef
    applied_actions: Sequence[str]
    created_at: str
    schema_version: int


class PrefixService(Protocol):
    def ensure(self, plan: RuntimePlan, profile: AppProfile) -> PrefixSpec: ...
    def apply(self, prefix: PrefixSpec, actions: Sequence[PrefixAction]) -> PrefixSpec: ...
    def rollback(self, prefix_id: PrefixId, action_id: str) -> PrefixSpec: ...
    def list(self) -> Sequence[PrefixSpec]: ...
    def delete(self, prefix_id: PrefixId, *, confirm: bool) -> None: ...


# --- 6. Execution ---------------------------------------------------------
@dataclass(frozen=True, slots=True)
class LaunchSpec:
    run_id: RunId
    app: AppProfile
    prefix: PrefixSpec
    plan: RuntimePlan
    working_dir: Path
    extra_args: Sequence[str] = ()


@dataclass(frozen=True, slots=True)
class RunResult:
    run_id: RunId
    exit_code: int | None
    signal: int | None
    duration_s: float
    crashed: bool
    log_dir: Path
    last_stderr_lines: Sequence[str]


class RunHandle(Protocol):
    run_id: RunId

    def wait(self, timeout: float | None = None) -> RunResult: ...
    def terminate(self, *, force: bool = False) -> None: ...


class WineService(Protocol):
    def launch(self, spec: LaunchSpec) -> RunHandle: ...
    def install_runner(self, ref: RunnerRef) -> RunnerRef: ...


# --- 7. Manager API and events -------------------------------------------
@dataclass(frozen=True, slots=True)
class LaunchRequest:
    path: Path
    args: Sequence[str] = ()
    origin: Literal["double_click", "cli", "gui", "service_menu"] = "gui"
    override_plan_id: str | None = None
    interactive: bool = True


@dataclass(frozen=True, slots=True)
class Event:
    run_id: RunId
    state: RunState
    ts: str
    message: str
    progress: float | None
    severity: Severity = Severity.INFO
    data: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class DiagnosticReport:
    run_id: RunId
    summary: str
    likely_causes: Sequence[str]
    suggested_actions: Sequence[str]
    retry_plan_id: str | None
    log_dir: Path


class ManagerAPI(Protocol):
    def submit(self, request: LaunchRequest) -> RunId: ...
    def subscribe(self, run_id: RunId | None = None) -> AsyncIterator[Event]: ...
    def cancel(self, run_id: RunId) -> None: ...
    def get_report(self, run_id: RunId) -> DiagnosticReport | None: ...
    def library(self) -> Sequence[AppProfile]: ...
    def plan_for(self, app_id: AppId) -> RuntimePlan: ...
    def set_override(self, app_id: AppId, overrides: Mapping[str, str]) -> None: ...
    def doctor(self) -> Sequence[Event]: ...


# --- 8. Errors ------------------------------------------------------------
class WindexError(Exception):
    """Base error. Callers branch on `code`, never on message text."""

    code: str = "WINDEX_ERROR"

    def __init__(self, user_message: str, *, detail: str | None = None) -> None:
        super().__init__(user_message)
        self.user_message = user_message
        self.detail = detail


class AnalysisError(WindexError):
    code = "ANALYZE_UNREADABLE"


class PrefixBusyError(WindexError):
    code = "PREFIX_BUSY"


ERROR_CODES: frozenset[str] = frozenset(
    {
        "ANALYZE_UNREADABLE", "ANALYZE_NOT_PE", "ANALYZE_UNSUPPORTED_ARCH",
        "RESOLVE_NO_RUNNER", "RESOLVE_HOST_UNSUPPORTED",
        "PREFIX_BUSY", "PREFIX_CORRUPT", "PREFIX_ACTION_FAILED", "PREFIX_NOT_FOUND",
        "RUNNER_DOWNLOAD_FAILED", "RUNNER_CHECKSUM_MISMATCH",
        "LAUNCH_FAILED", "LAUNCH_TIMEOUT",
        "CONFIG_INVALID", "STORE_MIGRATION_FAILED",
    }
)
