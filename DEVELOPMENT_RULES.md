# Windex OS Development Rules

Status: DRAFT v0.1. Owner: Agent 01. Applies to every agent and contributor.

## Process

1. Read `ARCHITECTURE.md` and `contracts.md` before writing code.
2. If a contract is missing or wrong, stop and ask Agent 01. Do not invent an interface.
3. Stay inside your assigned modules. Cross-module changes go through the owner.
4. Each change ships with tests.
5. Keep pull requests small and focused on one module.

## Code

- Python 3.11+, type hints on all public functions.
- Format with `ruff format`, lint with `ruff check`, type-check with `mypy`.
- Follow PEP 8. Max line length 100.
- No global mutable state. Pass dependencies in.
- No bare `except`. Catch specific exceptions and convert to `WindexError`.
- Subprocess calls use argument lists, never `shell=True`.
- Never write outside the storage paths in `ARCHITECTURE.md`.

## Layering

- Imports flow downward only: `desktop/open_exe` -> `gui/cli` -> `manager` -> `analyzer`/`wine`.
- Only `wine` may start Wine, Proton or UMU processes.
- Only `manager` may decide runtime, prefix or fixes.
- UI code contains no policy and no subprocess calls.

## Testing

- `pytest`, files named `tests/test_<module>.py`.
- `analyzer` tests use small fixture binaries, no real applications.
- `wine` tests mock process execution.
- Anything touching a real prefix is marked `@pytest.mark.integration` and skipped by default.

## Logging

- Use the `logging` module, one logger per module (`windex.<module>`).
- Log every launch command and environment diff at INFO.
- Never log secrets or full user home paths at INFO or above.

## Commits and docs

- Commit format: `<module>: <imperative summary>`.
- Public function changes update the docstring and `contracts.md` in the same PR.
- Contract changes bump the version in `contracts.md` and add a changelog line.

## Definition of done

- Tests pass, lint and type checks clean.
- Contract unchanged, or changed with Agent 01 approval.
- No TODOs left without an issue reference.
