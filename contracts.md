# Windex OS Contracts

Status: DRAFT v0.1. Owner: Agent 01. Changing a contract requires a version bump and a note in the changelog below.

All types are Python 3.11+ dataclasses in `windex/types.py`. All paths are `pathlib.Path`.

## Types

```python
@dataclass(frozen=True)
class AppProfile:
    path: Path
    kind: Literal["exe", "msi", "installer", "unknown"]
    arch: Literal["x86", "x64", "arm64", "unknown"]
    graphics_api: set[Literal["d3d9", "d3d10", "d3d11", "d3d12", "vulkan", "opengl", "none"]]
    dotnet: str | None            # e.g. "4.8", None if not needed
    vcredist: list[str]           # e.g. ["2015-2022"]
    needs_winetricks: list[str]
    confidence: float             # 0.0 to 1.0

@dataclass(frozen=True)
class RuntimeChoice:
    runtime: Literal["wine", "proton", "umu"]
    version: str
    dxvk: bool
    vkd3d_proton: bool

@dataclass(frozen=True)
class LaunchSpec:
    app_id: str
    exe: Path
    args: list[str]
    prefix: Path
    runtime: RuntimeChoice
    env: dict[str, str]
    cwd: Path

@dataclass(frozen=True)
class RunResult:
    exit_code: int
    duration_s: float
    log_path: Path
    error: WindexError | None

@dataclass(frozen=True)
class WindexError:
    code: str                     # see Error codes
    message: str
    hint: str | None
```

## Module interfaces

```python
# analyzer
def analyze(path: Path) -> AppProfile: ...

# wine
def run(spec: LaunchSpec) -> RunResult: ...
def create_prefix(prefix: Path, runtime: RuntimeChoice) -> None: ...
def install_component(prefix: Path, runtime: RuntimeChoice, name: str) -> None: ...

# manager
def launch(path: Path, *, overrides: dict[str, str] | None = None) -> RunResult: ...
def choose_runtime(profile: AppProfile) -> RuntimeChoice: ...
def list_apps() -> list[AppRecord]: ...
def forget_app(app_id: str) -> None: ...
```

## Rules

1. `analyzer.analyze` is pure: no network, no writes, no subprocesses.
2. `wine.run` never raises for application failures. It returns `RunResult` with `error` set. It raises only for programmer errors.
3. `manager.launch` is the only function that frontends call to start an app.
4. `gui` and `cli` receive results through `RunResult`, never by parsing logs.
5. `app_id` is `sha256(normalized exe path)[:16]`.

## Error codes

| Code | Meaning |
|---|---|
| `E_NOT_PE` | File is not a valid PE binary |
| `E_RUNTIME_MISSING` | Requested runtime is not installed |
| `E_PREFIX_FAILED` | Prefix creation or repair failed |
| `E_COMPONENT_FAILED` | Dependency install failed |
| `E_LAUNCH_FAILED` | Process did not start |
| `E_CRASH` | Process exited abnormally |

## Changelog

- v0.1: initial draft
