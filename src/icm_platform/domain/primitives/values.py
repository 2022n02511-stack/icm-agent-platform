"""Deeply immutable JSON-compatible domain values."""

import math
from collections.abc import Iterator, Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True, eq=False)
class FrozenObject(Mapping[str, object]):
    """An immutable JSON object."""

    _items: tuple[tuple[str, object], ...]

    def __post_init__(self) -> None:
        """Validate keys and recursively freeze all values."""
        frozen_items: list[tuple[str, object]] = []

        for key, value in self._items:
            if not isinstance(key, str):
                raise TypeError("JSON object keys must be strings.")

            frozen_items.append((key, freeze_json(value)))

        object.__setattr__(self, "_items", tuple(frozen_items))

    def __getitem__(self, key: str) -> object:
        for item_key, value in self._items:
            if item_key == key:
                return value

        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return (key for key, _ in self._items)

    def __len__(self) -> int:
        return len(self._items)

    def __eq__(self, other: object) -> bool:
        """Compare JSON objects without depending on key insertion order."""
        if not isinstance(other, Mapping):
            return NotImplemented

        if len(self) != len(other):
            return False

        return all(key in other and value == other[key] for key, value in self._items)


JSONValue = None | bool | int | float | str | tuple[object, ...] | FrozenObject


def freeze_json(value: object) -> JSONValue:
    """Recursively convert a JSON-compatible value into an immutable value."""

    if value is None or isinstance(value, (bool, str)):
        return value

    if isinstance(value, int):
        return value

    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("JSON numbers must be finite.")
        return value

    if isinstance(value, Mapping):
        items: list[tuple[str, object]] = []

        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("JSON object keys must be strings.")

            items.append((key, item))

        return FrozenObject(tuple(items))

    if isinstance(value, (list, tuple)):
        return tuple(freeze_json(item) for item in value)

    raise TypeError(f"Unsupported JSON value type: {type(value).__name__}")


def _thaw_value(value: object) -> object:
    """Recursively convert an immutable value into ordinary JSON values."""

    if isinstance(value, FrozenObject):
        return {key: _thaw_value(item) for key, item in value.items()}

    if isinstance(value, tuple):
        return [_thaw_value(item) for item in value]

    return value


def thaw_json(value: JSONValue) -> object:
    """Convert an immutable JSON value into ordinary JSON-compatible values."""
    return _thaw_value(value)
