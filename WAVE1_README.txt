Windex OS — Wave 1 Core Support Modules
=======================================

Target branch: develop-v1
Base branch state checked: develop-v1 at 50e542c37fbef4aeb256132419d68cc3427393036ccd30a88bd61b16714104ad
Contract version: 1.0.0 (frozen)

Contents
--------
windex/core/errors.py
windex/core/paths.py
windex/core/config.py
windex/core/logging.py
windex/core/store.py
windex/core/serialize.py
tests/core/__init__.py
tests/core/test_*.py

Important
---------
This archive contains only Wave 1 additions. It deliberately does not include
or replace windex/core/contracts.py or windex/core/__init__.py.

Upload the folders/files into the EXISTING repository on develop-v1, preserving
the paths above. Do not replace the existing contracts.py or __init__.py.
After upload, run:

    python -m pytest -q

If you have the development tools installed, also run:

    ruff check windex/core tests/core
    ruff format --check windex/core tests/core
    mypy --strict windex/core

Implementation notes
--------------------
- Core runtime modules use only the Python standard library.
- Config is TOML, validates known [general] settings, applies WINDEX_* overrides,
  and preserves unknown keys in WindexConfig.extra.
- Paths follow XDG locations and do not create directories until explicitly asked.
- Store is a local SQLite JSON key/value store with numbered forward-only schema
  migrations and owner-only file permissions.
- Serialization reconstructs frozen contract dataclasses, including nested
  enums, Paths, sequences, mappings, optional fields, and Literal fields.
- Logging uses stdlib logging and structured run_id/prefix_id/app_id context.

Testing note
------------
The 23 Wave 1 tests passed in the isolated test harness. The isolated harness
used a local test copy of the frozen contract dataclass shapes; run the tests
again after uploading against the repository's authoritative contracts.py.
ruff and mypy were not installed in the isolated environment, so those checks
have not been claimed as passing.
