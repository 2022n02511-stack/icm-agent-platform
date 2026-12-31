"""Integration tests for SQLite tool approval request persistence."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from icm_platform.application.execution_lifecycle import (
    ExecutionLifecycleApplicationService,
)
from icm_platform.domain.executions import ExecutionRequest, WorkspaceCapture
from icm_platform.domain.primitives import (
    AgentRevisionId,
    ApprovalRequestId,
    EventId,
    ExecutionAttemptId,
    ExecutionId,
    ModelConfigSnapshotId,
    PrincipalId,
    RuntimeId,
    RuntimeRevisionId,
    TaskRevisionId,
    ToolId,
)
from icm_platform.domain.tools import (
    ToolApprovalRequest,
    ToolApprovalStatus,
    ToolDefinition,
    ToolInvocationReservation,
    ToolInvocationStatus,
)
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories import (
    tool_approval_requests as approval_repository,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_reconciliations as reconciliation_repository,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_reservations as reservation_repository,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_snapshots as snapshots,
)
from icm_platform.infrastructure.persistence.repositories.attempts import (
    SQLiteExecutionAttemptRepository,
)
from icm_platform.infrastructure.persistence.repositories.events import (
    SQLiteExecutionEventRepository,
)
from icm_platform.infrastructure.persistence.repositories.executions import (
    SQLiteExecutionRepository,
)
from icm_platform.infrastructure.persistence.repositories.tools import (
    SQLiteToolRepository,
)
from icm_platform.infrastructure.persistence.tables.identities import principals
from icm_platform.infrastructure.persistence.unit_of_work import SQLiteUnitOfWork

INITIATED_BY = PrincipalId("principal-1")
APPROVER = PrincipalId("principal-2")


@pytest.fixture
def database(tmp_path):
    """Create a SQLite database with the persistence schema."""
    db = SQLiteDatabase(tmp_path / "approvals.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture
def repositories(database):
    """Create the repositories required by these tests."""
    provider = database.connection_provider
    return (
        approval_repository.SQLiteToolApprovalRequestRepository(provider),
        reservation_repository.SQLiteToolInvocationReservationRepository(provider),
        SQLiteToolRepository(provider),
        SQLiteExecutionRepository(provider),
        SQLiteExecutionAttemptRepository(provider),
        SQLiteExecutionEventRepository(provider),
        reconciliation_repository.SQLiteToolInvocationReconciliationRepository(
            provider
        ),
    )


@pytest.fixture
def running_attempt(database, repositories):
    """Create a persisted running execution and attempt."""
    timestamp = datetime(2026, 12, 27, tzinfo=UTC)

    with database.engine.begin() as connection:
        connection.execute(
            principals.insert(),
            [
                {
                    "id": str(INITIATED_BY),
                    "type": "human",
                    "status": "active",
                    "created_at": timestamp.isoformat(),
                },
                {
                    "id": str(APPROVER),
                    "type": "human",
                    "status": "active",
                    "created_at": timestamp.isoformat(),
                },
            ],
        )

    (
        approval_repository,
        reservation_repository,
        _,
        execution_repository,
        attempt_repository,
        event_repository,
        reconciliation_repository,
    ) = repositories

    provider = database.connection_provider

    service = ExecutionLifecycleApplicationService(
        execution_repository=execution_repository,
        attempt_repository=attempt_repository,
        event_repository=event_repository,
        tool_invocation_reservation_repository=reservation_repository,
        tool_invocation_reconciliation_repository=reconciliation_repository,
        tool_invocation_snapshot_repository=snapshots.SQLiteToolInvocationSnapshotRepository(
            provider
        ),
        tool_approval_request_repository=approval_repository,
        unit_of_work=SQLiteUnitOfWork(database),
    )

    execution_id = ExecutionId("execution-1")
    attempt_id = ExecutionAttemptId("attempt-1")

    request = ExecutionRequest(
        agent_revision_id=AgentRevisionId("agent-revision-1"),
        task_revision_id=TaskRevisionId("task-revision-1"),
        runtime_id=RuntimeId("runtime-1"),
        runtime_revision_id=RuntimeRevisionId("runtime-revision-1"),
        model_config_snapshot_id=ModelConfigSnapshotId("model-config-1"),
        workspace_capture=WorkspaceCapture(
            failure_reason="Workspace snapshot unavailable."
        ),
        input={"prompt": "Test"},
    )

    service.create_and_start(
        execution_id,
        INITIATED_BY,
        request,
        attempt_id,
        EventId("event-started"),
        timestamp,
        timestamp,
    )

    return execution_id, attempt_id


@pytest.fixture
def registered_tool(database, repositories):
    """Persist the tool referenced by approval requests."""
    tool = ToolDefinition(
        id=ToolId("tool-1"),
        name="File Reader",
        description="Reads authorized workspace files.",
        operations=("read", "list"),
    )

    with SQLiteUnitOfWork(database)():
        repositories[2].save(tool)

    return tool


def make_reservation(**overrides: object) -> ToolInvocationReservation:
    values: dict[str, object] = {
        "id": "invocation-1",
        "execution_id": "execution-1",
        "attempt_id": "attempt-1",
        "correlation_id": "correlation-1",
        "status": ToolInvocationStatus.RESERVED,
    }
    values.update(overrides)
    return ToolInvocationReservation(**values)


def make_approval(**overrides: object) -> ToolApprovalRequest:
    timestamp = datetime(2026, 12, 27, tzinfo=UTC)

    values: dict[str, object] = {
        "id": "approval-1",
        "invocation_id": "invocation-1",
        "execution_id": "execution-1",
        "attempt_id": "attempt-1",
        "tool_id": "tool-1",
        "operation": "read",
        "requested_by_principal_id": INITIATED_BY,
        "status": ToolApprovalStatus.PENDING,
        "created_at": timestamp,
        "expires_at": datetime(2026, 12, 28, tzinfo=UTC),
    }
    values.update(overrides)
    return ToolApprovalRequest(**values)


@pytest.fixture
def persisted_reservation(database, repositories, running_attempt):
    """Persist the invocation associated with the approval request."""
    reservation = make_reservation()

    with SQLiteUnitOfWork(database)(write=True):
        repositories[1].create(reservation)

    return reservation


def test_create_and_get_approval_request(
    database,
    repositories,
    running_attempt,
    registered_tool,
    persisted_reservation,
):
    repository = repositories[0]
    approval = make_approval()

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(approval)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(approval.id)

    assert restored == approval


def test_get_by_invocation(
    database,
    repositories,
    running_attempt,
    registered_tool,
    persisted_reservation,
):
    repository = repositories[0]
    approval = make_approval()

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(approval)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_by_invocation(approval.invocation_id)

    assert restored == approval


def test_get_returns_none_for_missing_approval(database, repositories):
    with SQLiteUnitOfWork(database)():
        assert repositories[0].get(ApprovalRequestId("missing")) is None


def test_resolve_approval_request(
    database,
    repositories,
    running_attempt,
    registered_tool,
    persisted_reservation,
):
    repository = repositories[0]
    approval = make_approval()
    resolved = approval.approve(
        APPROVER,
        datetime(2026, 12, 27, 1, tzinfo=UTC),
    )

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(approval)
        repository.resolve(resolved)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(approval.id)

    assert restored == resolved
    assert restored.status == ToolApprovalStatus.APPROVED
    assert restored.resolved_by_principal_id == APPROVER


def test_create_rejects_non_pending_approval(
    database,
    repositories,
    running_attempt,
    registered_tool,
    persisted_reservation,
):
    approval = make_approval().approve(
        APPROVER,
        datetime(2026, 12, 27, 1, tzinfo=UTC),
    )

    with SQLiteUnitOfWork(database)(write=True):
        with pytest.raises(ValueError, match="must be pending"):
            repositories[0].create(approval)


def test_rejects_duplicate_approval_for_invocation(
    database,
    repositories,
    running_attempt,
    registered_tool,
    persisted_reservation,
):
    repository = repositories[0]

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(make_approval())

        with pytest.raises(IntegrityError):
            repository.create(make_approval(id="approval-2"))


def test_rejects_mismatched_invocation_attempt(
    database,
    repositories,
    running_attempt,
    registered_tool,
    persisted_reservation,
):
    approval = make_approval(attempt_id="another-attempt")

    with SQLiteUnitOfWork(database)(write=True):
        with pytest.raises(IntegrityError):
            repositories[0].create(approval)


def test_resolve_rejects_already_resolved_approval(
    database,
    repositories,
    running_attempt,
    registered_tool,
    persisted_reservation,
):
    repository = repositories[0]
    approval = make_approval()
    resolved = approval.approve(
        APPROVER,
        datetime(2026, 12, 27, 1, tzinfo=UTC),
    )

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(approval)
        repository.resolve(resolved)

        with pytest.raises(
            ValueError,
            match="Only pending approval requests can be resolved",
        ):
            repository.resolve(
                resolved.reject(
                    APPROVER,
                    datetime(2026, 12, 27, 2, tzinfo=UTC),
                )
            )


def test_resolve_rejects_pending_request(
    database,
    repositories,
    running_attempt,
    registered_tool,
    persisted_reservation,
):
    approval = make_approval()

    with SQLiteUnitOfWork(database)(write=True):
        repository = repositories[0]
        repository.create(approval)

        with pytest.raises(ValueError, match="terminal status"):
            repository.resolve(approval)


def test_approval_requires_existing_tool(
    database,
    repositories,
    running_attempt,
    persisted_reservation,
):
    approval = make_approval()

    with SQLiteUnitOfWork(database)(write=True):
        with pytest.raises(IntegrityError):
            repositories[0].create(approval)
