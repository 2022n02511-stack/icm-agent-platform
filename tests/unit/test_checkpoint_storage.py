"""Tests for checkpoint storage application service."""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256

import pytest

from icm_platform.domain.checkpoints import Checkpoint
from icm_platform.domain.executions import (
    AttemptStatus,
    Execution,
    ExecutionAttempt,
    ExecutionRequest,
    ExecutionStatus,
)
from icm_platform.domain.primitives import (
    CheckpointId,
    ExecutionAttemptId,
    ExecutionId,
    PrincipalId,
    RuntimeId,
)

CREATED_AT = datetime(2026, 12, 26, tzinfo=UTC)

EXECUTION_ID = ExecutionId("execution-1")
ATTEMPT_ID = ExecutionAttemptId("attempt-1")
CHECKPOINT_ID = CheckpointId("checkpoint-1")
RUNTIME_ID = RuntimeId("runtime-1")


def make_execution(
    execution_id: ExecutionId = EXECUTION_ID,
    *,
    status: ExecutionStatus = ExecutionStatus.RUNNING,
    current_attempt_id: ExecutionAttemptId | None = ATTEMPT_ID,
    runtime_id: RuntimeId = RUNTIME_ID,
) -> Execution:
    request = ExecutionRequest.model_validate(
        {
            "agent_revision_id": "agent-revision-1",
            "task_revision_id": "task-revision-1",
            "runtime_id": str(runtime_id),
            "runtime_revision_id": "runtime-revision-1",
            "model_config_snapshot_id": "model-config-1",
            "workspace_capture": {"failure_reason": "No workspace snapshot."},
            "input": {},
        }
    )

    return Execution(
        id=execution_id,
        initiated_by_principal_id=PrincipalId("principal-1"),
        request=request,
        created_at=CREATED_AT,
        status=status,
        current_attempt_id=current_attempt_id,
    )


def make_attempt(
    attempt_id: ExecutionAttemptId = ATTEMPT_ID,
    execution_id: ExecutionId = EXECUTION_ID,
    *,
    status: AttemptStatus = AttemptStatus.RUNNING,
) -> ExecutionAttempt:
    return ExecutionAttempt(
        id=attempt_id,
        execution_id=execution_id,
        attempt_number=1,
        status=status,
        created_at=CREATED_AT,
        started_at=CREATED_AT,
        finished_at=(
            CREATED_AT
            if status
            in {
                AttemptStatus.SUCCEEDED,
                AttemptStatus.FAILED,
                AttemptStatus.CANCELLED,
                AttemptStatus.INTERRUPTED,
            }
            else None
        ),
    )


def make_checkpoint(
    checkpoint_id: CheckpointId = CHECKPOINT_ID,
    execution_id: ExecutionId = EXECUTION_ID,
    attempt_id: ExecutionAttemptId = ATTEMPT_ID,
    runtime_id: RuntimeId = RUNTIME_ID,
    content: bytes = b"previous checkpoint",
) -> Checkpoint:
    digest = sha256(content).hexdigest()

    return Checkpoint(
        id=checkpoint_id,
        execution_id=execution_id,
        attempt_id=attempt_id,
        runtime_id=runtime_id,
        created_at=CREATED_AT,
        storage_ref=f"sha256:{digest}",
        content_digest=digest,
        metadata={"source": "test"},
    )


class FakeExecutionRepository:
    def __init__(self, executions: Sequence[Execution]) -> None:
        self.executions = {execution.id: execution for execution in executions}

    def get(self, execution_id: ExecutionId) -> Execution | None:
        return self.executions.get(execution_id)


class FakeAttemptRepository:
    def __init__(self, attempts: Sequence[ExecutionAttempt]) -> None:
        self.attempts = list(attempts)

    def list_by_execution(
        self,
        execution_id: ExecutionId,
    ) -> list[ExecutionAttempt]:
        return [
            attempt for attempt in self.attempts if attempt.execution_id == execution_id
        ]


class FakeCheckpointRepository:
    def __init__(self, checkpoints: Sequence[Checkpoint] = ()) -> None:
        self.checkpoints = {checkpoint.id: checkpoint for checkpoint in checkpoints}
        self.saved: list[Checkpoint] = []
        self.fail_on_save = False

    def get(self, checkpoint_id: CheckpointId) -> Checkpoint | None:
        return self.checkpoints.get(checkpoint_id)

    def save(self, checkpoint: Checkpoint) -> None:
        if self.fail_on_save:
            raise RuntimeError("Checkpoint persistence failed.")

        if checkpoint.id in self.checkpoints:
            raise ValueError("Checkpoint already exists.")

        self.checkpoints[checkpoint.id] = checkpoint
        self.saved.append(checkpoint)

    def list_by_attempt(
        self,
        attempt_id: ExecutionAttemptId,
    ) -> list[Checkpoint]:
        return sorted(
            (
                checkpoint
                for checkpoint in self.checkpoints.values()
                if checkpoint.attempt_id == attempt_id
            ),
            key=lambda checkpoint: (checkpoint.created_at, str(checkpoint.id)),
        )


