# Windex OS — Contracts

**Version:** 1.0.0 (FROZEN)
**Owner:** Agent 01 — Chief Architect

All inter-module communication uses the types below. They live in `windex/core/contracts.py` and are the only types that may cross a package boundary. All are frozen dataclasses (`@dataclass(frozen=True, slots=True)`), JSON-serializable via `windex.core.serialize`, and carry no behavior beyond validation.

```python
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Literal, Mapping, Sequence
```

## 1. Identifiers

```python
AppId = str       # sha256(hex)[:16] of canonical exe path + file hash
PrefixId = str    # "<class>-<8 hex>", e.g. "win64-default-a1b2c3d4"
RunId = str       # ULID
```

## 2. Enumerations

```python
class Arch(str, Enum):
    X86 = "x86"; X64 = "x64"; ARM64 = "arm64"; UNKNOWN = "unknown"

class InstallerKind(str, Enum):
    NONE = "none"; MSI = "msi"; NSIS = "nsis"; INNO = "inno"
    INSTALLSHIELD = "installshield"; WIX = "wix"; SQUIRREL = "squirrel"
    SELF_EXTRACTING = "self_extracting"; UNKNOWN = "unknown"

class GraphicsApi(str, Enum):
    D3D8 = "d3d8"; D3D9 = "d3d9"; D3D10 = "d3d10"; D3D11 = "d3d11"
    D3D12 = "d3d12"; VULKAN = "vulkan"; OPENGL = "opengl"; DDRAW = "ddraw"
    GDI = "gdi"

class RunnerKind(str, Enum):
    PROTON_GE = "proton_ge"; WINE_STAGING = "wine_staging"; WINE_VANILLA = "wine_vanilla"

class RunState(str, Enum):
    QUEUED = "queued"; ANALYZING = "analyzing"; RESOLVING = "resolving"
    PREPARING = "preparing"; LAUNCHING = "launching"; RUNNING = "running"
    EXITED = "exited"; FAILED = "failed"; CANCELLED = "cancelled"

class Severity(str, Enum):
    INFO = "info"; WARNING = "warning"; ERROR = "error"
```

## 3. Analysis contract (analyzer → manager)

```python
@dataclass(frozen=True, slots=True)
class Detection:
    key: str                  # e.g. "anticheat.easyanticheat", "runtime.dotnet48"
    confidence: float         # 0.0–1.0
    evidence: str             # human-readable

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
    needs_dotnet: Sequence[str]          # e.g. ["4.8"], [] if none
    needs_vcredist: Sequence[str]        # e.g. ["2015-2022"]
    signed: bool
    detections: Sequence[Detection]
    compat_entry: str | None             # id of matched compat DB entry
    analyzer_version: str
```

**Guarantees:** `analyze(path)` never executes the file; raises `AnalysisError` (code `ANALYZE_*`) on unreadable or non-PE input; completes in under 2 s for files up to 500 MB on reference hardware.

```python
def analyze(path: Path, *, compat_dirs: Sequence[Path]) -> AppProfile: ...
```

## 4. Resolution contract (resolver → manager)

```python
@dataclass(frozen=True, slots=True)
class HostCapabilities:
    vulkan: bool
    vulkan_version: str | None
    gpu_vendor: Literal["amd", "nvidia", "intel", "other", "unknown"]
    has_32bit_libs: bool
    wayland: bool
    installed_runners: Sequence["RunnerRef"]

@dataclass(frozen=True, slots=True)
class RunnerRef:
    kind: RunnerKind
    version: str              # e.g. "GE-Proton9-20", "9.21-staging"
    path: Path | None         # None if not yet installed

@dataclass(frozen=True, slots=True)
class Decision:
    key: str                  # e.g. "runner", "d3d_layer", "winver"
    value: str
    reason: str               # shown in the GUI "why" panel

@dataclass(frozen=True, slots=True)
class PrefixAction:
    id: str                   # stable, e.g. "dll_override:d3d11=native"
    kind: Literal["component", "dll_override", "registry", "winver", "env", "file"]
    params: Mapping[str, str]
    reversible: bool = True

@dataclass(frozen=True, slots=True)
class RuntimePlan:
    plan_id: str
    runner: RunnerRef
    prefix_class: str                    # "win64-default", "win32-legacy", or "dedicated"
    dedicated_prefix: bool
    d3d_layers: Sequence[Literal["dxvk", "vkd3d-proton", "wined3d"]]
    prefix_actions: Sequence[PrefixAction]
    env: Mapping[str, str]
    launch_args: Sequence[str]
    decisions: Sequence[Decision]
    fallback_plan_id: str | None         # alternate plan for automatic retry
    resolver_version: str

def resolve(profile: AppProfile, host: HostCapabilities) -> RuntimePlan: ...
```

