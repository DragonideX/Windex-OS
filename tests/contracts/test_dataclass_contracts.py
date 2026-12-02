from dataclasses import FrozenInstanceError, fields, is_dataclass

import pytest

from windex.core import contracts


CONTRACT_DATACLASSES = (
    contracts.Detection,
    contracts.AppProfile,
    contracts.RunnerRef,
    contracts.HostCapabilities,
    contracts.Decision,
    contracts.PrefixAction,
    contracts.RuntimePlan,
    contracts.PrefixSpec,
    contracts.LaunchSpec,
    contracts.RunResult,
    contracts.LaunchRequest,
    contracts.Event,
    contracts.DiagnosticReport,
)


@pytest.mark.parametrize("contract_type", CONTRACT_DATACLASSES)
def test_contract_dataclasses_are_frozen_and_slotted(
    contract_type: type[object],
) -> None:
    assert is_dataclass(contract_type)
    parameters = getattr(contract_type, "__dataclass_params__")
    assert parameters.frozen is True
    assert "__slots__" in contract_type.__dict__
    assert contract_type.__slots__ == tuple(field.name for field in fields(contract_type))


@pytest.mark.parametrize("contract_type", CONTRACT_DATACLASSES)
def test_contract_dataclasses_reject_field_mutation(
    contract_type: type[object],
) -> None:
    instance = object.__new__(contract_type)
    first_field = fields(contract_type)[0].name
    with pytest.raises(FrozenInstanceError):
        setattr(instance, first_field, None)


def test_contract_protocols_are_runtime_protocol_definitions() -> None:
    assert contracts.PrefixService._is_protocol is True
    assert contracts.RunHandle._is_protocol is True
    assert contracts.WineService._is_protocol is True
    assert contracts.ManagerAPI._is_protocol is True
