"""JSON serialization and reconstruction for frozen Windex contract types."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import fields, is_dataclass
from enum import Enum
from pathlib import Path
from types import UnionType
from typing import Any, TypeVar, cast, get_args, get_origin, get_type_hints

from windex.core import contracts

T = TypeVar("T")
_CONTRACT_TYPES = {
    name: value
    for name, value in vars(contracts).items()
    if isinstance(value, type) and is_dataclass(value)
}


def to_primitive(value: Any) -> Any:
    """Convert contract values to JSON-compatible dictionaries and scalars."""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    if is_dataclass(value) and not isinstance(value, type):
        return {item.name: to_primitive(getattr(value, item.name)) for item in fields(value)}
    if isinstance(value, Mapping):
        return {str(key): to_primitive(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_primitive(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"Unsupported value for Windex JSON serialization: {type(value).__name__}")


def dumps(value: Any, *, indent: int | None = None) -> str:
    """Serialize a contract object or JSON-compatible value to JSON text."""
    return json.dumps(to_primitive(value), ensure_ascii=False, indent=indent, sort_keys=True, allow_nan=False)


def _convert(value: Any, annotation: Any) -> Any:
    if value is None:
        return None
    origin = get_origin(annotation)
    args = get_args(annotation)

    if origin in (UnionType,):
        for option in args:
            if option is type(None):
                continue
            try:
                return _convert(value, option)
            except (TypeError, ValueError, KeyError):
                continue
        return value
    # typing.Union uses this origin on Python 3.12.
    if str(origin) == "typing.Union":
        for option in args:
            if option is type(None):
                continue
            try:
                return _convert(value, option)
            except (TypeError, ValueError, KeyError):
                continue
        return value
    if origin is not None and args:
        if origin in (list, tuple, Sequence):
            converted = [_convert(item, args[0]) for item in value]
            # Contract fields are declared as Sequence and are frozen records;
            # materialize them as tuples so reconstructed contracts stay immutable.
            return converted if origin is list else tuple(converted)
        if origin in (dict, Mapping):
            key_type, value_type = args
            return {
                _convert(key, key_type): _convert(item, value_type)
                for key, item in value.items()
            }
        if str(origin).endswith("Literal"):
            if value not in args:
                raise ValueError(f"{value!r} is not one of {args!r}")
            return value

    if annotation is Any:
        return value
    if annotation is Path:
        return Path(value)
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return annotation(value)
    if isinstance(annotation, type) and is_dataclass(annotation):
        return from_dict(value, annotation)
    return value


def from_dict(data: Mapping[str, Any], expected_type: type[T]) -> T:
    """Reconstruct a frozen contract dataclass from a decoded JSON mapping."""
    if not isinstance(data, Mapping):
        raise TypeError("Contract JSON must decode to an object.")
    if not is_dataclass(expected_type):
        raise TypeError("expected_type must be a dataclass contract type.")
    hints = get_type_hints(expected_type)
    kwargs = {
        item.name: _convert(data[item.name], hints.get(item.name, item.type))
        for item in fields(expected_type)
        if item.name in data
    }
    constructor: Any = expected_type
    return cast(T, constructor(**kwargs))


def loads(payload: str | bytes, expected_type: type[T]) -> T:
    """Decode JSON text and reconstruct ``expected_type``."""
    decoded = json.loads(payload)
    return from_dict(decoded, expected_type)


# Explicit aliases make call sites self-documenting without adding dependencies.
serialize = dumps
deserialize = loads
to_dict = to_primitive
