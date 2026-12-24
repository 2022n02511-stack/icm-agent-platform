"""Tests for runtime domain models."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from icm_platform.domain.primitives import (
    FrozenObject,
    RuntimeId,
    RuntimeRevisionId,
)
from icm_platform.domain.runtimes import (
    Runtime,
    RuntimeCapabilities,
    RuntimeRevision,
    RuntimeStatus,
)

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def make_runtime(**overrides: object) -> Runtime:
    data: dict[str, object] = {
        "id": RuntimeId("runtime-1"),
        "created_at": NOW,
    }
    data.update(overrides)
    return Runtime(**data)


def make_revision(**overrides: object) -> RuntimeRevision:
    data: dict[str, object] = {
        "id": RuntimeRevisionId("runtime-revision-1"),
        "runtime_id": RuntimeId("runtime-1"),
        "revision_number": 1,
        "adapter_name": "langgraph",
        "adapter_version": "1.0.0",
        "created_at": NOW,
    }
    data.update(overrides)
    return RuntimeRevision(**data)


def make_capabilities(**overrides: object) -> RuntimeCapabilities:
    data: dict[str, object] = {
        "runtime_id": RuntimeId("runtime-1"),
        "adapter_version": "1.0.0",
    }
    data.update(overrides)
    return RuntimeCapabilities(**data)


# Runtime tests


def test_runtime_identity_and_defaults() -> None:
    runtime = make_runtime()

    assert runtime.id == "runtime-1"
    assert runtime.status == RuntimeStatus.ACTIVE
    assert runtime.current_revision_id is None


def test_runtime_accepts_current_revision() -> None:
    runtime = make_runtime(current_revision_id=RuntimeRevisionId("revision-1"))

    assert runtime.current_revision_id == "revision-1"


def test_runtime_accepts_archived_status() -> None:
    runtime = make_runtime(status=RuntimeStatus.ARCHIVED)

    assert runtime.status == RuntimeStatus.ARCHIVED


def test_runtime_is_immutable() -> None:
    runtime = make_runtime()

    with pytest.raises(ValidationError):
        runtime.status = RuntimeStatus.ARCHIVED  # type: ignore[misc]


# Runtime revision tests


def test_runtime_revision_identity_and_configuration() -> None:
    revision = make_revision()

    assert revision.id == "runtime-revision-1"
    assert revision.runtime_id == "runtime-1"
    assert revision.revision_number == 1
    assert revision.adapter_name == "langgraph"
    assert revision.configuration == FrozenObject(())


def test_runtime_revision_deeply_freezes_configuration() -> None:
    configuration = {"options": {"temperature": 0.2}, "tags": ["agent"]}

    revision = make_revision(configuration=configuration)

    assert revision.configuration["options"]["temperature"] == 0.2
    assert revision.configuration["tags"] == ("agent",)

    configuration["options"]["temperature"] = 0.9
    configuration["tags"].append("changed")

    assert revision.configuration["options"]["temperature"] == 0.2
    assert revision.configuration["tags"] == ("agent",)


@pytest.mark.parametrize("configuration", [[], "invalid", 123])
def test_runtime_revision_rejects_non_object_configuration(
    configuration: object,
) -> None:
    with pytest.raises(ValidationError):
        make_revision(configuration=configuration)


def test_runtime_revision_rejects_unsupported_configuration_values() -> None:
    with pytest.raises(ValidationError):
        make_revision(configuration={"invalid": object()})


@pytest.mark.parametrize("revision_number", [0, -1])
def test_runtime_revision_requires_positive_revision_number(
    revision_number: int,
) -> None:
    with pytest.raises(ValidationError):
        make_revision(revision_number=revision_number)


@pytest.mark.parametrize(
    "field",
    ["adapter_name", "adapter_version"],
)
@pytest.mark.parametrize("value", ["", " ", "   "])
def test_runtime_revision_rejects_empty_required_strings(
    field: str,
    value: str,
) -> None:
    with pytest.raises(ValidationError):
        make_revision(**{field: value})


def test_runtime_revision_normalizes_required_strings() -> None:
    revision = make_revision(
        adapter_name="  langgraph  ",
        adapter_version="  1.0.0  ",
    )

    assert revision.adapter_name == "langgraph"
    assert revision.adapter_version == "1.0.0"


def test_runtime_revision_is_immutable() -> None:
    revision = make_revision()

    with pytest.raises(ValidationError):
        revision.adapter_name = "other"  # type: ignore[misc]


# Runtime capabilities tests


def test_runtime_capabilities_defaults() -> None:
    capabilities = make_capabilities()

    assert capabilities.runtime_id == "runtime-1"
    assert capabilities.adapter_version == "1.0.0"
    assert capabilities.runtime_version is None
    assert capabilities.streaming is False
    assert capabilities.cancellation is False
    assert capabilities.checkpointing is False
    assert capabilities.recovery is False
    assert capabilities.human_approval is False
    assert capabilities.supported_features == frozenset()


def test_runtime_capabilities_accept_all_supported_features() -> None:
    capabilities = make_capabilities(
        runtime_version="2.0.0",
        streaming=True,
        cancellation=True,
        checkpointing=True,
        recovery=True,
        human_approval=True,
        supported_features=frozenset({"tool-calling", "structured-output"}),
    )

    assert capabilities.runtime_version == "2.0.0"
    assert capabilities.streaming is True
    assert capabilities.cancellation is True
    assert capabilities.checkpointing is True
    assert capabilities.recovery is True
    assert capabilities.human_approval is True
    assert capabilities.supported_features == frozenset(
        {"tool-calling", "structured-output"}
    )


def test_runtime_capabilities_normalizes_versions_and_features() -> None:
    capabilities = make_capabilities(
        adapter_version="  1.0.0  ",
        runtime_version="  2.0.0  ",
        supported_features={" tool-calling ", "structured-output"},
    )

    assert capabilities.adapter_version == "1.0.0"
    assert capabilities.runtime_version == "2.0.0"
    assert capabilities.supported_features == frozenset(
        {"tool-calling", "structured-output"}
    )


@pytest.mark.parametrize("version", ["", " ", "   "])
def test_runtime_capabilities_rejects_empty_adapter_version(
    version: str,
) -> None:
    with pytest.raises(ValidationError):
        make_capabilities(adapter_version=version)


@pytest.mark.parametrize("version", ["", " ", "   "])
def test_runtime_capabilities_rejects_empty_runtime_version(
    version: str,
) -> None:
    with pytest.raises(ValidationError):
        make_capabilities(runtime_version=version)


def test_runtime_capabilities_rejects_empty_feature_names() -> None:
    with pytest.raises(ValidationError):
        make_capabilities(supported_features={"tool-calling", " "})


def test_runtime_capabilities_is_immutable() -> None:
    capabilities = make_capabilities()

    with pytest.raises(ValidationError):
        capabilities.streaming = True  # type: ignore[misc]
