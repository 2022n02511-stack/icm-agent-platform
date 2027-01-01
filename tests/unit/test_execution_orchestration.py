"""Tests for end-to-end execution orchestration."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from icm_platform.application.execution_orchestration import (
    ExecutionOrchestrationApplicationService,
)
from icm_platform.application.execution_preparation import (
    ResolvedExecutionContext,
)
from icm_platform.application.execution_workspace_preparation import (
    PreparedExecutionWorkspace,
)
from icm_platform.application.runtime_adapter import RuntimeInvocation
from icm_platform.application.runtime_execution import RuntimeCleanupError
from icm_platform.domain.events import ExecutionEventType
from icm_platform.domain.executions import (
    AttemptStatus,
    Execution,
    ExecutionAttempt,
    ExecutionRequest,
    ExecutionStatus,
    WorkspaceCapture,
)
from icm_platform.domain.primitives import (
    AgentRevisionId,
    EventId,
    ExecutionAttemptId,
    ExecutionId,
    ModelConfigSnapshotId,
    PrincipalId,
    RuntimeId,
    RuntimeRevisionId,
    TaskRevisionId,
    WorkspaceSnapshotId,
)
from icm_platform.domain.runtimes import RuntimeEvent

CREATED_AT = datetime(2026, 12, 27, tzinfo=UTC)
INITIATED_BY = PrincipalId("principal-1")
EXECUTION_ID = ExecutionId("execution-1")
ATTEMPT_ID = ExecutionAttemptId("attempt-1")


def make_request() -> ExecutionRequest:
    return ExecutionRequest(
        agent_revision_id=AgentRevisionId("agent-revision-1"),
        task_revision_id=TaskRevisionId("task-revision-1"),
        runtime_id=RuntimeId("runtime-1"),
        runtime_revision_id=RuntimeRevisionId("runtime-revision-1"),
        model_config_snapshot_id=ModelConfigSnapshotId("model-config-1"),
        workspace_capture=WorkspaceCapture(
            snapshot_id=WorkspaceSnapshotId("snapshot-1"),
        ),
        input={"topic": "agent architectures"},
        stage_path="stages/01-research",
    )


def make_event(event_type: ExecutionEventType) -> RuntimeEvent:
    return RuntimeEvent(
        event_type=event_type,
        timestamp=CREATED_AT,
        payload={"message": "test event"},
    )


class FakeExecutionPreparation:
    def __init__(self) -> None:
        self.calls = 0
        self.result = cast(
            ResolvedExecutionContext,
            SimpleNamespace(agent_revision=object()),
        )

    def prepare(self, request: ExecutionRequest) -> ResolvedExecutionContext:
        self.calls += 1
        return self.result


class FakeWorkspacePreparation:
    def __init__(self) -> None:
        self.calls = 0
        self.destination: Path | None = None
        self.result = cast(PreparedExecutionWorkspace, object())
        self.cleanup_calls: list[PreparedExecutionWorkspace] = []
        self.cleanup_error: Exception | None = None

    def prepare(
        self,
        resolved_context: ResolvedExecutionContext,
        *,
        stage_path: str | None,
        destination: Path,
    ) -> PreparedExecutionWorkspace:
        self.calls += 1
        self.destination = destination
        return self.result

    def cleanup(self, workspace: PreparedExecutionWorkspace) -> None:
        self.cleanup_calls.append(workspace)
        if self.cleanup_error is not None:
            raise self.cleanup_error


class FakeLifecycle:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.runtime_events: list[RuntimeEvent] = []
        self.finish_status: AttemptStatus | None = None
        self.finish_payload = None
        self.persistence_error: Exception | None = None
        self.startup_error: Exception | None = None

        self.execution = Execution(
            id=EXECUTION_ID,
            initiated_by_principal_id=INITIATED_BY,
            request=make_request(),
            created_at=CREATED_AT,
            status=ExecutionStatus.RUNNING,
            current_attempt_id=ATTEMPT_ID,
        )
        self.attempt = ExecutionAttempt(
            id=ATTEMPT_ID,
            execution_id=EXECUTION_ID,
            attempt_number=1,
            status=AttemptStatus.RUNNING,
            created_at=CREATED_AT,
            started_at=CREATED_AT,
        )

    def create(self, execution_id, request, created_at):
        self.calls.append("create")
        return self.execution

    def attach_initial_attempt(self, execution_id, attempt_id, created_at):
        self.calls.append("attach")
        return self.execution, self.attempt

    def start(self, execution_id, event_id, started_at):
        self.calls.append("start")
        self.execution = self.execution.model_copy(
            update={"status": ExecutionStatus.RUNNING}
        )
        self.attempt = self.attempt.model_copy(
            update={
                "status": AttemptStatus.RUNNING,
                "started_at": started_at,
            }
        )
        return self.execution, self.attempt

    def record_runtime_event(
        self,
        execution_id,
        attempt_id,
        event_id,
        runtime_event,
    ):
        self.calls.append("record")
        if self.persistence_error is not None:
            raise self.persistence_error
        self.runtime_events.append(runtime_event)

    def finish(
        self,
        execution_id,
        status,
        event_id,
        finished_at,
        payload=None,
    ):
        self.calls.append("finish")
        self.finish_status = status
        self.finish_payload = payload

        execution_status = {
            AttemptStatus.SUCCEEDED: ExecutionStatus.SUCCEEDED,
            AttemptStatus.FAILED: ExecutionStatus.FAILED,
            AttemptStatus.CANCELLED: ExecutionStatus.CANCELLED,
            AttemptStatus.INTERRUPTED: ExecutionStatus.INTERRUPTED,
        }[status]

        execution = self.execution.model_copy(
            update={"status": execution_status},
        )
        attempt = self.attempt.model_copy(
            update={
                "status": status,
                "finished_at": finished_at,
            },
        )
        return execution, attempt

    def get_execution(self, execution_id):
        self.calls.append("get_execution")
        return self.execution

    def recover(
        self,
        execution_id,
        interrupted_attempt_id,
        new_attempt_id,
        created_at,
    ):
        self.calls.append("recover")
        self.execution = self.execution.model_copy(
            update={
                "status": ExecutionStatus.PENDING,
                "current_attempt_id": new_attempt_id,
            }
        )
        self.attempt = ExecutionAttempt(
            id=new_attempt_id,
            execution_id=execution_id,
            attempt_number=2,
            status=AttemptStatus.PENDING,
            created_at=created_at,
            recovered_from_attempt_id=interrupted_attempt_id,
        )
        return self.execution, self.attempt

    def validate_recovery(
        self,
        execution_id,
        interrupted_attempt_id,
        new_execution_id,
        new_attempt_id,
        created_at,
    ):
        self.calls.append("validate_recovery")

    def recover_and_start(
        self,
        execution_id,
        interrupted_attempt_id,
        new_execution_id,
        new_attempt_id,
        started_event_id,
        created_at,
        started_at,
    ):
        self.calls.append("recover_and_start")

        if self.startup_error is not None:
            raise self.startup_error

        self.execution = self.execution.model_copy(
            update={
                "id": new_execution_id,
                "status": ExecutionStatus.RUNNING,
                "current_attempt_id": new_attempt_id,
                "recovered_from_execution_id": execution_id,
            }
        )
        self.attempt = ExecutionAttempt(
            id=new_attempt_id,
            execution_id=new_execution_id,
            attempt_number=1,
            status=AttemptStatus.RUNNING,
            created_at=created_at,
            started_at=started_at,
        )
        return self.execution, self.attempt

    def create_and_start(
        self,
        execution_id,
        initiated_by_principal_id,
        request,
        attempt_id,
        started_event_id,
        created_at,
        started_at,
    ):
        self.calls.append("create_and_start")

        if self.startup_error is not None:
            raise self.startup_error

        self.execution = Execution(
            id=execution_id,
            initiated_by_principal_id=initiated_by_principal_id,
            request=request,
            created_at=created_at,
            status=ExecutionStatus.RUNNING,
            current_attempt_id=attempt_id,
        )
        self.attempt = ExecutionAttempt(
            id=attempt_id,
            execution_id=execution_id,
            attempt_number=1,
            status=AttemptStatus.RUNNING,
            created_at=created_at,
            started_at=started_at,
        )
        return self.execution, self.attempt


class FakeRuntimeStream:
    def __init__(self, events, error=None, cancelled=False):
        self.events = iter(events)
        self.error = error
        self.cancelled = cancelled
        self.closed = False

    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            return next(self.events)
        except StopIteration as err:
            if self.error is not None:
                raise self.error from err
            if self.cancelled:
                raise asyncio.CancelledError from err
            raise StopAsyncIteration from err

    async def aclose(self):
        self.closed = True


class FakeRuntimeExecution:
    def __init__(
        self,
        events: list[RuntimeEvent] | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.events = events or []
        self.error = error
        self.invocations: list[RuntimeInvocation] = []
        self.cancelled = False
        self.stream: FakeRuntimeStream | None = None

    def execute(
        self,
        invocation: RuntimeInvocation,
    ) -> FakeRuntimeStream:
        self.invocations.append(invocation)
        self.stream = FakeRuntimeStream(
            self.events,
            error=self.error,
            cancelled=self.cancelled,
        )
        return self.stream


class FakeWorkspaceDestinations:
    def destination_for(
        self,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
    ) -> Path:
        return Path("/tmp/icm-executions") / str(execution_id) / str(attempt_id)


class FakeToolInvokerFactory:
    def create(self, **kwargs: object) -> object:
        return object()


@pytest.fixture
def application():
    preparation = FakeExecutionPreparation()
    workspace = FakeWorkspacePreparation()
    lifecycle = FakeLifecycle()
    runtime = FakeRuntimeExecution()

    service = ExecutionOrchestrationApplicationService(
        execution_preparation=cast(object, preparation),
        workspace_preparation=cast(object, workspace),
        lifecycle=cast(object, lifecycle),
        runtime_execution=cast(object, runtime),
        workspace_destinations=FakeWorkspaceDestinations(),
        execution_id_factory=lambda: EXECUTION_ID,
        attempt_id_factory=lambda: ATTEMPT_ID,
        event_id_factory=lambda: EventId("event-1"),
        tool_invoker_factory=cast(object, FakeToolInvokerFactory()),
        clock=lambda: CREATED_AT,
    )

    return service, preparation, workspace, lifecycle, runtime


def test_successful_execution_persists_activity_and_terminal_outcome(
    application,
) -> None:
    service, preparation, workspace, lifecycle, runtime = application
    activity = make_event(ExecutionEventType.OUTPUT)
    terminal = make_event(ExecutionEventType.ATTEMPT_SUCCEEDED)
    runtime.events = [activity, terminal]

    result = asyncio.run(service.execute(make_request(), INITIATED_BY))

    assert preparation.calls == 1
    assert workspace.calls == 1
    assert workspace.destination == Path("/tmp/icm-executions/execution-1/attempt-1")
    assert lifecycle.runtime_events == [activity]
    assert lifecycle.finish_status == AttemptStatus.SUCCEEDED
    assert lifecycle.calls == [
        "create_and_start",
        "record",
        "finish",
    ]
    assert result.attempt.status == AttemptStatus.SUCCEEDED
    assert result.execution.status == ExecutionStatus.SUCCEEDED
    assert runtime.stream is not None
    assert runtime.stream.closed


def test_runtime_failure_terminal_event_is_preserved(application) -> None:
    service, _, _, lifecycle, runtime = application
    terminal = make_event(ExecutionEventType.ATTEMPT_FAILED)
    runtime.events = [terminal]

    result = asyncio.run(service.execute(make_request(), INITIATED_BY))

    assert lifecycle.finish_status == AttemptStatus.FAILED
    assert lifecycle.finish_payload == terminal.payload
    assert result.attempt.status == AttemptStatus.FAILED


def test_missing_terminal_event_fails_execution(application) -> None:
    service, _, _, lifecycle, runtime = application
    runtime.events = [make_event(ExecutionEventType.OUTPUT)]

    result = asyncio.run(service.execute(make_request(), INITIATED_BY))

    assert len(lifecycle.runtime_events) == 1
    assert lifecycle.finish_status == AttemptStatus.FAILED
    assert lifecycle.finish_payload["code"] == "runtime_terminal_event_missing"
    assert result.attempt.status == AttemptStatus.FAILED


def test_events_after_terminal_event_are_contract_violation(application) -> None:
    service, _, _, lifecycle, runtime = application
    runtime.events = [
        make_event(ExecutionEventType.ATTEMPT_SUCCEEDED),
        make_event(ExecutionEventType.OUTPUT),
    ]

    result = asyncio.run(service.execute(make_request(), INITIATED_BY))

    assert lifecycle.runtime_events == []
    assert lifecycle.finish_status == AttemptStatus.FAILED
    assert lifecycle.finish_payload["code"] == "runtime_terminal_event_invalid"
    assert result.attempt.status == AttemptStatus.FAILED


def test_cleanup_failure_does_not_replace_terminal_outcome(application) -> None:
    service, _, _, lifecycle, runtime = application
    runtime.events = [make_event(ExecutionEventType.ATTEMPT_SUCCEEDED)]
    runtime.error = RuntimeCleanupError("RuntimeError")

    result = asyncio.run(service.execute(make_request(), INITIATED_BY))

    assert lifecycle.finish_status == AttemptStatus.SUCCEEDED
    assert result.attempt.status == AttemptStatus.SUCCEEDED
    assert result.cleanup_exception_type == "RuntimeError"


def test_runtime_stream_error_without_terminal_fails_execution(application) -> None:
    service, _, _, lifecycle, runtime = application
    runtime.error = RuntimeError("Runtime failed.")

    result = asyncio.run(service.execute(make_request(), INITIATED_BY))

    assert lifecycle.finish_status == AttemptStatus.FAILED
    assert lifecycle.finish_payload["code"] == "runtime_execution_failed"
    assert lifecycle.finish_payload["details"]["exception_type"] == "RuntimeError"
    assert result.attempt.status == AttemptStatus.FAILED


def test_persistence_failure_fails_attempt_and_preserves_original_error(
    application,
) -> None:
    service, _, _, lifecycle, runtime = application
    runtime.events = [
        make_event(ExecutionEventType.OUTPUT),
        make_event(ExecutionEventType.ATTEMPT_SUCCEEDED),
    ]
    persistence_error = RuntimeError("Database unavailable.")
    lifecycle.persistence_error = persistence_error

    with pytest.raises(RuntimeError, match="Database unavailable") as exc_info:
        asyncio.run(service.execute(make_request(), INITIATED_BY))

    assert exc_info.value is persistence_error
    assert lifecycle.finish_status == AttemptStatus.FAILED
    assert lifecycle.finish_payload["code"] == "runtime_event_persistence_failed"
    assert lifecycle.calls[-1] == "finish"
    assert runtime.stream.closed


def test_cancellation_before_terminal_event_finishes_as_cancelled(
    application,
) -> None:
    service, _, _, lifecycle, runtime = application
    activity = make_event(ExecutionEventType.OUTPUT)
    runtime.events = [activity]
    runtime.cancelled = True

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(service.execute(make_request(), INITIATED_BY))

    assert lifecycle.runtime_events == [activity]
    assert lifecycle.finish_status == AttemptStatus.CANCELLED
    assert lifecycle.finish_payload["code"] == "execution_cancelled"
    assert lifecycle.calls[-1] == "finish"


def test_cancellation_after_terminal_event_preserves_terminal_outcome(
    application,
) -> None:
    service, _, _, lifecycle, runtime = application
    runtime.events = [make_event(ExecutionEventType.ATTEMPT_SUCCEEDED)]
    runtime.cancelled = True

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(service.execute(make_request(), INITIATED_BY))

    assert lifecycle.finish_status == AttemptStatus.SUCCEEDED
    assert lifecycle.calls[-1] == "finish"


def test_recovers_interrupted_execution_with_new_attempt_and_workspace(
    application,
) -> None:
    service, preparation, workspace, lifecycle, runtime = application

    interrupted_at = CREATED_AT
    lifecycle.execution = lifecycle.execution.model_copy(
        update={"status": ExecutionStatus.INTERRUPTED}
    )
    lifecycle.attempt = lifecycle.attempt.model_copy(
        update={
            "status": AttemptStatus.INTERRUPTED,
            "finished_at": interrupted_at,
        }
    )

    new_execution_id = ExecutionId("execution-2")
    service._execution_id_factory = lambda: new_execution_id

    new_attempt_id = ExecutionAttemptId("attempt-2")
    service._attempt_id_factory = lambda: new_attempt_id

    activity = make_event(ExecutionEventType.OUTPUT)
    terminal = make_event(ExecutionEventType.ATTEMPT_SUCCEEDED)
    runtime.events = [activity, terminal]

    result = asyncio.run(service.recover(EXECUTION_ID, ATTEMPT_ID))

    assert preparation.calls == 1
    assert workspace.calls == 1
    assert workspace.destination == Path("/tmp/icm-executions/execution-2/attempt-2")
    assert runtime.invocations[0].execution_id == new_execution_id
    assert lifecycle.runtime_events == [activity]
    assert lifecycle.finish_status == AttemptStatus.SUCCEEDED
    assert lifecycle.calls == [
        "get_execution",
        "validate_recovery",
        "recover_and_start",
        "record",
        "finish",
    ]
    assert result.execution.id == new_execution_id
    assert result.execution.recovered_from_execution_id == EXECUTION_ID
    assert result.attempt.id == new_attempt_id
    assert result.attempt.execution_id == new_execution_id
    assert result.attempt.attempt_number == 1
    assert result.attempt.recovered_from_attempt_id is None
    assert result.attempt.status == AttemptStatus.SUCCEEDED
    assert result.execution.status == ExecutionStatus.SUCCEEDED


def test_recovery_preserves_original_request_and_input(application) -> None:
    service, preparation, workspace, lifecycle, runtime = application

    lifecycle.execution = lifecycle.execution.model_copy(
        update={"status": ExecutionStatus.INTERRUPTED}
    )
    lifecycle.attempt = lifecycle.attempt.model_copy(
        update={
            "status": AttemptStatus.INTERRUPTED,
            "finished_at": CREATED_AT,
        }
    )

    new_execution_id = ExecutionId("execution-2")
    service._execution_id_factory = lambda: new_execution_id

    runtime.events = [make_event(ExecutionEventType.ATTEMPT_SUCCEEDED)]

    asyncio.run(service.recover(EXECUTION_ID, ATTEMPT_ID))

    invocation = runtime.invocations[0]

    assert invocation.input == make_request().input
    assert invocation.resolved_context is preparation.result
    assert workspace.calls == 1
    assert lifecycle.execution.request == make_request()
    assert invocation.execution_id == new_execution_id
    assert lifecycle.execution.id == new_execution_id
    assert lifecycle.execution.recovered_from_execution_id == EXECUTION_ID


def test_initial_startup_failure_cleans_up_prepared_workspace(application) -> None:
    service, _, workspace, lifecycle, runtime = application
    error = RuntimeError("Initial lifecycle startup failed.")
    lifecycle.startup_error = error

    with pytest.raises(RuntimeError, match="Initial lifecycle startup failed"):
        asyncio.run(service.execute(make_request(), INITIATED_BY))

    assert workspace.cleanup_calls == [workspace.result]
    assert runtime.invocations == []


def test_recovery_startup_failure_cleans_up_prepared_workspace(application) -> None:
    service, _, workspace, lifecycle, runtime = application
    lifecycle.execution = lifecycle.execution.model_copy(
        update={"status": ExecutionStatus.INTERRUPTED}
    )
    lifecycle.attempt = lifecycle.attempt.model_copy(
        update={
            "status": AttemptStatus.INTERRUPTED,
            "finished_at": CREATED_AT,
        }
    )

    service._execution_id_factory = lambda: ExecutionId("execution-2")
    lifecycle.startup_error = RuntimeError("Recovery startup failed.")

    with pytest.raises(RuntimeError, match="Recovery startup failed"):
        asyncio.run(service.recover(EXECUTION_ID, ATTEMPT_ID))

    assert workspace.cleanup_calls == [workspace.result]
    assert runtime.invocations == []


def test_workspace_cleanup_failure_does_not_mask_startup_failure(application) -> None:
    service, _, workspace, lifecycle, runtime = application
    startup_error = RuntimeError("Lifecycle startup failed.")
    workspace.cleanup_error = OSError("Workspace cleanup failed.")
    lifecycle.startup_error = startup_error

    with pytest.raises(RuntimeError, match="Lifecycle startup failed") as exc_info:
        asyncio.run(service.execute(make_request(), INITIATED_BY))

    assert exc_info.value is startup_error
    assert any(
        "Workspace cleanup failed" in note
        for note in getattr(startup_error, "__notes__", [])
    )
    assert runtime.invocations == []


def test_finalization_failure_does_not_mask_persistence_failure(
    application,
) -> None:
    service, _, _, lifecycle, runtime = application
    runtime.events = [make_event(ExecutionEventType.OUTPUT)]

    persistence_error = RuntimeError("Database unavailable.")
    finish_error = OSError("Finalization failed.")

    lifecycle.persistence_error = persistence_error
    lifecycle.finish = lambda *args, **kwargs: (_ for _ in ()).throw(finish_error)

    with pytest.raises(RuntimeError, match="Database unavailable") as exc_info:
        asyncio.run(service.execute(make_request(), INITIATED_BY))

    assert exc_info.value is persistence_error
    assert any(
        "Finalization failed" in note
        for note in getattr(persistence_error, "__notes__", [])
    )
    assert runtime.stream.closed


def test_stream_close_failure_does_not_mask_persistence_failure(
    application,
) -> None:
    service, _, _, lifecycle, runtime = application
    runtime.events = [make_event(ExecutionEventType.OUTPUT)]

    persistence_error = RuntimeError("Database unavailable.")
    close_error = OSError("Stream close failed.")
    lifecycle.persistence_error = persistence_error

    original_execute = runtime.execute

    def execute_with_close_failure(invocation):
        stream = original_execute(invocation)

        async def failing_aclose():
            stream.closed = True
            raise close_error

        stream.aclose = failing_aclose
        return stream

    runtime.execute = execute_with_close_failure

    with pytest.raises(RuntimeError, match="Database unavailable") as exc_info:
        asyncio.run(service.execute(make_request(), INITIATED_BY))

    assert exc_info.value is persistence_error
    assert any(
        "Stream close failed" in note
        for note in getattr(persistence_error, "__notes__", [])
    )
    assert lifecycle.finish_status == AttemptStatus.FAILED


def test_cancellation_during_stream_close_finishes_as_cancelled(
    application,
) -> None:
    service, _, _, lifecycle, runtime = application
    runtime.events = [make_event(ExecutionEventType.OUTPUT)]

    original_execute = runtime.execute

    def execute_with_cancelled_close(invocation):
        stream = original_execute(invocation)

        async def cancelled_aclose():
            stream.closed = True
            raise asyncio.CancelledError

        stream.aclose = cancelled_aclose
        return stream

    runtime.execute = execute_with_cancelled_close

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(service.execute(make_request(), INITIATED_BY))

    assert lifecycle.finish_status == AttemptStatus.CANCELLED
    assert lifecycle.finish_payload["code"] == "execution_cancelled"
    assert runtime.stream is not None
    assert runtime.stream.closed


def test_cancellation_during_stream_close_preserves_terminal_outcome(
    application,
) -> None:
    service, _, _, lifecycle, runtime = application
    runtime.events = [make_event(ExecutionEventType.ATTEMPT_SUCCEEDED)]

    original_execute = runtime.execute

    def execute_with_cancelled_close(invocation):
        stream = original_execute(invocation)

        async def cancelled_aclose():
            stream.closed = True
            raise asyncio.CancelledError

        stream.aclose = cancelled_aclose
        return stream

    runtime.execute = execute_with_cancelled_close

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(service.execute(make_request(), INITIATED_BY))

    assert lifecycle.finish_status == AttemptStatus.SUCCEEDED
    assert lifecycle.finish_payload == runtime.events[0].payload
    assert runtime.stream is not None
    assert runtime.stream.closed
