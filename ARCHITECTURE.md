# Windex OS Architecture

Status: DRAFT v0.1. Owner: Agent 01 (Chief Architect).

## Goal

Double-click a Windows application on Linux and have it run, with no manual Wine configuration.

## Stack

- Base: Fedora, KDE Plasma
- Language and UI: Python 3, PySide6
- Runtime layer: Wine, Proton, UMU launcher, DXVK, VKD3D-Proton

## Layers

```
desktop / open_exe   -> entry points (file association, .desktop files, context menu)
gui / cli            -> user-facing frontends
manager              -> app registry, prefixes, runtime selection, launch orchestration
analyzer             -> inspects an .exe/.msi and produces an AppProfile
wine                 -> thin wrapper over Wine/Proton/UMU processes
```

Dependencies point downward only. A layer never imports from a layer above it.

## Module responsibilities

| Module | Responsibility | Must not |
|---|---|---|
| `analyzer` | Read PE headers, imports, installer type; output `AppProfile` | Launch processes, touch prefixes |
| `manager` | Choose runtime, create/reuse prefix, apply fixes, launch, record result | Parse binaries, draw UI |
| `wine` | Build env and command lines, run and monitor processes | Make policy decisions |
| `gui` | Present state, collect user intent | Call `wine` directly |
| `cli` | Same intents as `gui`, scriptable | Duplicate manager logic |
| `desktop` / `open_exe` | Integrate with KDE and file associations | Contain business logic |

## Data flow for a double-click

1. `open_exe` receives a file path.
2. `manager.launch(path)` calls `analyzer.analyze(path)` and gets an `AppProfile`.
3. `manager` selects a runtime and prefix (see `contracts.md`).
4. `manager` calls `wine.run(LaunchSpec)` and gets a `RunResult`.
5. `manager` stores the result so the next launch can reuse working settings.

## Storage

- Config: `~/.config/windex/`
- Prefixes: `~/.local/share/windex/prefixes/<app_id>/`
- Runtimes: `~/.local/share/windex/runtimes/`
- Logs: `~/.local/state/windex/logs/`

## Design principles

1. Contracts first: no agent implements a module before its contract is in `contracts.md`.
2. Automatic by default, overridable by the user.
3. One prefix per app unless the profile says sharing is safe.
4. Every launch is logged with the full command line and environment diff.
5. Failures produce a structured error, never a bare traceback.

## Open questions

- Prefix sharing policy between apps
- Update channel for bundled runtimes
- Anti-cheat titles: unsupported in v0.1
