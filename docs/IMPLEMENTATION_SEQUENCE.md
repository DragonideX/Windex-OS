# Windex OS — Implementation Dependency Sequence

**Applies to:** Architecture v1.0.0 (frozen). **Owner:** Agent 01.
Sequence is derived from the layer table in Architecture §4 and the contracts. Because contracts are frozen, work inside a wave runs in parallel against the Protocols and fixtures, not against each other's code.

## Waves

| Wave | Work | Starts when | Done when |
|---|---|---|---|
| 0 | `core/contracts.py` (Agent 01), contract tests, `.importlinter`, repo layout | Docs at `docs/` | Contract tests green on main |
| 1 | `core` support modules: errors, paths, config, logging, store, serialize | Wave 0 | Serialization round-trip tests pass for every contract type |
| 2 | `analyzer`, `resolver`, `prefix`, `wine` (four parallel streams), plus `data/compat` | Wave 1 | Each package passes its contract guarantees (contracts §3–§6) against fixtures |
| 3 | `manager` | Wave 2 packages expose their public API (stubs acceptable) | State machine, event ordering and `submit` < 50 ms guarantees pass; end-to-end run with fake `WineService` |
| 4 | `cli`, `gui`, `desktop` + `open_exe` (three parallel streams) | `manager.api` stable | Each drives a run through the manager; `open_exe` first feedback < 200 ms |
| 5 | `packaging`, integration tests on real Wine/Proton, compat DB expansion, doc polish | Wave 4 | RPM installs on clean Fedora KDE; double-click launches a reference app |

## Critical path

`contracts.py → core → (analyzer ∥ resolver ∥ prefix ∥ wine) → manager → open_exe/desktop → packaging`

`manager` is the only integration point of the middle layers. Starting it early against stub services is allowed and recommended, because it is the longest remaining dependency.

## Hard dependencies (cannot start before)

- `resolver` needs `AppProfile` and `HostCapabilities` types only (not the analyzer implementation).
- `prefix` needs `RuntimePlan`, `PrefixAction`, `PrefixSpec` types only.
- `wine` needs `LaunchSpec`, `RunResult`, `RunnerRef` types only.
- `manager` needs the four Protocols and `core.store`; it integrates real implementations as they land.
- `gui`, `cli`, `desktop` need `ManagerAPI`, `Event`, `LaunchRequest`, `DiagnosticReport`; they develop against a fake manager.

## Gates

1. **Gate A (end of Wave 0):** contract tests green, import-linter active.
2. **Gate B (end of Wave 2):** all four L1/L2 packages meet their stated guarantees.
3. **Gate C (end of Wave 3):** fake-wine end-to-end run passes with correct event order.
4. **Gate D (end of Wave 5):** real-Wine reference app launches by double-click.

Agent 01 signs off each gate. A package that fails a gate returns to its owner; it does not block unrelated streams.

## Mapping to the ten agents

Agent numbers are mapped to rows by the shared ten-agent spec. Until that mapping is merged into `REPOSITORY_STRUCTURE.md` §2, the sequence applies to packages, not named agents.
