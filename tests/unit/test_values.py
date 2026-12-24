"""Tests for deeply immutable JSON-compatible values."""

import pytest

from icm_platform.domain.primitives.values import (
    FrozenObject,
    freeze_json,
    thaw_json,
)


def test_freeze_json_converts_nested_objects_and_arrays() -> None:
    value = {
        "name": "agent",
        "enabled": True,
        "settings": {
            "temperature": 0.5,
            "tags": ["python", "agents"],
        },
    }

    frozen = freeze_json(value)

    assert isinstance(frozen, FrozenObject)
    assert isinstance(frozen["settings"], FrozenObject)
    assert frozen["settings"]["tags"] == ("python", "agents")


def test_freeze_json_prevents_nested_mutation() -> None:
    frozen = freeze_json({"settings": {"enabled": True}})

    assert isinstance(frozen, FrozenObject)
    settings = frozen["settings"]

    assert isinstance(settings, FrozenObject)

    with pytest.raises(TypeError):
        settings["enabled"] = False  # type: ignore[index]


def test_freeze_json_converts_arrays_to_tuples() -> None:
    frozen = freeze_json([1, {"values": [2, 3]}])

    assert isinstance(frozen, tuple)
    assert frozen[0] == 1
    assert isinstance(frozen[1], FrozenObject)


def test_freeze_json_rejects_non_string_object_keys() -> None:
    with pytest.raises(TypeError, match="keys must be strings"):
        freeze_json({1: "invalid"})


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_freeze_json_rejects_non_finite_floats(value: float) -> None:
    with pytest.raises(ValueError, match="must be finite"):
        freeze_json(value)


def test_freeze_json_rejects_unsupported_types() -> None:
    with pytest.raises(TypeError, match="Unsupported JSON value type"):
        freeze_json(object())


def test_thaw_json_restores_json_compatible_structure() -> None:
    original = {
        "name": "agent",
        "settings": {
            "enabled": True,
            "tags": ["python", "agents"],
        },
    }

    restored = thaw_json(freeze_json(original))

    assert restored == original
    assert isinstance(restored, dict)
    assert isinstance(restored["settings"], dict)


def test_freeze_json_does_not_share_mutable_input_containers() -> None:
    original = {"items": [1, 2]}
    frozen = freeze_json(original)

    original["items"].append(3)

    assert frozen["items"] == (1, 2)
