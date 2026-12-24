"""Tests for immutable execution event models."""

from collections import UserDict
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from icm_platform.domain.events import ExecutionEvent, ExecutionEventType
from icm_platform.domain.primitives import FrozenObject

EVENT_TIMESTAMP = datetime(2026, 12, 25, tzinfo=UTC)


def make_event(**overrides: object) -> ExecutionEvent:
    values: dict[str, object] = {
        "id": "event-1",
        "execution_id": "execution-1",
        "attempt_id": "attempt-1",
        "sequence": 1,
        "event_type": ExecutionEventType.OUTPUT,
        "timestamp": EVENT_TIMESTAMP,
        "payload": {"content": "Agent started working."},
    }
    values.update(overrides)
    return ExecutionEvent.model_validate(values)


def test_execution_event_preserves_identity_and_context() -> None:
    event = make_event()

    assert event.id == "event-1"
    assert event.execution_id == "execution-1"
    assert event.attempt_id == "attempt-1"
    assert event.sequence == 1
    assert event.event_type is ExecutionEventType.OUTPUT


def test_execution_event_has_immutable_payload() -> None:
    event = make_event()

    assert isinstance(event.payload, FrozenObject)

    with pytest.raises(TypeError):
        event.payload["new_key"] = True  # type: ignore[index]


def test_execution_event_freezes_nested_payload() -> None:
    event = make_event(
        payload={
            "metadata": {"provider": "example"},
            "items": ["first", "second"],
        }
    )

    assert isinstance(event.payload["metadata"], FrozenObject)
    assert isinstance(event.payload["items"], tuple)


def test_execution_event_freezes_original_payload() -> None:
    original = {"metadata": {"enabled": True}}

    event = make_event(payload=original)
    original["metadata"]["enabled"] = False

    metadata = event.payload["metadata"]

    assert isinstance(metadata, FrozenObject)
    assert metadata["enabled"] is True


def test_execution_event_rejects_non_object_payload() -> None:
    with pytest.raises(ValidationError, match="JSON object"):
        make_event(payload=["invalid"])


def test_execution_event_rejects_unsupported_payload_values() -> None:
    with pytest.raises(ValidationError):
        make_event(payload={"invalid": object()})


def test_execution_event_rejects_non_positive_sequence() -> None:
    with pytest.raises(ValidationError):
        make_event(sequence=0)


def test_execution_event_is_frozen() -> None:
    event = make_event()

    with pytest.raises(ValidationError):
        event.sequence = 2  # type: ignore[misc]


def test_execution_event_type_classifies_terminal_events() -> None:
    assert ExecutionEventType.ATTEMPT_SUCCEEDED.value == "attempt_succeeded"
    assert ExecutionEventType.ATTEMPT_FAILED.value == "attempt_failed"
    assert ExecutionEventType.ATTEMPT_CANCELLED.value == "attempt_cancelled"
    assert ExecutionEventType.ATTEMPT_INTERRUPTED.value == "attempt_interrupted"


def test_execution_event_accepts_non_dict_payload_mapping() -> None:
    event = make_event(payload=UserDict({"content": "Agent started working."}))

    assert event.payload["content"] == "Agent started working."
    assert isinstance(event.payload, FrozenObject)


def test_event_correlation_id_defaults_to_none() -> None:
    event = make_event()

    assert event.correlation_id is None


def test_event_accepts_correlation_id() -> None:
    event = make_event(correlation_id="correlation-1")

    assert event.correlation_id == "correlation-1"


def test_event_rejects_empty_correlation_id() -> None:
    with pytest.raises(ValidationError):
        make_event(correlation_id="   ")
