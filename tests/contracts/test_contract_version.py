from windex.core import CONTRACT_VERSION


def test_contract_version_is_frozen_at_v1() -> None:
    assert CONTRACT_VERSION == "1.0.0"