class FakeContentStorage:
    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}
        self.fail_on_store = False
        self.fail_on_read = False

    def store(self, content: bytes) -> str:
        if self.fail_on_store:
            raise OSError("Checkpoint content storage failed.")

        digest = sha256(content).hexdigest()
        reference = f"sha256:{digest}"
        self.blobs.setdefault(reference, content)
        return reference

    def read(self, storage_ref: str) -> bytes:
        if self.fail_on_read:
            raise OSError("Checkpoint content read failed.")

        if storage_ref not in self.blobs:
            raise FileNotFoundError(storage_ref)

        return self.blobs[storage_ref]


class FakeUnitOfWork:
    def __init__(self, repository: FakeCheckpointRepository) -> None:
        self.repository = repository
        self.commits = 0
        self.rollbacks = 0

    @contextmanager
    def __call__(self) -> Iterator[None]:
        checkpoints = self.repository.checkpoints.copy()
        saved = self.repository.saved.copy()

        try:
            yield
        except Exception:
            self.repository.checkpoints = checkpoints
            self.repository.saved = saved
            self.rollbacks += 1
            raise
        else:
            self.commits += 1


@pytest.fixture
def dependencies():
    execution = make_execution()
    attempt = make_attempt()

    executions = FakeExecutionRepository([execution])
    attempts = FakeAttemptRepository([attempt])
    checkpoints = FakeCheckpointRepository()
    storage = FakeContentStorage()
    unit_of_work = FakeUnitOfWork(checkpoints)

    return {
        "execution": execution,
        "attempt": attempt,
        "executions": executions,
        "attempts": attempts,
        "checkpoints": checkpoints,
        "storage": storage,
        "unit_of_work": unit_of_work,
    }


@pytest.fixture
def service(dependencies):
    from icm_platform.application.checkpoint_storage import (
        CheckpointStorageApplicationService,
    )

    return CheckpointStorageApplicationService(
        checkpoint_repository=dependencies["checkpoints"],
        execution_repository=dependencies["executions"],
        attempt_repository=dependencies["attempts"],
        content_storage=dependencies["storage"],
        unit_of_work=dependencies["unit_of_work"],
    )


def create_checkpoint(service, **overrides):
    values = {
        "checkpoint_id": CheckpointId("checkpoint-new"),
        "execution_id": EXECUTION_ID,
        "attempt_id": ATTEMPT_ID,
        "runtime_id": RUNTIME_ID,
        "content": b"runtime checkpoint state",
        "created_at": CREATED_AT,
        "metadata": {"provider": "test", "version": 1},
    }
    values.update(overrides)
    return service.create(**values)


def test_creates_and_persists_checkpoint(service, dependencies):
    checkpoint = create_checkpoint(service)

    assert checkpoint.id == CheckpointId("checkpoint-new")
    assert checkpoint.execution_id == EXECUTION_ID
    assert checkpoint.attempt_id == ATTEMPT_ID
    assert checkpoint.runtime_id == RUNTIME_ID

    assert dependencies["checkpoints"].get(checkpoint.id) == checkpoint
    assert dependencies["checkpoints"].saved == [checkpoint]


def test_calculates_content_digest(service):
    content = b"runtime checkpoint state"

    checkpoint = create_checkpoint(service, content=content)

    assert checkpoint.content_digest == sha256(content).hexdigest()


def test_stores_exact_content(service, dependencies):
    content = b"\x00binary checkpoint content\xff"

    checkpoint = create_checkpoint(service, content=content)

    assert dependencies["storage"].blobs[checkpoint.storage_ref] == content


def test_uses_content_storage_reference(service):
    content = b"runtime checkpoint state"
    digest = sha256(content).hexdigest()

    checkpoint = create_checkpoint(service, content=content)

    assert checkpoint.storage_ref == f"sha256:{digest}"


def test_preserves_checkpoint_metadata(service):
    checkpoint = create_checkpoint(
        service,
        metadata={
            "provider": "langgraph",
            "details": {"version": 1},
        },
    )

    assert checkpoint.metadata["provider"] == "langgraph"
    assert checkpoint.metadata["details"]["version"] == 1


def test_freezes_nested_checkpoint_metadata(service):
    checkpoint = create_checkpoint(
        service,
        metadata={"details": {"version": 1}},
    )

    with pytest.raises(TypeError):
        checkpoint.metadata["details"]["version"] = 2


