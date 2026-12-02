# Windex OS — Architecture

**Version:** 1.0.0 (FROZEN)
**Owner:** Agent 01 — Chief Architect
**Companion documents:** `docs/contracts.md`, `docs/DEVELOPMENT_RULES.md`

## 1. Purpose

Windex OS is a Fedora + KDE Plasma system layer where a user double-clicks a Windows application (`.exe`, `.msi`, `.bat`, `.lnk`) and it runs, with all compatibility configuration chosen and applied automatically. The user never sees Wine, Proton, prefixes, DLL overrides, or runtime versions unless they open Advanced settings.

**Stack:** Python 3.12+, PySide6 (Qt 6), Wine / Proton-GE / UMU launcher, DXVK, VKD3D-Proton.

## 2. Principles

1. **Contracts first.** Modules communicate only through types defined in `contracts.md`. No module imports another module's internals.
2. **One-directional dependencies.** Lower layers never import higher layers (see §4).
3. **Pure core, impure edges.** Analysis and decision logic are pure functions of their inputs. Subprocesses, filesystem writes and network calls happen only in the Execution and Platform layers.
4. **Everything automatic is explainable.** Every automatic decision records a reason string that the GUI can show.
5. **Reversible.** Every prefix change is journaled so it can be rolled back.
6. **Fail soft.** A failed optimization never blocks launch; a failed launch always produces a diagnosable report.

## 3. Component overview

```
 Desktop integration (MIME, .desktop, KDE service menus)
            │  open_exe
            ▼
 ┌─────────────────────────── Presentation ───────────────────────────┐
 │  gui (PySide6)                         cli                         │
 └───────────────────────────────┬────────────────────────────────────┘
                                 │  LaunchRequest / events
 ┌───────────────────────────────▼────────────────────────────────────┐
 │  Orchestration:  manager  (lifecycle, queue, state machine)        │
 └───────┬───────────────────────┬────────────────────────┬───────────┘
         │ AppProfile            │ RuntimePlan            │ PrefixSpec
 ┌───────▼───────┐       ┌───────▼────────┐       ┌───────▼───────────┐
 │ analyzer      │──────▶│ resolver       │──────▶│ prefix            │
 │ (PE inspect,  │       │ (profile →     │       │ (create, patch,   │
 │  heuristics)  │       │  runtime plan) │       │  journal, rollback)│
 └───────────────┘       └────────────────┘       └───────┬───────────┘
                                                          │
 ┌────────────────────────────────────────────────────────▼───────────┐
 │  Execution:  wine  (Wine/Proton/UMU process control, logs, env)    │
 └────────────────────────────────────────────────────────┬───────────┘
 ┌────────────────────────────────────────────────────────▼───────────┐
 │  Platform:  paths, config, logging, store (SQLite), runtimes cache │
 └────────────────────────────────────────────────────────────────────┘
```

## 4. Layers and allowed imports

| Layer | Packages | May import |
|---|---|---|
| L0 Platform | `windex.core` (paths, config, logging, store, errors, contracts) | stdlib only |
| L1 Analysis | `windex.analyzer`, `windex.resolver` | L0 |
| L2 Execution | `windex.prefix`, `windex.wine` | L0 |
| L3 Orchestration | `windex.manager` | L0, L1, L2 |
| L4 Presentation | `windex.gui`, `windex.cli`, `windex.desktop`, `windex.open_exe` | L0, L3 (public API only) |

L1 and L2 do not import each other. The manager is the only component that connects them. A CI import-linter check enforces this table.

## 5. Components

### 5.1 analyzer (L1)
Input: path to a Windows executable or installer. Output: `AppProfile`.
- Parses PE headers (machine type, subsystem, imports, resources, version info, signature presence).
- Detects installer technology (MSI, NSIS, Inno Setup, InstallShield, WiX, Squirrel, portable).
- Detects graphics API usage (D3D8/9/10/11/12, Vulkan, OpenGL), .NET / VC++ runtime needs, DRM and anti-cheat markers, 32/64-bit.
- Matches against the local **compatibility database** (`data/compat/*.toml`) for known overrides.
- Pure and side-effect free apart from reading the target file. Never executes the target.

### 5.2 resolver (L1)
Input: `AppProfile` + `HostCapabilities`. Output: `RuntimePlan`.
- Selects runner (Proton-GE via UMU, Wine staging, Wine vanilla) and version.
- Selects translation layers: DXVK for D3D8–11, VKD3D-Proton for D3D12, WineD3D fallback for OpenGL or old DirectDraw titles.
- Produces a list of `PrefixAction`s (winetricks-equivalent components, DLL overrides, registry keys, Windows version).
- Deterministic: same input gives same plan. Each choice carries a `reason`.

