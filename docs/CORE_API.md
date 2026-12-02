# Windex Core API (Agent 02)

Modules: `windex.models`, `windex.config`, `windex.database`.
Dependencies: Python standard library only. Tests need `pytest` (dev only).
No external commands or system packages are required.

All errors derive from `windex.models.CoreError` and expose `.code`, `.message`,
`.details`, `.to_dict()`.

| Exception | code | Raised when |
|---|---|---|
| `ValidationError` (also a `ValueError`) | `validation_error` | bad value; `details["field"]` names it |
| `ConfigError` | `config_error` | config unreadable/invalid/newer than supported |
| `DatabaseError` | `database_error` | any DB failure that is not corruption |
| `CorruptDatabaseError` | `database_corrupt` | DB file corrupt / not SQLite |
| `CorruptRecordError` | `record_corrupt` | one stored row cannot be decoded |
| `MigrationError` | `migration_error` | migration failed, or DB/config is newer |
| `DuplicateAppIdError` | `duplicate_app_id` | `add_app` with an existing id |
| `AppNotFoundError` | `app_not_found` | unknown id |

## Typical startup

```python
from windex.config import WindexPaths, load_config
from windex.database import Database

paths = WindexPaths.from_environment()
paths.ensure_dirs()                                   # 0700 dirs
result = load_config(paths.config_file)               # raises ConfigError if invalid
config = result.config
db = Database(paths.database_file)                    # raises CorruptDatabaseError if damaged
```

For a GUI that must always start, use `load_config(..., on_invalid="reset")` and
`Database(..., on_corrupt="quarantine")`, then show `result.warnings` /
`db.recovered_from` to the user. Both keep the damaged file under a
`.invalid-<stamp>` / `.corrupt-<stamp>` name; nothing is deleted.

## models

Enums (string-valued; `X.parse(value)` accepts strings, case-insensitive):
`Architecture` (x86, x64, arm32, arm64, unknown), `InstallStatus` (not_installed,
installing, installed, failed, uninstalling, broken), `CompatibilityStatus`
(unknown, supported, partial, unsupported), `RuntimeKind` (auto, wine, proton, umu),
`IssueCode` (kernel_driver, anticheat, drm, windows_service, hardware_driver,
microsoft_component, other), `LogLevel`, `ThemePreference`.

Dataclasses (validate on construction; call `.validate()` after mutating;
`to_dict()` / `from_dict()` are strict and reject unknown keys):

- `AppRecord(app_id, name, executable_path, installer_path, prefix_path,
  architecture, install_status, compat_status, compat_issues, runtime,
  launch_args, metadata, created_at, updated_at)`; `AppRecord.new(name, **kw)`
  generates an id; `record.copy_with(**changes)` returns a validated copy.
  Paths must be absolute host paths.
- `RuntimeSettings(kind, runtime_version, dxvk, vkd3d, esync, fsync,
  windows_version, dll_overrides, env)`; `None` flags = "runtime manager decides".
- `CompatibilityIssue(code, message)` for honest unsupported-requirement reporting.
- `UserPreferences(language, theme, default_runtime, log_retention_per_app,
  show_advanced_options)`. There is intentionally no option to disable
  untrusted-file warnings.
- `AppLogEntry`.

Helpers: `generate_app_id(name)`, `validate_app_id(id)`, `is_sensitive_key(name)`,
`utcnow()`.

Secrets: env var names, metadata keys and launch arguments that look like
credentials (password, token, secret, api key, ...) are rejected. This is a
guard against accidents, not a guarantee. Log text is not redacted.

## config

- `WindexPaths.from_environment()` / `.under(root)`; properties `config_file`,
  `database_file`, `prefixes_dir`, `logs_dir`; `ensure_dirs()`.
  Overrides: `WINDEX_CONFIG_DIR`, `WINDEX_DATA_DIR`, `WINDEX_STATE_DIR`, else XDG.
- `load_config(path, on_invalid="raise"|"reset", persist_migration=True)` ->
  `ConfigLoadResult(config, source, migrated_from, backup_path, warnings)`.
  Missing file -> defaults, nothing written. Newer schema -> always `ConfigError`.
- `save_config(config, path)`: validated, atomic, mode 0600.
- `WindexConfig(preferences, default_runtime)`; `CONFIG_MIGRATIONS` maps
  from-version -> function producing the next version.

## database

- `Database(path, on_corrupt="raise"|"quarantine", migrations=None,
  backup_before_migrate=True)`; context manager; `close()`.
- Apps: `add_app`, `update_app`, `get_app`, `has_app`, `list_apps(install_status=,
  compat_status=, skip_invalid=)`, `delete_app`, `set_install_status`,
  `set_compat_status`, `invalid_rows()`.
  `add_app`/`update_app` return the stored record (`updated_at` set by the DB;
  `created_at` preserved on update).
- Logs: `add_log(app_id, message, level=, source=)`, `get_logs(app_id, limit=,
  min_level=, newest_first=)`, `prune_logs(app_id, keep)`. Callers should prune
  using `config.preferences.log_retention_per_app`.
- `transaction()` groups operations atomically; `integrity_check()`;
  `schema_version`.
- `delete_app` removes the record and its log rows only. It never deletes a
  prefix or any file, so the installer/uninstaller owns user-data handling.

### Adding a schema migration (any agent that needs a column)

Do not edit the tables directly. Propose a `Migration(version=N+1, ...)` appended
to `DEFAULT_MIGRATIONS` to Agent 02; it runs in a transaction, with an automatic
backup first, and rolls back on failure.
