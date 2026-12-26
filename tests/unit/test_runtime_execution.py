"""Tests for runtime execution lifecycle coordination."""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from typing import cast

import pytest

from icm_platform.application.runtime_adapter import (
    RuntimeAdapter,
    RuntimeInvocation,
)
from icm_platform.application.runtime_execution import (
    RuntimeCleanupError,
    RuntimeExecutionApplicationService,
    RuntimeValidationError,
)
from icm_platform.domain.runtimes import (
    PreparedExecution,
    RuntimeCapabilities,
    RuntimeEvent,
    RuntimeFailure,
    ValidationResult,
)


class FakeRuntimeAdapter:
    """Runtime adapter with observable lifecycle operations."""

    def __init__(
        self,
        *,
        validation: ValidationResult | None = None,
        prepare_error: Exception | None = None,
        execute_error: Exception | None = None,
        cleanup_error: Exception | None = None,
    ) -> None:
        self.validation = validation or ValidationResult(valid=True)
        self.prepare_error = prepare_error
        self.execute_error = execute_error
        self.cleanup_error = cleanup_error

        self.validate_calls = 0
        self.prepare_calls = 0
        self.execute_calls = 0
        self.cleanup_calls = 0

        self.prepared = cast(
            PreparedExecution,
            object(),
        )
        self.events = [
            cast(RuntimeEvent, object()),
            cast(RuntimeEvent, object()),
        ]

    async def capabilities(self) -> RuntimeCapabilities:
        raise NotImplementedError

    async def validate(
        self,
        invocation: RuntimeInvocation,
    ) -> ValidationResult:
        self.validate_calls += 1
        return self.validation

    async def prepare(
        self,
        invocation: RuntimeInvocation,
    ) -> PreparedExecution:
        self.prepare_calls += 1

        if self.prepare_error is not None:
            raise self.prepare_error

        return self.prepared

    async def execute(
        self,
        prepared: PreparedExecution,
    ) -> AsyncIterator[RuntimeEvent]:
        self.execute_calls += 1

        for event in self.events:
            yield event

        if self.execute_error is not None:
            raise self.execute_error

    async def cancel(self, prepared: PreparedExecution) -> None:
        raise NotImplementedError

    async def cleanup(self, prepared: PreparedExecution) -> None:
        self.cleanup_calls += 1

        if self.cleanup_error is not None:
            raise self.cleanup_error


def make_invocation() -> RuntimeInvocation:
    """Create an invocation without unrelated domain fixtures."""
    return cast(RuntimeInvocation, object())


async def collect_events(
    service: RuntimeExecutionApplicationService,
) -> list[RuntimeEvent]:
    return [event async for event in service.execute(make_invocation())]


def test_successful_execution_forwards_events_and_cleans_up() -> None:
    adapter = FakeRuntimeAdapter()
    service = RuntimeExecutionApplicationService(cast(RuntimeAdapter, adapter))

    events = asyncio.run(collect_events(service))

    assert events == adapter.events
    assert adapter.validate_calls == 1
    assert adapter.prepare_calls == 1
    assert adapter.execute_calls == 1
    assert adapter.cleanup_calls == 1


def test_validation_failure_does_not_prepare_or_cleanup() -> None:
    failure = RuntimeFailure(
        code="unsupported_model",
        message="The selected model is unsupported.",
    )
    adapter = FakeRuntimeAdapter(
        validation=ValidationResult(
            valid=False,
            failure=failure,
        )
    )
    service = RuntimeExecutionApplicationService(cast(RuntimeAdapter, adapter))

    async def run() -> None:
        with pytest.raises(RuntimeValidationError) as exc_info:
            await collect_events(service)

        assert exc_info.value.failure == failure

    asyncio.run(run())

    assert adapter.validate_calls == 1
    assert adapter.prepare_calls == 0
    assert adapter.execute_calls == 0
    assert adapter.cleanup_calls == 0


def test_prepare_failure_does_not_cleanup() -> None:
    adapter = FakeRuntimeAdapter(prepare_error=RuntimeError("Preparation failed."))
    service = RuntimeExecutionApplicationService(cast(RuntimeAdapter, adapter))

    with pytest.raises(RuntimeError, match="Preparation failed"):
        asyncio.run(collect_events(service))

    assert adapter.validate_calls == 1
    assert adapter.prepare_calls == 1
    assert adapter.execute_calls == 0
    assert adapter.cleanup_calls == 0


def test_execution_failure_still_cleans_up() -> None:
    adapter = FakeRuntimeAdapter(execute_error=RuntimeError("Execution failed."))
    service = RuntimeExecutionApplicationService(cast(RuntimeAdapter, adapter))

    with pytest.raises(RuntimeError, match="Execution failed"):
        asyncio.run(collect_events(service))

    assert adapter.cleanup_calls == 1


def test_cleanup_failure_propagates_after_successful_execution() -> None:
    adapter = FakeRuntimeAdapter(cleanup_error=RuntimeError("Cleanup failed."))
    service = RuntimeExecutionApplicationService(cast(RuntimeAdapter, adapter))

    with pytest.raises(RuntimeCleanupError) as exc_info:
        asyncio.run(collect_events(service))

    assert exc_info.value.exception_type == "RuntimeError"
    assert adapter.cleanup_calls == 1


def test_cleanup_failure_does_not_replace_execution_failure() -> None:
    adapter = FakeRuntimeAdapter(
        execute_error=RuntimeError("Execution failed."),
        cleanup_error=ValueError("Cleanup failed."),
    )
    service = RuntimeExecutionApplicationService(cast(RuntimeAdapter, adapter))

    with pytest.raises(RuntimeError, match="Execution failed") as exc_info:
        asyncio.run(collect_events(service))

    assert adapter.cleanup_calls == 1
    assert any(
        "Runtime cleanup also failed: ValueError" in note
        for note in getattr(exc_info.value, "__notes__", [])
    )


def test_closing_event_stream_early_still_cleans_up() -> None:
    adapter = FakeRuntimeAdapter()
    service = RuntimeExecutionApplicationService(cast(RuntimeAdapter, adapter))

    async def run() -> None:
        stream = cast(
            AsyncGenerator[RuntimeEvent, None],
            service.execute(make_invocation()),
        )

        first_event = await anext(stream)

        assert first_event is adapter.events[0]
        assert adapter.cleanup_calls == 0

        await stream.aclose()

    asyncio.run(run())

    assert adapter.validate_calls == 1
    assert adapter.prepare_calls == 1
    assert adapter.execute_calls == 1
    assert adapter.cleanup_calls == 1