**Guarantees:** Pure and deterministic. Every non-default value in `env` and every `PrefixAction` has a matching `Decision` with a reason.

## 5. Prefix contract (manager ↔ prefix)

```python
@dataclass(frozen=True, slots=True)
class PrefixSpec:
    prefix_id: PrefixId
    path: Path
    arch: Arch
    runner: RunnerRef
    applied_actions: Sequence[str]       # PrefixAction ids
    created_at: str                      # ISO 8601 UTC
    schema_version: int

class PrefixService(Protocol):
    def ensure(self, plan: RuntimePlan, profile: AppProfile) -> PrefixSpec: ...
    def apply(self, prefix: PrefixSpec, actions: Sequence[PrefixAction]) -> PrefixSpec: ...
    def rollback(self, prefix_id: PrefixId, action_id: str) -> PrefixSpec: ...
    def list(self) -> Sequence[PrefixSpec]: ...
    def delete(self, prefix_id: PrefixId, *, confirm: bool) -> None: ...
```

**Guarantees:** `apply` is idempotent. Each applied action writes a journal record before it takes effect and a completion record after. Concurrent mutation of one prefix is serialized by a lock; a second caller waits up to 120 s, then raises `PrefixBusyError`.

## 6. Execution contract (manager ↔ wine)

```python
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

class WineService(Protocol):
    def launch(self, spec: LaunchSpec) -> "RunHandle": ...
    def install_runner(self, ref: RunnerRef) -> RunnerRef: ...   # verifies SHA-256

class RunHandle(Protocol):
    run_id: RunId
    def wait(self, timeout: float | None = None) -> RunResult: ...
    def terminate(self, *, force: bool = False) -> None: ...
```

## 7. Manager public API and events (manager → presentation)

```python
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
    ts: str                          # ISO 8601 UTC
    message: str                     # user-facing, short
    progress: float | None           # 0.0–1.0 when known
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
    def subscribe(self, run_id: RunId | None = None) -> "AsyncIterator[Event]": ...
    def cancel(self, run_id: RunId) -> None: ...
    def get_report(self, run_id: RunId) -> DiagnosticReport | None: ...
    def library(self) -> Sequence[AppProfile]: ...
    def plan_for(self, app_id: AppId) -> RuntimePlan: ...
    def set_override(self, app_id: AppId, overrides: Mapping[str, str]) -> None: ...
    def doctor(self) -> Sequence[Event]: ...
```

**Guarantees:** `submit` returns in under 50 ms and never blocks on analysis. Events for a run are delivered in state-machine order, and the final event is always `EXITED`, `FAILED`, or `CANCELLED`. D-Bus interface name: `org.windex.Manager`, object path `/org/windex/Manager`, methods map 1:1 to `ManagerAPI`.

## 8. Errors

```python
class WindexError(Exception):
    code: str                        # stable, UPPER_SNAKE
    user_message: str                # safe to show in GUI
    detail: str | None = None

# Codes (stable within 1.x)
# ANALYZE_UNREADABLE, ANALYZE_NOT_PE, ANALYZE_UNSUPPORTED_ARCH
# RESOLVE_NO_RUNNER, RESOLVE_HOST_UNSUPPORTED
# PREFIX_BUSY, PREFIX_CORRUPT, PREFIX_ACTION_FAILED, PREFIX_NOT_FOUND
# RUNNER_DOWNLOAD_FAILED, RUNNER_CHECKSUM_MISMATCH
# LAUNCH_FAILED, LAUNCH_TIMEOUT
# CONFIG_INVALID, STORE_MIGRATION_FAILED
```

Callers must handle `WindexError` by `code`, never by message text.

## 9. Compatibility database schema (`data/compat/*.toml`)

```toml
schema = 1

[[entry]]
id = "example-app"
match = { product_name = "Example App", sha256 = ["..."], company = "Example Inc." }  # any-of
notes = "Short reason"

[entry.plan]
runner = "proton_ge"               # optional
d3d_layers = ["dxvk"]              # optional
winver = "win10"                   # optional
dedicated_prefix = false           # optional
env = { "WINEDLLOVERRIDES" = "mscoree=d" }
components = ["vcrun2022", "dotnet48"]
dll_overrides = { "d3d11" = "native" }
```

Unknown keys are ignored with a warning. `schema` mismatch raises `CONFIG_INVALID`.

## 10. Versioning

Contract version is exposed as `windex.core.CONTRACT_VERSION == "1.0.0"`. Components declare `REQUIRES_CONTRACT = "^1.0"` and the manager refuses to load components whose requirement is not satisfied.
