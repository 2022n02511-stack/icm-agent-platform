"""Tests for checkpoint domain models."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from icm_platform.domain.checkpoints import Checkpoint
from icm_platform.domain.primitives import (
    CheckpointId,
    ExecutionAttemptId,
    ExecutionId,
    FrozenObject,
    RuntimeId,
)

VALID_DIGEST = "a" * 64
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def make_checkpoint(**overrides: object) -> Checkpoint:
    """Create a valid checkpoint with optional overrides."""
    data: dict[str, object] = {
        "id": CheckpointId("checkpoint-1"),
        "execution_id": ExecutionId("execution-1"),
        "attempt_id": ExecutionAttemptId("attempt-1"),
        "runtime_id": RuntimeId("runtime-1"),
        "created_at": NOW,
        "storage_ref": "checkpoint://storage/1",
        "content_digest": VALID_DIGEST,
    }
    data.update(overrides)
    return Checkpoint(**data)


def test_checkpoint_preserves_identity_and_provenance() -> None:
    checkpoint = make_checkpoint()

    assert checkpoint.id == "checkpoint-1"
    assert checkpoint.execution_id == "execution-1"
    assert checkpoint.attempt_id == "attempt-1"
    assert checkpoint.runtime_id == "runtime-1"


def test_checkpoint_defaults_to_empty_metadata() -> None:
    checkpoint = make_checkpoint()

    assert checkpoint.metadata == FrozenObject(())


def test_checkpoint_deeply_freezes_metadata() -> None:
    metadata = {"runtime": {"state": "paused"}, "tags": ["recovery"]}

    checkpoint = make_checkpoint(metadata=metadata)

    assert checkpoint.metadata["runtime"]["state"] == "paused"
    assert checkpoint.metadata["tags"] == ("recovery",)

    metadata["runtime"]["state"] = "changed"
    metadata["tags"].append("modified")

    assert checkpoint.metadata["runtime"]["state"] == "paused"
    assert checkpoint.metadata["tags"] == ("recovery",)


@pytest.mark.parametrize(
    "metadata",
    [
        [],
        "invalid",
        123,
    ],
)
def test_checkpoint_rejects_non_object_metadata(metadata: object) -> None:
    with pytest.raises(ValidationError):
        make_checkpoint(metadata=metadata)


def test_checkpoint_rejects_unsupported_metadata_values() -> None:
    with pytest.raises(ValidationError):
        make_checkpoint(metadata={"invalid": object()})


@pytest.mark.parametrize("storage_ref", ["", " ", "   "])
def test_checkpoint_rejects_empty_storage_ref(storage_ref: str) -> None:
    with pytest.raises(ValidationError):
        make_checkpoint(storage_ref=storage_ref)


def test_checkpoint_normalizes_storage_ref() -> None:
    checkpoint = make_checkpoint(storage_ref="  checkpoint://storage/1  ")

    assert checkpoint.storage_ref == "checkpoint://storage/1"


@pytest.mark.parametrize(
    "digest",
    [
        "",
        "a" * 63,
        "a" * 65,
        "A" * 64,
        "g" * 64,
    ],
)
def test_checkpoint_rejects_invalid_digest(digest: str) -> None:
    with pytest.raises(ValidationError):
        make_checkpoint(content_digest=digest)


def test_checkpoint_accepts_valid_digest() -> None:
    checkpoint = make_checkpoint()

    assert checkpoint.content_digest == VALID_DIGEST


def test_checkpoint_is_immutable() -> None:
    checkpoint = make_checkpoint()

    with pytest.raises(ValidationError):
        checkpoint.storage_ref = "changed"  # type: ignore[misc]


def test_checkpoint_normalizes_timestamp_to_utc() -> None:
    local_time = NOW.astimezone(UTC) + timedelta(hours=5)

    checkpoint = make_checkpoint(created_at=local_time)

    assert checkpoint.created_at.utcoffset() == timedelta(0)