def test_accepts_empty_content(service):
    checkpoint = create_checkpoint(service, content=b"")

    assert checkpoint.content_digest == sha256(b"").hexdigest()


def test_accepts_empty_metadata(service):
    checkpoint = create_checkpoint(service, metadata=None)

    assert dict(checkpoint.metadata) == {}


def test_rejects_unknown_execution_before_storing(service, dependencies):
    with pytest.raises(ValueError, match="Execution not found"):
        create_checkpoint(service, execution_id=ExecutionId("missing"))

    assert dependencies["storage"].blobs == {}
    assert dependencies["checkpoints"].saved == []


def test_rejects_unknown_attempt_before_storing(service, dependencies):
    with pytest.raises(ValueError, match="Attempt not found"):
        create_checkpoint(service, attempt_id=ExecutionAttemptId("missing"))

    assert dependencies["storage"].blobs == {}
    assert dependencies["checkpoints"].saved == []


def test_rejects_attempt_owned_by_another_execution(service, dependencies):
    dependencies["attempts"].attempts = [
        make_attempt(execution_id=ExecutionId("execution-2"))
    ]

    with pytest.raises(ValueError, match="does not belong"):
        create_checkpoint(service)

    assert dependencies["storage"].blobs == {}


def test_rejects_non_current_attempt(service, dependencies):
    dependencies["execution"] = make_execution(
        current_attempt_id=ExecutionAttemptId("attempt-2"),
    )
    dependencies["executions"].executions[EXECUTION_ID] = dependencies["execution"]

    with pytest.raises(ValueError, match="not the current attempt"):
        create_checkpoint(service)

    assert dependencies["storage"].blobs == {}


def test_rejects_execution_with_pending_status(service, dependencies):
    execution = make_execution(status=ExecutionStatus.PENDING)
    dependencies["executions"].executions[EXECUTION_ID] = execution

    with pytest.raises(ValueError, match="Execution is not active"):
        create_checkpoint(service)

    assert dependencies["storage"].blobs == {}


def test_rejects_execution_with_terminal_status(service, dependencies):
    execution = make_execution(status=ExecutionStatus.SUCCEEDED)
    dependencies["executions"].executions[EXECUTION_ID] = execution

    with pytest.raises(ValueError, match="Execution is not active"):
        create_checkpoint(service)

    assert dependencies["storage"].blobs == {}


def test_rejects_inactive_attempt(service, dependencies):
    dependencies["attempts"].attempts = [make_attempt(status=AttemptStatus.SUCCEEDED)]

    with pytest.raises(ValueError, match="Attempt is not active"):
        create_checkpoint(service)

    assert dependencies["storage"].blobs == {}


def test_accepts_suspended_execution_and_attempt(service, dependencies):
    execution = make_execution(status=ExecutionStatus.SUSPENDED)
    attempt = make_attempt(status=AttemptStatus.SUSPENDED)

    dependencies["executions"].executions[EXECUTION_ID] = execution
    dependencies["attempts"].attempts = [attempt]

    checkpoint = create_checkpoint(service)

    assert dependencies["checkpoints"].get(checkpoint.id) == checkpoint


def test_rejects_runtime_mismatch(service, dependencies):
    with pytest.raises(ValueError, match="runtime does not match"):
        create_checkpoint(service, runtime_id=RuntimeId("runtime-other"))

    assert dependencies["storage"].blobs == {}


def test_rejects_duplicate_checkpoint_id(service, dependencies):
    existing = make_checkpoint(
        checkpoint_id=CheckpointId("checkpoint-new"),
    )
    dependencies["checkpoints"].checkpoints[existing.id] = existing

    with pytest.raises(ValueError, match="already exists"):
        create_checkpoint(service)

    assert dependencies["storage"].blobs == {}
    assert dependencies["checkpoints"].saved == []


def test_rejects_checkpoint_when_content_storage_fails(service, dependencies):
    dependencies["storage"].fail_on_store = True

    with pytest.raises(OSError, match="content storage failed"):
        create_checkpoint(service)

    assert dependencies["checkpoints"].saved == []


def test_rolls_back_metadata_when_repository_save_fails(service, dependencies):
    dependencies["checkpoints"].fail_on_save = True

    with pytest.raises(RuntimeError, match="persistence failed"):
        create_checkpoint(service)

    assert dependencies["checkpoints"].saved == []
    assert dependencies["checkpoints"].checkpoints == {}
    assert dependencies["unit_of_work"].rollbacks == 1


def test_create_uses_two_transactions(service, dependencies):
    create_checkpoint(service)

    assert dependencies["unit_of_work"].commits == 2
    assert dependencies["unit_of_work"].rollbacks == 0


