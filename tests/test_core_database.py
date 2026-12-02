"""Tests for windex.database (Agent 02)."""

import os
import sqlite3
import stat
import threading

import pytest

from windex.database import DEFAULT_MIGRATIONS, LATEST_SCHEMA_VERSION, Database, Migration
from windex.models import (
    AppNotFoundError,
    AppRecord,
    CompatibilityIssue,
    CompatibilityStatus,
    CorruptDatabaseError,
    CorruptRecordError,
    DatabaseError,
    DuplicateAppIdError,
    InstallStatus,
    LogLevel,
    MigrationError,
    RuntimeSettings,
    ValidationError,
)


def make_record(app_id="app-one", name="App One", **kw):
    base = dict(
        app_id=app_id,
        name=name,
        executable_path="/prefix/drive_c/app.exe",
        installer_path="/downloads/setup.exe",
        prefix_path="/prefix",
        architecture="x64",
        install_status="installed",
        compat_status="partial",
        compat_issues=[CompatibilityIssue("anticheat", "Needs vendor-supported anti-cheat")],
        runtime=RuntimeSettings(kind="proton", dxvk=True, env={"WINEDEBUG": "-all"}),
        launch_args=["--windowed"],
        metadata={"publisher": "Example"},
    )
    base.update(kw)
    return AppRecord(**base)


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "data" / "windex.db"


@pytest.fixture
def db(db_path):
    with Database(db_path) as database:
        yield database


# ----- save / load ----------------------------------------------------------


def test_fresh_database_has_latest_schema(db):
    assert db.schema_version == LATEST_SCHEMA_VERSION
    assert db.integrity_check() == []
    assert db.list_apps() == []


def test_database_file_is_private(db, db_path):
    assert stat.S_IMODE(os.stat(db_path).st_mode) == 0o600


def test_save_and_load_record_round_trip(db_path):
    record = make_record()
    with Database(db_path) as db:
        stored = db.add_app(record)
    with Database(db_path) as db:  # reopen: proves persistence
        loaded = db.get_app("app-one")
    assert loaded == stored
    assert loaded.runtime == record.runtime
    assert loaded.compat_issues == record.compat_issues
    assert loaded.prefix_path == record.prefix_path
    assert loaded.created_at == record.created_at


def test_update_preserves_created_at_and_changes_fields(db):
    original = db.add_app(make_record(created_at="2020-01-01T00:00:00+00:00"))
    changed = original.copy_with(
        name="Renamed", created_at="2030-01-01T00:00:00+00:00", launch_args=["-x"]
    )
    stored = db.update_app(changed)
    loaded = db.get_app("app-one")
    assert loaded == stored
    assert loaded.name == "Renamed" and loaded.launch_args == ["-x"]
    assert loaded.created_at.year == 2020  # DB value wins
    assert loaded.updated_at >= original.updated_at


def test_update_and_get_and_delete_unknown_id(db):
    with pytest.raises(AppNotFoundError):
        db.update_app(make_record(app_id="ghost"))
    with pytest.raises(AppNotFoundError):
        db.get_app("ghost")
    with pytest.raises(AppNotFoundError):
        db.delete_app("ghost")
    assert db.has_app("ghost") is False


def test_get_app_invalid_id_is_validation_error(db):
    with pytest.raises(ValidationError):
        db.get_app("../../etc/passwd")


def test_list_apps_sorted_and_filtered(db):
    db.add_app(make_record("b-app", "beta"))
    db.add_app(make_record("a-app", "Alpha", install_status="failed"))
    db.add_app(make_record("c-app", "alpha two", compat_status="supported"))
    assert [a.app_id for a in db.list_apps()] == ["a-app", "c-app", "b-app"]
    assert [a.app_id for a in db.list_apps(install_status="failed")] == ["a-app"]
    assert [a.app_id for a in db.list_apps(compat_status=CompatibilityStatus.SUPPORTED)] == [
        "c-app"
    ]
    with pytest.raises(ValidationError):
        db.list_apps(install_status="bogus")


