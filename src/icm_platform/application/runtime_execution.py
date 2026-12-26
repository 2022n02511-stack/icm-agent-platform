"""Coordinate runtime validation, execution, and resource cleanup."""

from collections.abc import AsyncGenerator

from icm_platform.application.runtime_adapter import (
    RuntimeAdapter,
    RuntimeInvocation,
)
from icm_platform.domain.runtimes import RuntimeEvent, RuntimeFailure


class RuntimeValidationError(Exception):
    """Raised when a runtime rejects an execution invocation."""

    def __init__(self, failure: RuntimeFailure) -> None:
        self.failure = failure
        super().__init__(f"{failure.code}: {failure.message}")


class RuntimeExecutionApplicationService:
    """Manage the lifecycle of one runtime invocation."""

    def __init__(self, adapter: RuntimeAdapter) -> None:
        self._adapter = adapter

    async def execute(
        self,
        invocation: RuntimeInvocation,
    ) -> AsyncGenerator[RuntimeEvent, None]:
        """Validate, prepare, execute, and always clean up the runtime."""
        validation = await self._adapter.validate(invocation)

        if not validation.valid:
            if validation.failure is None:
                raise RuntimeError("Runtime returned an invalid validation result.")
            raise RuntimeValidationError(validation.failure)

        prepared = await self._adapter.prepare(invocation)

        try:
            async for event in self._adapter.execute(prepared):
                yield event
        except BaseException as execution_error:
            try:
                await self._adapter.cleanup(prepared)
            except BaseException as cleanup_error:
                execution_error.add_note(
                    f"Runtime cleanup also failed: {type(cleanup_error).__name__}"
                )
            raise
        else:
            try:
                await self._adapter.cleanup(prepared)
            except Exception as exc:
                raise RuntimeCleanupError(type(exc).__name__) from exc


class RuntimeCleanupError(Exception):
    """Raised when runtime cleanup fails after execution completes."""

    def __init__(self, exception_type: str) -> None:
        self.exception_type = exception_type
        super().__init__("Runtime cleanup failed.")
