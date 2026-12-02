# Windex OS — Development Rules

**Version:** 1.0.0 (FROZEN)
**Owner:** Agent 01 — Chief Architect
**Applies to:** every agent and contributor.

## 1. Ownership

| Area | Owner |
|---|---|
| `docs/ARCHITECTURE.md`, `docs/contracts.md`, `docs/DEVELOPMENT_RULES.md`, `windex/core/contracts.py` | Agent 01 (sole editor) |
| Each package under `windex/` | The agent assigned to it in the shared spec |
| Cross-package changes | Requires a CCR (§6) |

Edit only files you own. If you need a change elsewhere, file a CCR or open an issue with the owner.

## 2. Boundaries

1. Import only from `windex.core` and from other packages' public API as allowed by Architecture §4.
2. Never import a module whose name starts with `_`, or reach into another package's submodule.
3. Pass data between packages only as contract types. No raw dicts, tuples, or ad-hoc objects across a boundary.
4. Do not add fields to contract types locally. Request them via CCR.
5. Presentation code contains no decision logic.

## 3. Code standards

- Python 3.12+, fully type-annotated, `mypy --strict` clean for `core`, `analyzer`, `resolver`, `manager`; `mypy` clean elsewhere.
- Formatting: `ruff format`; lint: `ruff check` with the repo config. No suppressions without a comment explaining why.
- Public functions and classes have docstrings stating inputs, outputs, and raised `WindexError` codes.
- No global mutable state. Dependencies are passed in (constructor or argument).
- Time is UTC and ISO 8601 in all stored and transmitted values.
- Paths are `pathlib.Path`; never build paths by string concatenation; never assume `$HOME` layout beyond `windex.core.paths`.
- Subprocess calls: argument lists only (`shell=False`), explicit timeout, explicit environment.
- Never run anything as root. Never write outside Windex directories except through `desktop` for MIME and `.desktop` registration.

## 4. Testing

- Every package ships unit tests under `tests/<package>/`. Minimum 85% line coverage for `analyzer`, `resolver`, `prefix`, `manager`.
- `analyzer` and `resolver` tests are fixture-driven and must not need Wine installed.
- `wine` and `prefix` integration tests are marked `@pytest.mark.integration` and are skipped when Wine is absent.
- GUI tests use `pytest-qt` with the offscreen platform.
- A contract test suite (`tests/contracts/`) validates serialization round-trips and the guarantees stated in `contracts.md`. It is owned by Agent 01; failing contract tests block merges.
- Bug fixes include a regression test.

## 5. Error handling and logging

- Raise `WindexError` subclasses with a stable `code`. Do not raise bare `Exception`.
- Never swallow exceptions silently. Log at the boundary where the error is handled.
- User-facing strings come from `user_message`; GUI and CLI do not parse exception text.
- Log with `logging.getLogger(__name__)`; include `run_id` / `prefix_id` / `app_id` as `extra`. No `print` outside `cli`.
- Do not log file contents, environment secrets, or full home paths at INFO or above.

## 6. Contract Change Requests (CCR)

1. Open `docs/ccr/CCR-NNN-short-title.md` with: motivation, exact proposed type/field change, affected packages, backward-compatibility analysis.
2. Agent 01 responds with **approved**, **rejected**, or **modified**. Only additive, defaulted changes can be approved in 1.x.
3. On approval, Agent 01 updates `contracts.md` and `contracts.py`, bumps the minor version (`1.1.0`), and records it in the changelog (§9).
4. Breaking changes are batched for 2.0.0.

Until a CCR is approved, implement against the current contract and use `data: Mapping[str, str]` fields (where provided) for experimental values, namespaced `x-<package>-<key>`.

## 7. Dependencies

- Allowed runtime dependencies: PySide6, `pefile`, `tomli-w`, `platformdirs`, `ulid-py`, `dbus-next` (or `jeepney`), `httpx`. Standard library otherwise.
- Adding a dependency requires approval from Agent 01 and must be available in Fedora repositories or vendored with its license.
- Pin versions in `pyproject.toml`. No dependencies on network services at runtime besides runner and compat-database downloads.

## 8. Git and review

- Branch per task: `agent-NN/<short-topic>`. Small, focused commits with imperative messages.
- A change merges only when CI is green (ruff, mypy, import-linter, tests, contract tests).
- A change touching a package you do not own needs that owner's approval.
- Do not rewrite shared history. Do not commit runners, prefixes, logs, or binaries.

## 9. Versioning and changelog

- Semantic Versioning for both the product and the contract version.
- `CHANGELOG.md` has a `Contracts` section per release. Agent 01 maintains it.
- Release tags are cut only from a green `main`.

## 10. Definition of done

A task is done when:
1. It satisfies the relevant contract guarantees and passes the contract tests.
2. Tests are added and pass; coverage thresholds hold.
3. Lint, type checks, and import-linter pass.
4. Docstrings and, if user-visible, GUI/CLI help text are updated.
5. No TODOs without an issue reference.
6. The owner has written a one-paragraph handoff note in the PR description (what changed, what is risky, what is untested).

## 11. Escalation

Disputes about boundaries, contracts, or ownership go to Agent 01 for a binding decision. Security issues are reported immediately to Agent 01 and are fixed on a private branch before disclosure.