def test_status_helpers(db):
    db.add_app(make_record(install_status="installing", compat_status="unknown", compat_issues=[]))
    assert db.set_install_status("app-one", "installed").install_status is InstallStatus.INSTALLED
    issue = CompatibilityIssue("kernel_driver", "Requires a Windows kernel driver")
    rec = db.set_compat_status("app-one", "unsupported", [issue])
    assert rec.compat_status is CompatibilityStatus.UNSUPPORTED
    assert db.get_app("app-one").compat_issues == [issue]
    assert db.set_compat_status("app-one", "unsupported").compat_issues == [issue]  # kept


def test_invalid_record_is_not_written(db):
    record = make_record()
    record.architecture = "mips"  # mutate after construction
    with pytest.raises(ValidationError):
        db.add_app(record)
    assert db.list_apps() == []


# ----- duplicates -----------------------------------------------------------


def test_duplicate_app_id_rejected_and_original_unchanged(db):
    first = db.add_app(make_record(name="First"))
    with pytest.raises(DuplicateAppIdError) as info:
        db.add_app(make_record(name="Second"))
    assert info.value.details["app_id"] == "app-one"
    assert info.value.to_dict()["code"] == "duplicate_app_id"
    assert db.list_apps() == [first]


def test_duplicate_inside_transaction_rolls_back_everything(db):
    db.add_app(make_record("keep", "Keep"))
    with pytest.raises(DuplicateAppIdError):
        with db.transaction():
            db.add_app(make_record("new-one", "New"))
            db.add_app(make_record("keep", "Dup"))
    assert [a.app_id for a in db.list_apps()] == ["keep"]


def test_concurrent_adds_of_same_id_yield_exactly_one_success(db_path):
    errors, successes = [], []
    with Database(db_path) as db:
        barrier = threading.Barrier(8)

        def worker(n):
            barrier.wait()
            try:
                db.add_app(make_record(name=f"worker {n}"))
                successes.append(n)
            except DuplicateAppIdError as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert len(successes) == 1 and len(errors) == 7
        assert len(db.list_apps()) == 1


# ----- logs -----------------------------------------------------------------


def test_logs_add_get_filter_prune(db):
    db.add_app(make_record())
    db.add_app(make_record("other", "Other"))
    for i in range(5):
        db.add_log("app-one", f"line {i}", level="info" if i % 2 else "error", source="launcher")
    db.add_log("other", "not mine")
    logs = db.get_logs("app-one")
    assert [e.message for e in logs] == [f"line {i}" for i in range(5)]
    assert all(e.entry_id for e in logs) and logs[0].source == "launcher"
    assert [e.message for e in db.get_logs("app-one", limit=2)] == ["line 3", "line 4"]
    assert [e.message for e in db.get_logs("app-one", limit=2, newest_first=True)] == [
        "line 4",
        "line 3",
    ]
    assert {e.level for e in db.get_logs("app-one", min_level=LogLevel.ERROR)} == {LogLevel.ERROR}
    assert db.prune_logs("app-one", keep=2) == 3
    assert [e.message for e in db.get_logs("app-one")] == ["line 3", "line 4"]
    assert [e.message for e in db.get_logs("other")] == ["not mine"]
    assert db.prune_logs("app-one", keep=0) == 2


def test_logs_for_unknown_app_rejected(db):
    with pytest.raises(AppNotFoundError):
        db.add_log("ghost", "hello")


def test_deleting_app_removes_its_logs_only(db):
    db.add_app(make_record())
    db.add_app(make_record("other", "Other"))
    db.add_log("app-one", "a")
    db.add_log("other", "b")
    db.delete_app("app-one")
    assert db.list_apps()[0].app_id == "other"
    assert db.get_logs("other")[0].message == "b"
    count = db._query("SELECT count(*) FROM app_logs WHERE app_id = 'app-one'")[0][0]
    assert count == 0


