from pathlib import Path

import pytest

from windex.core.errors import StoreMigrationError
from windex.core.store import Store


def test_store_round_trips_json_values(tmp_path: Path) -> None:
    database = tmp_path / "windex.db"
    with Store(database) as store:
        assert store.schema_version == 1
        store.set("profile", {"name": "Example", "items": [1, True, None]})
        assert store.get("profile") == {"name": "Example", "items": [1, True, None]}
        assert store.get("missing", "fallback") == "fallback"
        assert store.delete("profile") is True
        assert store.delete("profile") is False


def test_store_reopens_persisted_data(tmp_path: Path) -> None:
    database = tmp_path / "windex.db"
    with Store(database) as store:
        store.set("x", 17)
    with Store(database) as store:
        assert store.get("x") == 17


def test_store_refuses_newer_schema(tmp_path: Path) -> None:
    database = tmp_path / "windex.db"
    with Store(database) as store:
        store._connection.execute("UPDATE schema_migrations SET version=99")
    with pytest.raises(StoreMigrationError):
        Store(database)
