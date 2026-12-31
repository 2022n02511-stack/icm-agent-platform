"""Tests for encrypted tool invocation snapshot metadata."""

import pytest
from pydantic import ValidationError

from icm_platform.domain.tools import ToolInvocationSnapshot


def build_snapshot(**overrides: object) -> ToolInvocationSnapshot:
    values: dict[str, object] = {
        "invocation_id": "invocation-1",
        "execution_id": "execution-1",
        "attempt_id": "attempt-1",
        "storage_ref": "sha256:abc123",
        "encryption_key_ref": "env://ICM_SNAPSHOT_KEY",
        "format_version": 1,
        "created_at": "2026-12-30T00:00:00+00:00",
    }
    values.update(overrides)
    return ToolInvocationSnapshot.model_validate(values)


def test_snapshot_metadata_is_immutable() -> None:
    snapshot = build_snapshot()

    with pytest.raises(ValidationError):
        snapshot.format_version = 2  # type: ignore[misc]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("storage_ref", ""),
        ("encryption_key_ref", ""),
        ("format_version", 0),
        ("format_version", -1),
        ("created_at", ""),
    ],
)
def test_snapshot_rejects_invalid_metadata(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        build_snapshot(**{field: value})


def test_snapshot_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        build_snapshot(unexpected="value")
