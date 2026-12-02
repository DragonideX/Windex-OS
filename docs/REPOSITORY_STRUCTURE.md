# Windex OS — Repository Structure and Ownership Map

**Applies to:** Architecture v1.0.0 (frozen). **Owner:** Agent 01.
This document organizes the repository. It does not change the architecture or contracts.

## 1. Layout

```
windex-os/
├── README.md
├── CHANGELOG.md                     # Agent 01 maintains the "Contracts" section
├── pyproject.toml
├── .importlinter                    # enforces Architecture §4 layer table
├── docs/
│   ├── ARCHITECTURE.md              # Agent 01 (frozen)
│   ├── contracts.md                 # Agent 01 (frozen)
│   ├── DEVELOPMENT_RULES.md         # Agent 01 (frozen)
│   ├── REPOSITORY_STRUCTURE.md      # Agent 01
│   ├── IMPLEMENTATION_SEQUENCE.md   # Agent 01
│   └── ccr/                         # Contract Change Requests
├── scripts/
├── data/
│   └── compat/                      # shipped compatibility database (*.toml)
├── windex/
│   ├── __init__.py
│   ├── core/                        # L0
│   │   ├── contracts.py             # Agent 01 (sole editor)
│   │   ├── errors.py
│   │   ├── paths.py
│   │   ├── config.py
│   │   ├── logging.py
│   │   ├── store.py                 # SQLite + migrations
│   │   └── serialize.py
│   ├── analyzer/                    # L1
│   ├── resolver/                    # L1
│   ├── prefix/                      # L2
│   ├── wine/                        # L2
│   ├── manager/                     # L3  (api.py = public surface)
│   ├── gui/                         # L4
│   ├── cli/                         # L4
│   ├── desktop/                     # L4
│   └── open_exe.py                  # L4
├── packaging/                       # RPM spec, .desktop, MIME, KDE service menus
└── tests/
    ├── contracts/                   # Agent 01
    ├── analyzer/  resolver/  prefix/  wine/  manager/
    ├── gui/  cli/  desktop/
    └── integration/
```

## 2. Ownership map

One owner per path. "Owner" is the only agent who edits it; everyone else uses a CCR or an issue.

| Path | Layer | Owner | Public surface | May import |
|---|---|---|---|---|
| `docs/{ARCHITECTURE,contracts,DEVELOPMENT_RULES,REPOSITORY_STRUCTURE,IMPLEMENTATION_SEQUENCE}.md`, `docs/ccr/`, `CHANGELOG.md`, `.importlinter` | — | Agent 01 | — | — |
| `windex/core/contracts.py`, `tests/contracts/` | L0 | Agent 01 | all contract types | stdlib |
| `windex/core/{errors,paths,config,logging,store,serialize}.py` | L0 | **Assign (Agent __)** | `windex.core.*` | stdlib |
| `windex/analyzer/`, `tests/analyzer/` | L1 | **Assign (Agent __)** | `analyze()` | core |
| `windex/resolver/`, `tests/resolver/` | L1 | **Assign (Agent __)** | `resolve()` | core |
| `windex/prefix/`, `tests/prefix/` | L2 | **Assign (Agent __)** | `PrefixService` | core |
| `windex/wine/`, `tests/wine/` | L2 | **Assign (Agent __)** | `WineService` | core |
| `windex/manager/`, `tests/manager/` | L3 | **Assign (Agent __)** | `ManagerAPI`, D-Bus `org.windex.Manager` | core, analyzer, resolver, prefix, wine (via public API) |
| `windex/gui/`, `tests/gui/` | L4 | **Assign (Agent __)** | none (leaf) | core, manager.api |
| `windex/cli/`, `tests/cli/` | L4 | **Assign (Agent __)** | `windex` entry point | core, manager.api |
| `windex/desktop/`, `windex/open_exe.py`, `tests/desktop/` | L4 | **Assign (Agent __)** | `windex-open` entry point | core, manager.api |
| `data/compat/` | — | **Assign (Agent __)** | schema in contracts §9 | — |
| `packaging/`, `tests/integration/`, `pyproject.toml` | — | **Assign (Agent __)** | — | — |

That is eleven areas for ten agents; Agent 01 holds the first two rows and the rest are for the shared spec to map. Where an agent owns two adjacent areas, the layer table in Architecture §4 still applies per package.

## 3. Rules that follow from the map

1. A pull request touches one owner's paths. Cross-owner changes are split or require both owners' approval.
2. `pyproject.toml` changes need Agent 01 approval when they add a dependency (Development Rules §7).
3. `tests/<package>/` belongs to the same owner as `windex/<package>/`.
4. No package may add files under `windex/core/`, except its owner.

## 4. Path reconciliation (docs at repo root vs `docs/`)

The frozen documents refer to `docs/ARCHITECTURE.md`, `docs/contracts.md`, `docs/DEVELOPMENT_RULES.md`. The canonical location is `docs/`. Relocation is a pure move with no content change: see `scripts/relocate_docs.sh`. The documents contain no relative links to each other, so nothing inside them needs editing; any README or agent brief that links to the root-level paths should be updated to `docs/`.
