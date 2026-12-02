# Windex OS

Windex OS is a Linux desktop compatibility manager intended to make launching Windows applications feel native. A user selects or double-clicks a Windows application while Windex analyzes it, chooses a compatible runtime configuration, and manages the required environment.

The frozen v1.0.0 architecture targets Fedora KDE Plasma and builds on established projects such as Wine, Proton-GE, UMU, DXVK, and VKD3D-Proton. Compatibility is application- and anti-cheat-specific; Windex does not bypass anti-cheat systems or promise that every Windows application will run.

## Project status

The repository is implementing the frozen Architecture v1.0.0 in dependency-ordered waves. Wave 0 establishes the contract package, package layout, architecture import rules, and contract tests. This foundation is scaffolding, not yet a runnable desktop application.

## Development

Requires Python 3.12 or newer.

```bash
python -m pip install -e '.[dev]'
pytest
ruff check .
ruff format --check .
lint-imports
mypy
```

See [the architecture](docs/ARCHITECTURE.md), [contracts](docs/contracts.md), [development rules](docs/DEVELOPMENT_RULES.md), and [implementation sequence](docs/IMPLEMENTATION_SEQUENCE.md).
