"""Tests for runtime-independent adapter contract models."""

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from icm_platform.domain.events import ExecutionEventType
from icm_platform.domain.primitives import ExecutionId, RuntimeId
from icm_platform.domain.runtimes import RuntimeCapabilities
from icm_platform.domain.runtimes.contracts import (
    PreparedExecution,
    RuntimeEvent,
    RuntimeFailure,
)


def test_runtime_capabilities_are_immutable() -> None:
    capabilities = RuntimeCapabilities(
        runtime_id=RuntimeId("runtime-1"),
        adapter_version="1.0.0",
        streaming=True,
        supported_features=frozenset({"tool-calling"}),
    )

    with pytest.raises(ValidationError):
        capabilities.streaming = False  # type: ignore[misc]


def test_runtime_capabilities_normalize_versions() -> None:
    capabilities = RuntimeCapabilities(
        runtime_id=RuntimeId("runtime-1"),
        adapter_version=" 1.0.0 ",
        runtime_version=" 0.2.0 ",
    )

    assert capabilities.adapter_version == "1.0.0"
    assert capabilities.runtime_version == "0.2.0"


def test_runtime_capabilities_reject_empty_features() -> None:
    with pytest.raises(ValidationError, match="must not be empty"):
        RuntimeCapabilities(
            runtime_id=RuntimeId("runtime-1"),
            adapter_version="1.0.0",
            supported_features=frozenset({" "}),
        )


def test_runtime_capabilities_reject_blank_adapter_version() -> None:
    with pytest.raises(ValidationError, match="Version must not be empty"):
        RuntimeCapabilities(
            runtime_id=RuntimeId("runtime-1"),
            adapter_version=" ",
        )


def test_prepared_execution_preserves_opaque_handle() -> None:
    handle = object()
    prepared = PreparedExecution(
        execution_id=ExecutionId("execution-1"),
        runtime_id=RuntimeId("runtime-1"),
        handle=handle,
    )

    assert prepared.handle is handle
    assert prepared.execution_id == "execution-1"
    assert prepared.runtime_id == "runtime-1"


def test_prepared_execution_is_immutable() -> None:
    prepared = PreparedExecution(
        execution_id=ExecutionId("execution-1"),
        runtime_id=RuntimeId("runtime-1"),
        handle=object(),
    )

    with pytest.raises(FrozenInstanceError):
        prepared.handle = object()  # type: ignore[misc]


def test_runtime_event_freezes_payload() -> None:
    payload = {"message": "hello", "metadata": {"attempt": 1}}

    event = RuntimeEvent(
        event_type=ExecutionEventType.OUTPUT,
        timestamp=datetime.now(UTC),
        payload=payload,
    )

    payload["message"] = "changed"

    assert event.payload["message"] == "hello"
    assert event.payload["metadata"]["attempt"] == 1


def test_runtime_event_requires_json_object_payload() -> None:
    with pytest.raises(ValidationError, match="must be a JSON object"):
        RuntimeEvent(
            event_type=ExecutionEventType.OUTPUT,
            timestamp=datetime.now(UTC),
            payload=["not", "an", "object"],
        )


def test_runtime_failure_is_immutable_and_structured() -> None:
    failure = RuntimeFailure(
        code="execution_failed",
        message="The runtime could not complete the request.",
        retryable=True,
        details={"category": "provider_error"},
    )

    assert failure.code == "execution_failed"
    assert failure.retryable is True
    assert failure.details["category"] == "provider_error"

    with pytest.raises(ValidationError):
        failure.retryable = False  # type: ignore[misc]


def test_runtime_failure_rejects_blank_code() -> None:
    with pytest.raises(ValidationError):
        RuntimeFailure(
            code=" ",
            message="Failure",
        )
