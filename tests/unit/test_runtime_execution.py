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


def test_cancellation_during_execution_still_cleans_up() -> None:
    async def run() -> None:
        class BlockingRuntimeAdapter(FakeRuntimeAdapter):
            def __init__(self) -> None:
                super().__init__()
                self.execution_started = asyncio.Event()
                self.execution_cancelled = asyncio.Event()

            async def execute(
                self,
                prepared: PreparedExecution,
            ) -> AsyncIterator[RuntimeEvent]:
                self.execute_calls += 1
                self.execution_started.set()

                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    self.execution_cancelled.set()
                    raise

                yield self.events[0]

        adapter = BlockingRuntimeAdapter()
        service = RuntimeExecutionApplicationService(cast(RuntimeAdapter, adapter))

        async def consume() -> None:
            async for _ in service.execute(make_invocation()):
                pass

        execution_task = asyncio.create_task(consume())

        await adapter.execution_started.wait()
        execution_task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await execution_task

        assert adapter.execution_cancelled.is_set()
        assert adapter.validate_calls == 1
        assert adapter.prepare_calls == 1
        assert adapter.execute_calls == 1
        assert adapter.cleanup_calls == 1

    asyncio.run(run())


def test_cleanup_failure_does_not_replace_execution_cancellation() -> None:
    async def run() -> None:
        class BlockingRuntimeAdapter(FakeRuntimeAdapter):
            def __init__(self) -> None:
                super().__init__(cleanup_error=RuntimeError("Cleanup failed."))
                self.execution_started = asyncio.Event()

            async def execute(
                self,
                prepared: PreparedExecution,
            ) -> AsyncIterator[RuntimeEvent]:
                self.execute_calls += 1
                self.execution_started.set()
                await asyncio.Event().wait()
                yield self.events[0]

        adapter = BlockingRuntimeAdapter()
        service = RuntimeExecutionApplicationService(cast(RuntimeAdapter, adapter))

        async def consume() -> None:
            async for _ in service.execute(make_invocation()):
                pass

        execution_task = asyncio.create_task(consume())
        await adapter.execution_started.wait()
        execution_task.cancel()

        with pytest.raises(asyncio.CancelledError) as exc_info:
            await execution_task

        assert adapter.cleanup_calls == 1
        assert any(
            "Runtime cleanup also failed: RuntimeError" in note
            for note in getattr(exc_info.value, "__notes__", [])
        )

    asyncio.run(run())


def test_cancellation_during_cleanup_propagates() -> None:
    async def run() -> None:
        class BlockingCleanupAdapter(FakeRuntimeAdapter):
            def __init__(self) -> None:
                super().__init__()
                self.cleanup_started = asyncio.Event()
                self.cleanup_cancelled = asyncio.Event()

            async def cleanup(self, prepared: PreparedExecution) -> None:
                self.cleanup_calls += 1
                self.cleanup_started.set()

                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    self.cleanup_cancelled.set()
                    raise

        adapter = BlockingCleanupAdapter()
        service = RuntimeExecutionApplicationService(cast(RuntimeAdapter, adapter))

        execution_task = asyncio.create_task(collect_events(service))

        await adapter.cleanup_started.wait()
        execution_task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await execution_task

        assert adapter.cleanup_cancelled.is_set()
        assert adapter.cleanup_calls == 1
        assert adapter.execute_calls == 1

    asyncio.run(run())


def test_cancellation_closes_runtime_event_stream() -> None:
    async def run() -> None:
        class BlockingStreamAdapter(FakeRuntimeAdapter):
            def __init__(self) -> None:
                super().__init__()
                self.execution_started = asyncio.Event()
                self.stream_closed = asyncio.Event()

            async def execute(
                self,
                prepared: PreparedExecution,
            ) -> AsyncIterator[RuntimeEvent]:
                self.execute_calls += 1
                try:
                    self.execution_started.set()
                    await asyncio.Event().wait()
                    yield self.events[0]
                finally:
                    self.stream_closed.set()

        adapter = BlockingStreamAdapter()
        service = RuntimeExecutionApplicationService(cast(RuntimeAdapter, adapter))

        async def consume() -> None:
            async for _ in service.execute(make_invocation()):
                pass

        execution_task = asyncio.create_task(consume())
        await adapter.execution_started.wait()
        execution_task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await execution_task

        assert adapter.stream_closed.is_set()
        assert adapter.cleanup_calls == 1

    asyncio.run(run())


def test_validation_exception_does_not_prepare_or_cleanup() -> None:
    original_error = RuntimeError("Validation failed.")

    class FailingValidationAdapter(FakeRuntimeAdapter):
        async def validate(
            self,
            invocation: RuntimeInvocation,
        ) -> ValidationResult:
            self.validate_calls += 1
            raise original_error

    adapter = FailingValidationAdapter()
    service = RuntimeExecutionApplicationService(cast(RuntimeAdapter, adapter))

    with pytest.raises(RuntimeError, match="Validation failed") as exc_info:
        asyncio.run(collect_events(service))

    assert exc_info.value is original_error
    assert adapter.validate_calls == 1
    assert adapter.prepare_calls == 0
    assert adapter.execute_calls == 0
    assert adapter.cleanup_calls == 0


def test_cancellation_during_preparation_does_not_cleanup() -> None:
    async def run() -> None:
        class BlockingPreparationAdapter(FakeRuntimeAdapter):
            def __init__(self) -> None:
                super().__init__()
                self.prepare_started = asyncio.Event()
                self.prepare_cancelled = asyncio.Event()

            async def prepare(
                self,
                invocation: RuntimeInvocation,
            ) -> PreparedExecution:
                self.prepare_calls += 1
                self.prepare_started.set()

                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    self.prepare_cancelled.set()
                    raise

        adapter = BlockingPreparationAdapter()
        service = RuntimeExecutionApplicationService(cast(RuntimeAdapter, adapter))

        execution_task = asyncio.create_task(collect_events(service))
        await adapter.prepare_started.wait()
        execution_task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await execution_task

        assert adapter.prepare_cancelled.is_set()
        assert adapter.validate_calls == 1
        assert adapter.prepare_calls == 1
        assert adapter.execute_calls == 0
        assert adapter.cleanup_calls == 0

    asyncio.run(run())


def test_execution_failure_before_first_event_still_cleans_up() -> None:
    original_error = RuntimeError("Execution failed before first event.")

    class FailingExecutionAdapter(FakeRuntimeAdapter):
        async def execute(
            self,
            prepared: PreparedExecution,
        ) -> AsyncIterator[RuntimeEvent]:
            self.execute_calls += 1
            raise original_error
            yield cast(RuntimeEvent, object())

    adapter = FailingExecutionAdapter()
    service = RuntimeExecutionApplicationService(cast(RuntimeAdapter, adapter))

    with pytest.raises(
        RuntimeError,
        match="Execution failed before first event",
    ) as exc_info:
        asyncio.run(collect_events(service))

    assert exc_info.value is original_error
    assert adapter.prepare_calls == 1
    assert adapter.execute_calls == 1
    assert adapter.cleanup_calls == 1