def test_restores_checkpoint_content(service, dependencies):
    content = b"runtime checkpoint state"
    checkpoint = create_checkpoint(service, content=content)

    restored = service.restore(
        checkpoint.id,
        EXECUTION_ID,
        ATTEMPT_ID,
        RUNTIME_ID,
    )

    assert restored == content


def test_restore_verifies_content_digest(service, dependencies):
    content = b"runtime checkpoint state"
    checkpoint = create_checkpoint(service, content=content)

    dependencies["storage"].blobs[checkpoint.storage_ref] = b"corrupted content"

    with pytest.raises(ValueError, match="digest does not match"):
        service.restore(
            checkpoint.id,
            EXECUTION_ID,
            ATTEMPT_ID,
            RUNTIME_ID,
        )


def test_restore_rejects_unknown_checkpoint(service):
    with pytest.raises(ValueError, match="Checkpoint not found"):
        service.restore(
            CheckpointId("missing"),
            EXECUTION_ID,
            ATTEMPT_ID,
            RUNTIME_ID,
        )


@pytest.mark.parametrize(
    ("execution_id", "attempt_id", "runtime_id"),
    [
        (ExecutionId("execution-other"), ATTEMPT_ID, RUNTIME_ID),
        (EXECUTION_ID, ExecutionAttemptId("attempt-other"), RUNTIME_ID),
        (EXECUTION_ID, ATTEMPT_ID, RuntimeId("runtime-other")),
    ],
)
def test_restore_rejects_scope_mismatch(
    service,
    execution_id,
    attempt_id,
    runtime_id,
):
    checkpoint = create_checkpoint(service)

    with pytest.raises(ValueError, match="scope does not match"):
        service.restore(
            checkpoint.id,
            execution_id,
            attempt_id,
            runtime_id,
        )


def test_restore_rejects_runtime_no_longer_matching_execution(
    service,
    dependencies,
):
    checkpoint = create_checkpoint(service)

    dependencies["executions"].executions[EXECUTION_ID] = make_execution(
        runtime_id=RuntimeId("runtime-other"),
    )

    with pytest.raises(ValueError, match="runtime does not match"):
        service.restore(
            checkpoint.id,
            EXECUTION_ID,
            ATTEMPT_ID,
            RUNTIME_ID,
        )


def test_restore_allows_terminal_execution_and_attempt(
    service,
    dependencies,
):
    checkpoint = create_checkpoint(service)

    dependencies["executions"].executions[EXECUTION_ID] = make_execution(
        status=ExecutionStatus.SUCCEEDED,
    )
    dependencies["attempts"].attempts = [make_attempt(status=AttemptStatus.SUCCEEDED)]

    restored = service.restore(
        checkpoint.id,
        EXECUTION_ID,
        ATTEMPT_ID,
        RUNTIME_ID,
    )

    assert restored == b"runtime checkpoint state"


def test_restore_propagates_content_storage_read_failure(
    service,
    dependencies,
):
    checkpoint = create_checkpoint(service)
    dependencies["storage"].fail_on_read = True

    with pytest.raises(OSError, match="content read failed"):
        service.restore(
            checkpoint.id,
            EXECUTION_ID,
            ATTEMPT_ID,
            RUNTIME_ID,
        )


def test_restore_fails_when_content_is_missing(service, dependencies):
    checkpoint = create_checkpoint(service)
    dependencies["storage"].blobs.pop(checkpoint.storage_ref)

    with pytest.raises(FileNotFoundError):
        service.restore(
            checkpoint.id,
            EXECUTION_ID,
            ATTEMPT_ID,
            RUNTIME_ID,
        )


def test_lists_checkpoints_by_attempt(service, dependencies):
    first = create_checkpoint(
        service,
        checkpoint_id=CheckpointId("checkpoint-a"),
    )
    second = create_checkpoint(
        service,
        checkpoint_id=CheckpointId("checkpoint-b"),
    )

    result = service.list_by_attempt(ATTEMPT_ID)

    assert result == [first, second]


def test_list_by_attempt_excludes_other_attempts(service, dependencies):
    checkpoint = create_checkpoint(service)

    other = make_checkpoint(
        checkpoint_id=CheckpointId("checkpoint-other"),
        attempt_id=ExecutionAttemptId("attempt-other"),
    )
    dependencies["checkpoints"].checkpoints[other.id] = other

    result = service.list_by_attempt(ATTEMPT_ID)

    assert result == [checkpoint]


def test_list_by_attempt_returns_empty_list_when_none_exist(service):
    assert service.list_by_attempt(ATTEMPT_ID) == []


def test_list_by_attempt_uses_unit_of_work(service, dependencies):
    service.list_by_attempt(ATTEMPT_ID)

    assert dependencies["unit_of_work"].commits == 1
