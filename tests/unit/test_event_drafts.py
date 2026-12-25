"""Tests for immutable execution event drafts."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from icm_platform.domain.events import ExecutionEventDraft, ExecutionEventType
from icm_platform.domain.primitives import FrozenObject

EVENT_TIMESTAMP = datetime(2026, 12, 25, tzinfo=UTC)


def make_draft(**overrides: object) -> ExecutionEventDraft:
    """Create a valid event draft with optional overrides."""
    values: dict[str, object] = {
        "id": "event-1",
        "execution_id": "execution-1",
        "attempt_id": "attempt-1",
        "event_type": ExecutionEventType.OUTPUT,
        "timestamp": EVENT_TIMESTAMP,
        "payload": {"content": "Agent started working."},
    }
    values.update(overrides)
    return ExecutionEventDraft.model_validate(values)


def test_event_draft_preserves_identity_and_context() -> None:
    draft = make_draft()

    assert draft.id == "event-1"
    assert draft.execution_id == "execution-1"
    assert draft.attempt_id == "attempt-1"
    assert draft.event_type is ExecutionEventType.OUTPUT


def test_event_draft_does_not_require_sequence() -> None:
    draft = make_draft()

    assert not hasattr(draft, "sequence")


def test_event_draft_has_immutable_payload() -> None:
    draft = make_draft()

    assert isinstance(draft.payload, FrozenObject)

    with pytest.raises(TypeError):
        draft.payload["new_key"] = True  # type: ignore[index]


def test_event_draft_freezes_nested_payload() -> None:
    draft = make_draft(
        payload={
            "metadata": {"provider": "example"},
            "items": ["first", "second"],
        }
    )

    assert isinstance(draft.payload["metadata"], FrozenObject)
    assert draft.payload["items"] == ("first", "second")


def test_event_draft_freezes_original_payload() -> None:
    original = {"metadata": {"enabled": True}}

    draft = make_draft(payload=original)
    original["metadata"]["enabled"] = False

    metadata = draft.payload["metadata"]

    assert isinstance(metadata, FrozenObject)
    assert metadata["enabled"] is True


def test_event_draft_rejects_non_object_payload() -> None:
    with pytest.raises(ValidationError, match="JSON object"):
        make_draft(payload=["invalid"])


def test_event_draft_rejects_unsupported_payload_values() -> None:
    with pytest.raises(ValidationError):
        make_draft(payload={"invalid": object()})


def test_event_draft_is_frozen() -> None:
    draft = make_draft()

    with pytest.raises(ValidationError):
        draft.event_type = ExecutionEventType.TOOL_CALL  # type: ignore[misc]


def test_event_draft_correlation_id_defaults_to_none() -> None:
    draft = make_draft()

    assert draft.correlation_id is None


def test_event_draft_accepts_correlation_id() -> None:
    draft = make_draft(correlation_id="correlation-1")

    assert draft.correlation_id == "correlation-1"


def test_event_draft_rejects_empty_correlation_id() -> None:
    with pytest.raises(ValidationError):
        make_draft(correlation_id="   ")
