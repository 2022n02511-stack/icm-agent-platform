"""Application service for storing execution artifacts."""

from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from hashlib import sha256
from typing import Protocol

from icm_platform.domain.artifacts import Artifact
from icm_platform.domain.executions import Execution, ExecutionAttempt
from icm_platform.domain.primitives import (
    ArtifactId,
    ExecutionAttemptId,
    ExecutionId,
    FrozenObject,
    freeze_json,
)


class ExecutionRepository(Protocol):
    def get(self, execution_id: ExecutionId) -> Execution | None: ...


class ExecutionAttemptRepository(Protocol):
    def list_by_execution(
        self,
        execution_id: ExecutionId,
    ) -> Sequence[ExecutionAttempt]: ...


class ArtifactRepository(Protocol):
    def get(self, artifact_id: ArtifactId) -> Artifact | None: ...

    def save(self, artifact: Artifact) -> None: ...


class ContentStorage(Protocol):
    def store(self, content: bytes) -> str: ...


class UnitOfWork(Protocol):
    def __call__(self) -> AbstractContextManager[None]: ...


class ArtifactStorageApplicationService:
    """Validate artifact provenance, store content, and persist metadata."""

    def __init__(
        self,
        execution_repository: ExecutionRepository,
        attempt_repository: ExecutionAttemptRepository,
        artifact_repository: ArtifactRepository,
        content_storage: ContentStorage,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._execution_repository = execution_repository
        self._attempt_repository = attempt_repository
        self._artifact_repository = artifact_repository
        self._content_storage = content_storage
        self._unit_of_work = unit_of_work

    def create(
        self,
        artifact_id: ArtifactId,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
        name: str,
        media_type: str,
        content: bytes,
        created_at: datetime,
        supersedes_artifact_id: ArtifactId | None = None,
        metadata: Mapping[str, object] | None = None,
    ) -> Artifact:
        """Store content and persist its immutable artifact metadata."""

        with self._unit_of_work():
            self._validate_provenance(
                artifact_id,
                execution_id,
                attempt_id,
                supersedes_artifact_id,
            )

        content_digest = sha256(content).hexdigest()
        storage_ref = self._content_storage.store(content)

        frozen_metadata = freeze_json(metadata or {})
        if not isinstance(frozen_metadata, FrozenObject):
            raise TypeError("Artifact metadata must be a JSON object.")

        artifact = Artifact(
            id=artifact_id,
            execution_id=execution_id,
            attempt_id=attempt_id,
            name=name,
            media_type=media_type,
            content_digest=content_digest,
            size_bytes=len(content),
            storage_ref=storage_ref,
            created_at=created_at,
            supersedes_artifact_id=supersedes_artifact_id,
            metadata=frozen_metadata,
        )

        with self._unit_of_work():
            self._validate_provenance(
                artifact_id,
                execution_id,
                attempt_id,
                supersedes_artifact_id,
            )
            self._artifact_repository.save(artifact)

        return artifact

    def _validate_provenance(
        self,
        artifact_id: ArtifactId,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
        supersedes_artifact_id: ArtifactId | None,
    ) -> None:
        if self._execution_repository.get(execution_id) is None:
            raise ValueError(f"Execution not found: {execution_id}")

        attempts = self._attempt_repository.list_by_execution(execution_id)
        if not any(attempt.id == attempt_id for attempt in attempts):
            raise ValueError(
                f"Attempt not found or does not belong to execution: {attempt_id}"
            )

        if self._artifact_repository.get(artifact_id) is not None:
            raise ValueError(f"Artifact already exists: {artifact_id}")

        if supersedes_artifact_id is None:
            return

        if supersedes_artifact_id == artifact_id:
            raise ValueError("An artifact cannot supersede itself.")

        superseded = self._artifact_repository.get(supersedes_artifact_id)
        if superseded is None:
            raise ValueError(f"Superseded artifact not found: {supersedes_artifact_id}")

        if superseded.execution_id != execution_id:
            raise ValueError("Superseded artifact must belong to the same execution.")
