"""Tests for artifact storage application service."""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256

import pytest

from icm_platform.domain.artifacts import Artifact
from icm_platform.domain.executions import (
    AttemptStatus,
    Execution,
    ExecutionAttempt,
    ExecutionRequest,
)
from icm_platform.domain.primitives import (
    ArtifactId,
    ExecutionAttemptId,
    ExecutionId,
    PrincipalId,
)

CREATED_AT = datetime(2026, 12, 26, tzinfo=UTC)
EXECUTION_ID = ExecutionId("execution-1")
ATTEMPT_ID = ExecutionAttemptId("attempt-1")
ARTIFACT_ID = ArtifactId("artifact-1")


def make_execution(execution_id: ExecutionId = EXECUTION_ID) -> Execution:
    request = ExecutionRequest.model_validate(
        {
            "agent_revision_id": "agent-revision-1",
            "task_revision_id": "task-revision-1",
            "runtime_id": "runtime-1",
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
    )


def make_attempt(
    attempt_id: ExecutionAttemptId = ATTEMPT_ID,
    execution_id: ExecutionId = EXECUTION_ID,
) -> ExecutionAttempt:
    return ExecutionAttempt(
        id=attempt_id,
        execution_id=execution_id,
        attempt_number=1,
        status=AttemptStatus.SUCCEEDED,
        created_at=CREATED_AT,
        started_at=CREATED_AT,
        finished_at=CREATED_AT,
    )


def make_artifact(
    artifact_id: ArtifactId = ARTIFACT_ID,
    execution_id: ExecutionId = EXECUTION_ID,
    attempt_id: ExecutionAttemptId = ATTEMPT_ID,
) -> Artifact:
    content = b"previous artifact"
    digest = sha256(content).hexdigest()
    return Artifact(
        id=artifact_id,
        execution_id=execution_id,
        attempt_id=attempt_id,
        name="previous.txt",
        media_type="text/plain",
        content_digest=digest,
        size_bytes=len(content),
        storage_ref=f"sha256:{digest}",
        created_at=CREATED_AT,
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


class FakeArtifactRepository:
    def __init__(self, artifacts: Sequence[Artifact] = ()) -> None:
        self.artifacts = {artifact.id: artifact for artifact in artifacts}
        self.saved: list[Artifact] = []
        self.fail_on_save = False

    def get(self, artifact_id: ArtifactId) -> Artifact | None:
        return self.artifacts.get(artifact_id)

    def save(self, artifact: Artifact) -> None:
        if self.fail_on_save:
            raise RuntimeError("Artifact persistence failed.")
        if artifact.id in self.artifacts:
            raise ValueError("Artifact already exists.")
        self.artifacts[artifact.id] = artifact
        self.saved.append(artifact)


class FakeContentStorage:
    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}
        self.fail = False

    def store(self, content: bytes) -> str:
        if self.fail:
            raise OSError("Content storage failed.")
        digest = sha256(content).hexdigest()
        reference = f"sha256:{digest}"
        self.blobs.setdefault(reference, content)
        return reference


class FakeUnitOfWork:
    def __init__(self, repository: FakeArtifactRepository) -> None:
        self.repository = repository
        self.commits = 0
        self.rollbacks = 0

    @contextmanager
    def __call__(self) -> Iterator[None]:
        artifacts = self.repository.artifacts.copy()
        saved = self.repository.saved.copy()

        try:
            yield
        except Exception:
            self.repository.artifacts = artifacts
            self.repository.saved = saved
            self.rollbacks += 1
            raise
        else:
            self.commits += 1


@pytest.fixture
def dependencies():
    execution = make_execution()
    attempt = make_attempt()
    previous = make_artifact()

    executions = FakeExecutionRepository([execution])
    attempts = FakeAttemptRepository([attempt])
    artifacts = FakeArtifactRepository([previous])
    storage = FakeContentStorage()
    unit_of_work = FakeUnitOfWork(artifacts)

    return {
        "execution": execution,
        "attempt": attempt,
        "previous": previous,
        "executions": executions,
        "attempts": attempts,
        "artifacts": artifacts,
        "storage": storage,
        "unit_of_work": unit_of_work,
    }


@pytest.fixture
def service(dependencies):
    from icm_platform.application.artifact_storage import (
        ArtifactStorageApplicationService,
    )

    return ArtifactStorageApplicationService(
        execution_repository=dependencies["executions"],
        attempt_repository=dependencies["attempts"],
        artifact_repository=dependencies["artifacts"],
        content_storage=dependencies["storage"],
        unit_of_work=dependencies["unit_of_work"],
    )


def create_artifact(service, **overrides):
    values = {
        "artifact_id": ArtifactId("artifact-new"),
        "execution_id": EXECUTION_ID,
        "attempt_id": ATTEMPT_ID,
        "name": "report.txt",
        "media_type": "text/plain",
        "content": b"generated report",
        "created_at": CREATED_AT,
    }
    values.update(overrides)
    return service.create(**values)


def test_creates_and_persists_artifact(service, dependencies):
    artifact = create_artifact(service)

    assert artifact.id == ArtifactId("artifact-new")
    assert artifact.execution_id == EXECUTION_ID
    assert artifact.attempt_id == ATTEMPT_ID
    assert artifact.name == "report.txt"
    assert dependencies["artifacts"].get(artifact.id) == artifact
    assert dependencies["artifacts"].saved == [artifact]


def test_calculates_content_digest_and_size(service):
    content = b"generated report"

    artifact = create_artifact(service, content=content)

    assert artifact.content_digest == sha256(content).hexdigest()
    assert artifact.size_bytes == len(content)
    assert artifact.storage_ref == f"sha256:{artifact.content_digest}"


def test_stores_exact_content(service, dependencies):
    content = b"\x00binary content\xff"

    artifact = create_artifact(service, content=content)

    assert dependencies["storage"].blobs[artifact.storage_ref] == content


def test_accepts_empty_content(service):
    artifact = create_artifact(service, content=b"")

    assert artifact.content_digest == sha256(b"").hexdigest()
    assert artifact.size_bytes == 0


def test_preserves_metadata(service):
    artifact = create_artifact(
        service,
        metadata={"provider": "test", "details": {"version": 1}},
    )

    assert artifact.metadata["provider"] == "test"
    assert artifact.metadata["details"]["version"] == 1


def test_rejects_unknown_execution_before_storing(service, dependencies):
    with pytest.raises(ValueError, match="Execution not found"):
        create_artifact(service, execution_id=ExecutionId("missing"))

    assert dependencies["storage"].blobs == {}
    assert dependencies["artifacts"].saved == []


def test_rejects_unknown_attempt_before_storing(service, dependencies):
    with pytest.raises(ValueError, match="Attempt not found"):
        create_artifact(service, attempt_id=ExecutionAttemptId("missing"))

    assert dependencies["storage"].blobs == {}
    assert dependencies["artifacts"].saved == []


def test_rejects_attempt_owned_by_another_execution(service, dependencies):
    dependencies["attempts"].attempts = [
        make_attempt(execution_id=ExecutionId("execution-2"))
    ]

    with pytest.raises(ValueError, match="does not belong"):
        create_artifact(service)

    assert dependencies["storage"].blobs == {}


def test_rejects_missing_superseded_artifact(service, dependencies):
    with pytest.raises(ValueError, match="Superseded artifact not found"):
        create_artifact(
            service,
            supersedes_artifact_id=ArtifactId("missing"),
        )

    assert dependencies["storage"].blobs == {}


def test_rejects_superseded_artifact_from_another_execution(
    service,
    dependencies,
):
    other_execution_artifact = make_artifact(
        artifact_id=ArtifactId("artifact-other"),
        execution_id=ExecutionId("execution-2"),
    )
    dependencies["artifacts"].artifacts[other_execution_artifact.id] = (
        other_execution_artifact
    )

    with pytest.raises(ValueError, match="same execution"):
        create_artifact(
            service,
            supersedes_artifact_id=other_execution_artifact.id,
        )

    assert dependencies["storage"].blobs == {}


def test_accepts_superseded_artifact_from_another_attempt(service, dependencies):
    previous = dependencies["previous"]
    other_attempt_artifact = previous.model_copy(
        update={
            "id": ArtifactId("artifact-earlier"),
            "attempt_id": ExecutionAttemptId("attempt-earlier"),
        }
    )
    dependencies["artifacts"].artifacts[other_attempt_artifact.id] = (
        other_attempt_artifact
    )

    artifact = create_artifact(
        service,
        supersedes_artifact_id=other_attempt_artifact.id,
    )

    assert artifact.supersedes_artifact_id == other_attempt_artifact.id


def test_storage_failure_does_not_persist_metadata(service, dependencies):
    dependencies["storage"].fail = True

    with pytest.raises(OSError, match="Content storage failed"):
        create_artifact(service)

    assert dependencies["artifacts"].saved == []


def test_persistence_failure_rolls_back_metadata(service, dependencies):
    dependencies["artifacts"].fail_on_save = True

    with pytest.raises(RuntimeError, match="Artifact persistence failed"):
        create_artifact(service)

    assert ArtifactId("artifact-new") not in dependencies["artifacts"].artifacts
    assert dependencies["artifacts"].saved == []
    assert dependencies["unit_of_work"].rollbacks == 1


def test_returns_artifact_with_frozen_metadata(service):
    artifact = create_artifact(
        service,
        metadata={"nested": {"enabled": True}},
    )

    with pytest.raises(TypeError):
        artifact.metadata["new"] = "value"