### 5.3 prefix (L2)
- Creates and owns prefixes under `~/.local/share/windex/prefixes/<prefix_id>/`.
- Prefix policy: one shared prefix per **compat class** by default (e.g. `win64-default`, `win32-legacy`); a dedicated prefix per app when the plan demands incompatible settings.
- Applies `PrefixAction`s idempotently and writes a journal entry per action (`journal.jsonl`) to support rollback.
- Records installed apps and their launchable entry points.

### 5.4 wine (L2)
- Builds the final environment and command line from `RuntimePlan` + `PrefixSpec`.
- Launches and supervises the process (stdout/stderr capture, exit code, crash detection, timeout/kill).
- Writes per-run log bundles to `~/.local/state/windex/runs/<run_id>/`.
- Downloads and verifies runners and layers through the runtime cache (checksum required).

### 5.5 manager (L3)
- Owns the launch state machine: `queued → analyzing → resolving → preparing → launching → running → exited | failed`.
- Handles concurrency: one prefix-mutating operation at a time per prefix (file lock); multiple runs of the same prefix allowed.
- Emits `Event`s for GUI/CLI consumption. Exposes the public API in `windex.manager.api`.
- Handles installer flow: run installer, detect new executables created, register them as apps.

### 5.6 gui, cli, desktop, open_exe (L4)
- `open_exe` is the entry point for file-manager double-click. It must show first feedback within 200 ms and never block on analysis.
- `gui` is a thin PySide6 client: progress dialog, app library, per-app settings, log viewer, "why was this chosen" panel.
- `cli` mirrors the manager API (`windex run`, `windex analyze`, `windex prefix list`, `windex doctor`).
- `desktop` installs MIME associations, `.desktop` files, and KDE Dolphin service menus.
- No business logic in Presentation. If a decision is needed, it belongs in resolver or manager.

## 6. Primary flow: double-click

1. Dolphin invokes `open_exe <path>`.
2. `open_exe` sends `LaunchRequest` to manager (via local D-Bus service `org.windex.Manager`, falling back to in-process).
3. manager → analyzer: `AppProfile`.
4. manager → resolver: `RuntimePlan`.
5. manager → prefix: ensure prefix, apply missing actions (journaled).
6. manager → wine: launch; stream events.
7. On exit, manager stores the outcome and, on failure, produces a `DiagnosticReport` with suggested remediations. Remediations may trigger one automatic retry with an alternate `RuntimePlan` (max 2 retries).

## 7. Data and storage

| Item | Location |
|---|---|
| Config | `~/.config/windex/config.toml` |
| Prefixes | `~/.local/share/windex/prefixes/` |
| Runtimes cache | `~/.local/share/windex/runtimes/` |
| State DB (SQLite) | `~/.local/share/windex/windex.db` |
| Run logs | `~/.local/state/windex/runs/` |
| Compat database (shipped) | `/usr/share/windex/compat/` |
| Compat database (user) | `~/.config/windex/compat.d/` |

User compat entries override shipped entries. Schema migrations are numbered and forward-only; the DB records `schema_version`.

## 8. Cross-cutting rules

- **Errors:** All raised errors derive from `WindexError` with a stable `code`. See `contracts.md` §8.
- **Logging:** Python `logging`, structured fields (`run_id`, `prefix_id`, `app_id`). Debug logs are off by default.
- **Config:** Typed, validated on load, unknown keys preserved. Environment variables `WINDEX_*` override file values.
- **Threading:** GUI thread never performs I/O. The manager runs on an asyncio loop; blocking work uses a bounded executor.
- **Security:** Never execute target files during analysis. Never run Wine as root. Runtime downloads require HTTPS and SHA-256 verification. Prefixes are not shared across OS users.
- **Telemetry:** None. No network access except runtime and compat-database downloads the user has enabled.
- **Packaging:** RPM (`windex`, `windex-gui`, `windex-desktop`); Python package `windex` with entry points `windex`, `windex-open`.

## 9. Compatibility policy

The v1.0.0 contracts are stable. Within 1.x:
- Fields may be **added** with defaults.
- Fields and enum values may not be removed or change meaning.
- Breaking changes require a 2.0.0 release and a migration note.

## 10. Non-goals for 1.x

Windows driver support, kernel-level anti-cheat, Windows services as system daemons, virtual machine fallback, and cross-user prefix sharing.

## 11. Change control

This document and the contracts are frozen at 1.0.0. Any change is requested through a **Contract Change Request** (CCR) to Agent 01 as defined in `DEVELOPMENT_RULES.md` §6. Agent 01 is the only approver.