def test_log_argument_validation(db):
    db.add_app(make_record())
    with pytest.raises(ValidationError):
        db.get_logs("app-one", limit=-1)
    with pytest.raises(ValidationError):
        db.prune_logs("app-one", keep=True)


# ----- corruption -----------------------------------------------------------


def test_garbage_file_raises_corrupt_and_is_left_untouched(db_path):
    db_path.parent.mkdir(parents=True)
    garbage = b"this is definitely not sqlite " * 50
    db_path.write_bytes(garbage)
    with pytest.raises(CorruptDatabaseError) as info:
        Database(db_path)
    assert info.value.to_dict()["code"] == "database_corrupt"
    assert db_path.read_bytes() == garbage
    assert [p.name for p in db_path.parent.iterdir()] == [db_path.name]


def test_garbage_file_quarantined_when_requested(db_path):
    db_path.parent.mkdir(parents=True)
    garbage = b"not sqlite" * 100
    db_path.write_bytes(garbage)
    with Database(db_path, on_corrupt="quarantine") as db:
        assert db.recovered_from is not None
        assert db.recovered_from.read_bytes() == garbage
        assert ".corrupt-" in db.recovered_from.name
        assert db.list_apps() == []
        db.add_app(make_record())  # fresh DB is fully usable
    assert db_path.read_bytes() != garbage


def _populate(db_path, count):
    with Database(db_path) as db:
        for i in range(count):
            db.add_app(make_record(f"app-{i}", f"App {i}", metadata={"pad": "x" * 500}))


def test_damaged_pages_detected_on_open_and_file_untouched(db_path):
    _populate(db_path, 200)
    data = bytearray(db_path.read_bytes())
    assert len(data) > 8192
    for offset in range(4096, min(len(data), 4096 * 6)):  # wreck several interior pages
        data[offset] = 0xFF
    db_path.write_bytes(bytes(data))
    damaged = db_path.read_bytes()
    with pytest.raises(CorruptDatabaseError):
        Database(db_path)
    assert db_path.read_bytes() == damaged


