"""Coordinate end-to-end execution preparation and runtime orchestration."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from icm_platform.application.execution_lifecycle import (
    ExecutionLifecycleApplicationService,
)
from icm_platform.application.execution_preparation import (
    ExecutionPreparationApplicationService,
)
from icm_platform.application.execution_workspace_preparation import (
    ExecutionWorkspacePreparationApplicationService,
)
from icm_platform.application.runtime_adapter import RuntimeInvocation
from icm_platform.application.runtime_execution import (
    RuntimeCleanupError,
    RuntimeExecutionApplicationService,
)
from icm_platform.application.tool_invocation import ToolInvokerFactory
from icm_platform.domain.events import ExecutionEventType
from icm_platform.domain.executions import (
    AttemptStatus,
    Execution,
    ExecutionAttempt,
    ExecutionRequest,
)
from icm_platform.domain.primitives import (
    EventId,
    ExecutionAttemptId,
    ExecutionId,
    FrozenObject,
    PrincipalId,
    ValidatedIdentifier,
    freeze_json,
    utc_now,
)


class ExecutionWorkspaceDestinationProvider(Protocol):
    """Allocate a unique destination for an execution attempt."""

    def destination_for(
        self,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
    ) -> Path: ...


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    """Final execution state and any non-fatal cleanup diagnostic."""

    execution: Execution
    attempt: ExecutionAttempt
    cleanup_exception_type: str | None = None


class ExecutionOrchestrationApplicationService:
    """Coordinate preparation, lifecycle, runtime, and event handling."""

    def __init__(
        self,
        *,
        execution_preparation: ExecutionPreparationApplicationService,
        workspace_preparation: ExecutionWorkspacePreparationApplicationService,
        lifecycle: ExecutionLifecycleApplicationService,
        runtime_execution: RuntimeExecutionApplicationService,
        workspace_destinations: ExecutionWorkspaceDestinationProvider,
        execution_id_factory: Callable[[], ExecutionId] = lambda: ExecutionId(
            str(uuid4())
        ),
        attempt_id_factory: Callable[[], ExecutionAttemptId] = lambda: (
            ExecutionAttemptId(str(uuid4()))
        ),
        event_id_factory: Callable[[], EventId] = lambda: EventId(str(uuid4())),
        tool_invoker_factory: ToolInvokerFactory,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._execution_preparation = execution_preparation
        self._workspace_preparation = workspace_preparation
        self._lifecycle = lifecycle
        self._runtime_execution = runtime_execution
        self._workspace_destinations = workspace_destinations
        self._execution_id_factory = execution_id_factory
        self._attempt_id_factory = attempt_id_factory
        self._event_id_factory = event_id_factory
        self._tool_invoker_factory = tool_invoker_factory
        self._clock = clock

    async def execute(
        self,
        request: ExecutionRequest,
        initiated_by_principal_id: ValidatedIdentifier[PrincipalId],
    ) -> ExecutionResult:
        """Prepare and execute one attempt, persisting its complete lifecycle."""
        resolved_context = self._execution_preparation.prepare(request)

        execution_id = self._execution_id_factory()
        attempt_id = self._attempt_id_factory()

        workspace = self._workspace_preparation.prepare(
            resolved_context,
            stage_path=request.stage_path,
            destination=self._workspace_destinations.destination_for(
                execution_id,
                attempt_id,
            ),
        )

        try:
            self._lifecycle.create_and_start(
                execution_id,
                initiated_by_principal_id,
                request,
                attempt_id,
                self._event_id_factory(),
                self._clock(),
                self._clock(),
            )
        except BaseException as startup_error:
            try:
                self._workspace_preparation.cleanup(workspace)
            except Exception as cleanup_error:
                startup_error.add_note(
                    "Workspace cleanup also failed: "
                    f"{type(cleanup_error).__name__}: {cleanup_error}"
                )
            raise

        tool_invoker = self._tool_invoker_factory.create(
            execution_id=execution_id,
            attempt_id=attempt_id,
            agent_revision=resolved_context.agent_revision,
        )

        invocation = RuntimeInvocation(
            execution_id=execution_id,
            resolved_context=resolved_context,
            workspace=workspace,
            input=request.input,
            policy=request.policy,
            tool_invoker=tool_invoker,
        )

        return await self._run_attempt(
            execution_id=execution_id,
            attempt_id=attempt_id,
            invocation=invocation,
        )

    async def recover(
        self,
        execution_id: ExecutionId,
        interrupted_attempt_id: ExecutionAttemptId,
    ) -> ExecutionResult:
        """Recover an interrupted execution as a new linked execution."""
        execution = self._lifecycle.get_execution(execution_id)
        request = execution.request

        new_execution_id = self._execution_id_factory()
        new_attempt_id = self._attempt_id_factory()
        recovery_created_at = self._clock()

        self._lifecycle.validate_recovery(
            execution_id,
            interrupted_attempt_id,
            new_execution_id,
            new_attempt_id,
            recovery_created_at,
        )

        resolved_context = self._execution_preparation.prepare(request)

        workspace = self._workspace_preparation.prepare(
            resolved_context,
            stage_path=request.stage_path,
            destination=self._workspace_destinations.destination_for(
                new_execution_id,
                new_attempt_id,
            ),
        )

        started_at = self._clock()

        try:
            self._lifecycle.recover_and_start(
                execution_id,
                interrupted_attempt_id,
                new_execution_id,
                new_attempt_id,
                self._event_id_factory(),
                recovery_created_at,
                started_at,
            )
        except BaseException as startup_error:
            try:
                self._workspace_preparation.cleanup(workspace)
            except Exception as cleanup_error:
                startup_error.add_note(
                    "Workspace cleanup also failed: "
                    f"{type(cleanup_error).__name__}: {cleanup_error}"
                )
            raise

        tool_invoker = self._tool_invoker_factory.create(
            execution_id=new_execution_id,
            attempt_id=new_attempt_id,
            agent_revision=resolved_context.agent_revision,
        )

        invocation = RuntimeInvocation(
            execution_id=new_execution_id,
            resolved_context=resolved_context,
            workspace=workspace,
            input=request.input,
            policy=request.policy,
            tool_invoker=tool_invoker,
        )

        return await self._run_attempt(
            execution_id=new_execution_id,
            attempt_id=new_attempt_id,
            invocation=invocation,
        )

    async def _run_attempt(
        self,
        *,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
        invocation: RuntimeInvocation,
    ) -> ExecutionResult:
        """Run and finalize one prepared execution attempt."""
        terminal_event = None
        stream_error: Exception | None = None
        persistence_error: Exception | None = None
        cancelled = False
        contract_violation = False
        cleanup_exception_type = None
        close_cancelled = False

        runtime_stream = self._runtime_execution.execute(invocation)

        try:
            while True:
                try:
                    runtime_event = await anext(runtime_stream)
                except StopAsyncIteration:
                    break
                except RuntimeCleanupError as exc:
                    cleanup_exception_type = exc.exception_type
                    break
                except asyncio.CancelledError:
                    cancelled = True
                    break
                except Exception as exc:
                    stream_error = exc
                    break

                if terminal_event is not None:
                    contract_violation = True
                    continue

                if runtime_event.event_type in self._terminal_event_types():
                    terminal_event = runtime_event
                    continue

                try:
                    self._lifecycle.record_runtime_event(
                        execution_id,
                        attempt_id,
                        self._event_id_factory(),
                        runtime_event,
                    )
                except Exception as exc:
                    persistence_error = exc
                    break
        finally:
            try:
                await runtime_stream.aclose()
            except asyncio.CancelledError:
                close_cancelled = True
            except Exception as close_error:
                if persistence_error is not None:
                    persistence_error.add_note(
                        "Runtime stream cleanup also failed: "
                        f"{type(close_error).__name__}: {close_error}"
                    )
                elif stream_error is not None:
                    stream_error.add_note(
                        "Runtime stream cleanup also failed: "
                        f"{type(close_error).__name__}: {close_error}"
                    )
                else:
                    stream_error = close_error

        if (cancelled or close_cancelled) and terminal_event is None:
            status = AttemptStatus.CANCELLED
            payload = self._failure_payload(
                "execution_cancelled",
                "Execution was cancelled before producing a terminal event.",
            )
        elif stream_error is not None:
            status = AttemptStatus.FAILED
            payload = self._failure_payload(
                "runtime_execution_failed",
                "Runtime execution failed before producing a terminal event.",
                type(stream_error).__name__,
            )
        elif persistence_error is not None:
            status = AttemptStatus.FAILED
            payload = self._failure_payload(
                "runtime_event_persistence_failed",
                "Failed to persist a runtime event.",
                type(persistence_error).__name__,
            )
        elif contract_violation:
            status = AttemptStatus.FAILED
            payload = self._failure_payload(
                "runtime_terminal_event_invalid",
                "Runtime produced events after its terminal event.",
            )
        elif terminal_event is None:
            status = AttemptStatus.FAILED
            payload = self._failure_payload(
                "runtime_terminal_event_missing",
                "Runtime did not produce a terminal event.",
            )
        else:
            status = self._attempt_status(terminal_event.event_type)
            payload = terminal_event.payload

        try:
            execution, attempt = self._lifecycle.finish(
                execution_id,
                status,
                self._event_id_factory(),
                self._clock(),
                payload,
            )
        except BaseException as finish_error:
            if persistence_error is not None:
                persistence_error.add_note(
                    "Attempt finalization also failed: "
                    f"{type(finish_error).__name__}: {finish_error}"
                )
                raise persistence_error from finish_error
            raise

        if persistence_error is not None:
            raise persistence_error

        if cancelled or close_cancelled:
            raise asyncio.CancelledError

        return ExecutionResult(
            execution=execution,
            attempt=attempt,
            cleanup_exception_type=cleanup_exception_type,
        )

    @staticmethod
    def _terminal_event_types() -> frozenset[ExecutionEventType]:
        return frozenset(
            {
                ExecutionEventType.ATTEMPT_SUCCEEDED,
                ExecutionEventType.ATTEMPT_FAILED,
                ExecutionEventType.ATTEMPT_CANCELLED,
                ExecutionEventType.ATTEMPT_INTERRUPTED,
            }
        )

    @staticmethod
    def _attempt_status(event_type: ExecutionEventType) -> AttemptStatus:
        mapping = {
            ExecutionEventType.ATTEMPT_SUCCEEDED: AttemptStatus.SUCCEEDED,
            ExecutionEventType.ATTEMPT_FAILED: AttemptStatus.FAILED,
            ExecutionEventType.ATTEMPT_CANCELLED: AttemptStatus.CANCELLED,
            ExecutionEventType.ATTEMPT_INTERRUPTED: AttemptStatus.INTERRUPTED,
        }

        try:
            return mapping[event_type]
        except KeyError as exc:
            raise ValueError(
                f"Unsupported terminal event type: {event_type.value}"
            ) from exc

    @staticmethod
    def _failure_payload(
        code: str,
        message: str,
        exception_type: str | None = None,
    ) -> FrozenObject:
        details = (
            {"exception_type": exception_type} if exception_type is not None else {}
        )
        payload = freeze_json(
            {
                "code": code,
                "message": message,
                "retryable": False,
                "details": details,
            }
        )

        if not isinstance(payload, FrozenObject):
            raise TypeError("Failure payload must be a JSON object.")

        return payload
