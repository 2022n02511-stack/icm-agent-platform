"""LangGraph implementation of the runtime adapter contract."""

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from importlib.metadata import version
from typing import cast

from icm_platform.application.runtime_adapter import RuntimeInvocation
from icm_platform.domain.events import ExecutionEventType
from icm_platform.domain.primitives import (
    FrozenObject,
    RuntimeId,
    freeze_json,
    thaw_json,
    utc_now,
)
from icm_platform.domain.runtimes import (
    PreparedExecution,
    RuntimeCapabilities,
    RuntimeEvent,
    RuntimeFailure,
    ValidationResult,
)
from icm_platform.infrastructure.runtimes.langgraph.graph_factory import (
    LangGraphFactory,
    LangGraphRunnable,
)

ADAPTER_VERSION = "0.1.0"


@dataclass(slots=True)
class _LangGraphHandle:
    """Private state owned by the LangGraph adapter."""

    graph: LangGraphRunnable
    invocation: RuntimeInvocation


class LangGraphRuntimeAdapter:
    """Execute compiled LangGraph workflows through the platform contract."""

    def __init__(
        self,
        runtime_id: RuntimeId,
        graph_factory: LangGraphFactory,
    ) -> None:
        self._runtime_id = runtime_id
        self._graph_factory = graph_factory

    async def capabilities(self) -> RuntimeCapabilities:
        """Describe the capabilities currently implemented by this adapter."""
        return RuntimeCapabilities(
            runtime_id=self._runtime_id,
            adapter_version=ADAPTER_VERSION,
            runtime_version=version("langgraph"),
            streaming=True,
            cancellation=False,
            checkpointing=False,
            recovery=False,
            human_approval=False,
            supported_features=frozenset({"streaming", "async_execution"}),
        )

    async def validate(
        self,
        invocation: RuntimeInvocation,
    ) -> ValidationResult:
        """Validate the invocation before constructing a graph."""
        if invocation.resolved_context.runtime.id != self._runtime_id:
            return ValidationResult(
                valid=False,
                failure=RuntimeFailure(
                    code="runtime_mismatch",
                    message="Invocation targets a different runtime.",
                ),
            )

        return ValidationResult(valid=True)

    async def prepare(
        self,
        invocation: RuntimeInvocation,
    ) -> PreparedExecution:
        """Construct a graph and return an opaque prepared handle."""
        validation = await self.validate(invocation)

        if not validation.valid:
            failure = validation.failure
            if failure is None:
                raise RuntimeError("Invalid validation result: failure is missing.")

            raise ValueError(failure.message)

        graph = self._graph_factory.build(invocation)

        try:
            return PreparedExecution(
                execution_id=invocation.execution_id,
                runtime_id=self._runtime_id,
                handle=_LangGraphHandle(
                    graph=graph,
                    invocation=invocation,
                ),
            )
        except BaseException as preparation_error:
            try:
                await graph.aclose()
            except BaseException as cleanup_error:
                preparation_error.add_note(
                    "Graph cleanup after preparation failure also failed: "
                    f"{type(cleanup_error).__name__}"
                )
            raise

    def execute(
        self,
        prepared: PreparedExecution,
    ) -> AsyncIterator[RuntimeEvent]:
        """Stream normalized events from the compiled LangGraph workflow."""
        return self._execute(prepared)

    async def _execute(
        self,
        prepared: PreparedExecution,
    ) -> AsyncIterator[RuntimeEvent]:
        if prepared.runtime_id != self._runtime_id:
            yield self._failure_event(
                "runtime_mismatch",
                "Prepared execution belongs to a different runtime.",
            )
            return

        if not isinstance(prepared.handle, _LangGraphHandle):
            yield self._failure_event(
                "invalid_prepared_execution",
                "Prepared execution handle is invalid.",
            )
            return

        handle = prepared.handle
        graph_input = cast(
            Mapping[str, object],
            thaw_json(handle.invocation.input),
        )

        try:
            async for chunk in handle.graph.astream(
                graph_input,
                stream_mode="updates",
                version="v2",
            ):
                yield self._output_event(chunk)

            yield RuntimeEvent(
                event_type=ExecutionEventType.ATTEMPT_SUCCEEDED,
                timestamp=utc_now(),
                payload=FrozenObject(()),
            )

        except Exception as exc:
            yield self._failure_event(
                "langgraph_execution_failed",
                "LangGraph execution failed.",
                details={"exception_type": type(exc).__name__},
            )

    async def cancel(self, prepared: PreparedExecution) -> None:
        """Cancellation is not implemented in this adapter version."""
        raise NotImplementedError("LangGraph cancellation is not supported yet.")

    async def cleanup(self, prepared: PreparedExecution) -> None:
        """Release resources owned by the prepared workflow."""
        if not isinstance(prepared.handle, _LangGraphHandle):
            return

        await prepared.handle.graph.aclose()

    @staticmethod
    def _output_event(chunk: Mapping[str, object]) -> RuntimeEvent:
        """Convert a LangGraph v2 stream chunk into a platform event."""
        payload = freeze_json(
            {
                "namespace": chunk.get("ns", ()),
                "data": chunk.get("data", {}),
            }
        )

        if not isinstance(payload, FrozenObject):
            raise TypeError("Runtime event payload must be a JSON object.")

        return RuntimeEvent(
            event_type=ExecutionEventType.OUTPUT,
            timestamp=utc_now(),
            payload=payload,
        )

    @staticmethod
    def _failure_event(
        code: str,
        message: str,
        *,
        details: Mapping[str, object] | None = None,
    ) -> RuntimeEvent:
        """Create a sanitized terminal failure event."""
        payload = freeze_json(
            {
                "code": code,
                "message": message,
                "retryable": False,
                "details": details or {},
            }
        )

        if not isinstance(payload, FrozenObject):
            raise TypeError("Runtime failure payload must be a JSON object.")

        return RuntimeEvent(
            event_type=ExecutionEventType.ATTEMPT_FAILED,
            timestamp=utc_now(),
            payload=payload,
        )
