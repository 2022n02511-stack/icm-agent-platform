"""Tests for immutable artifact domain models."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from icm_platform.domain.artifacts import Artifact
from icm_platform.domain.primitives import FrozenObject

ARTIFACT_TIMESTAMP = datetime(2026, 12, 25, tzinfo=UTC)
VALID_DIGEST = "a" * 64


def make_artifact(**overrides: object) -> Artifact:
    values: dict[str, object] = {
        "id": "artifact-1",
        "execution_id": "execution-1",
        "attempt_id": "attempt-1",
        "name": "report.json",
        "media_type": "application/json",
        "content_digest": VALID_DIGEST,
        "size_bytes": 128,
        "storage_ref": "storage://artifacts/artifact-1",
        "created_at": ARTIFACT_TIMESTAMP,
    }
    values.update(overrides)
    return Artifact.model_validate(values)


def test_artifact_preserves_identity_and_provenance() -> None:
    artifact = make_artifact()

    assert artifact.id == "artifact-1"
    assert artifact.execution_id == "execution-1"
    assert artifact.attempt_id == "attempt-1"
    assert artifact.name == "report.json"


def test_artifact_has_empty_metadata_by_default() -> None:
    artifact = make_artifact()

    assert isinstance(artifact.metadata, FrozenObject)
    assert len(artifact.metadata) == 0


def test_artifact_freezes_metadata() -> None:
    artifact = make_artifact(
        metadata={
            "provider": "example",
            "tags": ["report", "json"],
            "details": {"version": 1},
        }
    )

    assert isinstance(artifact.metadata, FrozenObject)
    assert isinstance(artifact.metadata["tags"], tuple)
    assert isinstance(artifact.metadata["details"], FrozenObject)


def test_artifact_freezes_original_metadata() -> None:
    original = {"details": {"enabled": True}}

    artifact = make_artifact(metadata=original)
    original["details"]["enabled"] = False

    details = artifact.metadata["details"]

    assert isinstance(details, FrozenObject)
    assert details["enabled"] is True


def test_artifact_rejects_non_object_metadata() -> None:
    with pytest.raises(ValidationError, match="JSON object"):
        make_artifact(metadata=["invalid"])


def test_artifact_rejects_unsupported_metadata_values() -> None:
    with pytest.raises(ValidationError):
        make_artifact(metadata={"invalid": object()})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", ""),
        ("name", "   "),
        ("media_type", ""),
        ("media_type", "   "),
        ("storage_ref", ""),
        ("storage_ref", "   "),
    ],
)
def test_artifact_rejects_empty_required_strings(
    field: str,
    value: str,
) -> None:
    with pytest.raises(ValidationError):
        make_artifact(**{field: value})


def test_artifact_normalizes_required_strings() -> None:
    artifact = make_artifact(
        name="  report.json  ",
        media_type="  APPLICATION/JSON  ",
        storage_ref="  storage://artifacts/1  ",
    )

    assert artifact.name == "report.json"
    assert artifact.media_type == "application/json"
    assert artifact.storage_ref == "storage://artifacts/1"


@pytest.mark.parametrize(
    "digest",
    [
        "",
        "a" * 63,
        "a" * 65,
        "g" * 64,
        "A" * 64,
        "z" * 64,
    ],
)
def test_artifact_rejects_invalid_content_digest(digest: str) -> None:
    with pytest.raises(ValidationError):
        make_artifact(content_digest=digest)


def test_artifact_accepts_valid_sha256_digest() -> None:
    artifact = make_artifact(content_digest=VALID_DIGEST)

    assert artifact.content_digest == VALID_DIGEST


@pytest.mark.parametrize("size", [-1, -100])
def test_artifact_rejects_negative_size(size: int) -> None:
    with pytest.raises(ValidationError):
        make_artifact(size_bytes=size)


def test_artifact_accepts_zero_byte_content() -> None:
    artifact = make_artifact(size_bytes=0)

    assert artifact.size_bytes == 0


def test_artifact_accepts_superseded_artifact_reference() -> None:
    artifact = make_artifact(
        supersedes_artifact_id="artifact-previous",
    )

    assert artifact.supersedes_artifact_id == "artifact-previous"


def test_artifact_superseded_reference_defaults_to_none() -> None:
    artifact = make_artifact()

    assert artifact.supersedes_artifact_id is None


def test_artifact_is_frozen() -> None:
    artifact = make_artifact()

    with pytest.raises(ValidationError):
        artifact.name = "changed.json"  # type: ignore[misc]


def test_artifact_normalizes_timestamp_to_utc() -> None:
    from datetime import timedelta, timezone

    timestamp = datetime(
        2026,
        12,
        25,
        5,
        tzinfo=timezone(timedelta(hours=5)),
    )

    artifact = make_artifact(created_at=timestamp)

    assert artifact.created_at == ARTIFACT_TIMESTAMP
    assert artifact.created_at.tzinfo is UTC