def test_truncated_database_detected_and_recoverable_via_quarantine(db_path):
    _populate(db_path, 100)
    data = db_path.read_bytes()
    db_path.write_bytes(data[: len(data) // 2])
    with pytest.raises(CorruptDatabaseError):
        Database(db_path)
    with Database(db_path, on_corrupt="quarantine") as db:
        assert db.list_apps() == []
        assert db.recovered_from.stat().st_size == len(data) // 2


def test_unversioned_foreign_database_is_refused_and_unchanged(db_path):
    db_path.parent.mkdir(parents=True)
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE something_else (x)")
    conn.commit()
    conn.close()
    before = db_path.read_bytes()
    with pytest.raises(DatabaseError, match="no Windex schema version"):
        Database(db_path)
    assert db_path.read_bytes() == before


def test_corrupt_row_reported_precisely(db_path):
    with Database(db_path) as db:
        db.add_app(make_record("good", "Good"))
        db.add_app(make_record("bad", "Bad"))
    raw = sqlite3.connect(db_path)
    raw.execute("UPDATE apps SET runtime_json = '{not json' WHERE app_id = 'bad'")
    raw.execute("UPDATE apps SET architecture = 'mips' WHERE app_id = 'good'")
    raw.commit()
    raw.close()
    with Database(db_path) as db:
        with pytest.raises(CorruptRecordError) as info:
            db.get_app("bad")
        assert info.value.details["app_id"] == "bad"
        with pytest.raises(CorruptRecordError):
            db.list_apps()
        assert db.list_apps(skip_invalid=True) == []
        assert {app_id for app_id, _ in db.invalid_rows()} == {"bad", "good"}


# ----- migrations -----------------------------------------------------------


def _m2(conn):
    conn.execute("ALTER TABLE apps ADD COLUMN notes TEXT")
    conn.execute("UPDATE apps SET notes = 'migrated'")


def _m3_fails(conn):
    conn.execute("ALTER TABLE apps ADD COLUMN half_done TEXT")
    raise RuntimeError("boom in step 3")


M1, M2, M3 = DEFAULT_MIGRATIONS[0], Migration(2, "add notes", _m2), Migration(3, "bad", _m3_fails)


def test_migration_upgrade_preserves_data_and_makes_backup(db_path):
    with Database(db_path) as db:
        db.add_app(make_record())
        db.add_log("app-one", "hello")
        assert db.last_backup is None  # fresh DB: nothing to back up
    with Database(db_path, migrations=[M1, M2]) as db:
        assert db.schema_version == 2
        assert db.last_backup is not None and "bak-v1" in db.last_backup.name
        assert db.get_app("app-one").name == "App One"  # old code paths still read it
        assert db.get_logs("app-one")[0].message == "hello"
        assert db._query("SELECT notes FROM apps")[0][0] == "migrated"
    backup = sqlite3.connect(db_path.parent / db.last_backup.name)
    assert backup.execute("PRAGMA user_version").fetchone()[0] == 1
    assert backup.execute("SELECT count(*) FROM apps").fetchone()[0] == 1
    backup.close()


def test_failed_migration_rolls_back_and_keeps_previous_version(db_path):
    with Database(db_path, migrations=[M1, M2]) as db:
        db.add_app(make_record())
    with pytest.raises(MigrationError, match="boom in step 3") as info:
        Database(db_path, migrations=[M1, M2, M3])
    assert info.value.details["remains_at"] == 2
    raw = sqlite3.connect(db_path)
    assert raw.execute("PRAGMA user_version").fetchone()[0] == 2
    columns = [r[1] for r in raw.execute("PRAGMA table_info(apps)")]
    assert "half_done" not in columns and "notes" in columns  # step 3 fully undone
    assert raw.execute("SELECT count(*) FROM apps").fetchone()[0] == 1
    raw.close()
    with Database(db_path, migrations=[M1, M2]) as db:  # still opens cleanly
        assert db.get_app("app-one")


def test_newer_database_is_never_modified(db_path):
    with Database(db_path, migrations=[M1, M2]) as db:
        db.add_app(make_record())
    before = db_path.read_bytes()
    with pytest.raises(MigrationError, match="newer"):
        Database(db_path)  # default build only knows version 1
    assert db_path.read_bytes() == before


def test_multi_step_upgrade_from_empty_applies_all_in_order(db_path):
    with Database(db_path, migrations=[M1, M2]) as db:
        assert db.schema_version == 2
        assert db.last_backup is None


def test_backup_can_be_disabled(db_path):
    with Database(db_path) as db:
        db.add_app(make_record())
    with Database(db_path, migrations=[M1, M2], backup_before_migrate=False) as db:
        assert db.last_backup is None
    assert [p.name for p in db_path.parent.iterdir()] == [db_path.name]


def test_migration_numbering_validated(db_path):
    with pytest.raises(MigrationError, match="without gaps"):
        Database(db_path, migrations=[M1, Migration(3, "gap", _m2)])


def test_in_memory_database_works():
    with Database(":memory:") as db:
        db.add_app(make_record())
        assert db.get_app("app-one").name == "App One"


# ----- misc -----------------------------------------------------------------


def test_closed_database_raises_database_error(db_path):
    db = Database(db_path)
    db.close()
    with pytest.raises(DatabaseError, match="closed"):
        db.list_apps()
    db.close()  # idempotent


def test_missing_parent_directory_is_created(tmp_path):
    path = tmp_path / "a" / "b" / "windex.db"
    with Database(path) as db:
        db.add_app(make_record())
    assert path.exists()


def test_unopenable_path_is_database_error_not_corruption(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises((DatabaseError, OSError)) as info:
        Database(blocker / "windex.db")
    assert not isinstance(info.value, CorruptDatabaseError)
