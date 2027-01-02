"""Application service for storing and restoring runtime checkpoints."""

from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from hashlib import sha256
from typing import Protocol

from icm_platform.domain.checkpoints import Checkpoint
from icm_platform.domain.executions import (
    AttemptStatus,
    Execution,
    ExecutionAttempt,
    ExecutionStatus,
)
from icm_platform.domain.primitives import (
    CheckpointId,
    ExecutionAttemptId,
    ExecutionId,
    FrozenObject,
    RuntimeId,
    freeze_json,
)


class CheckpointRepository(Protocol):
    """Persistence contract for immutable checkpoint metadata."""

    def get(self, checkpoint_id: CheckpointId) -> Checkpoint | None: ...

    def save(self, checkpoint: Checkpoint) -> None: ...

    def list_by_attempt(
        self,
        attempt_id: ExecutionAttemptId,
    ) -> list[Checkpoint]: ...


class ExecutionRepository(Protocol):
    def get(self, execution_id: ExecutionId) -> Execution | None: ...


class ExecutionAttemptRepository(Protocol):
    def list_by_execution(
        self,
        execution_id: ExecutionId,
    ) -> Sequence[ExecutionAttempt]: ...


class ContentStorage(Protocol):
    """Store and retrieve opaque checkpoint content."""

    def store(self, content: bytes) -> str: ...

    def read(self, storage_ref: str) -> bytes: ...


class UnitOfWork(Protocol):
    def __call__(self) -> AbstractContextManager[None]: ...


class CheckpointStorageApplicationService:
    """Persist checkpoint metadata and opaque runtime-owned state."""

    def __init__(
        self,
        checkpoint_repository: CheckpointRepository,
        execution_repository: ExecutionRepository,
        attempt_repository: ExecutionAttemptRepository,
        content_storage: ContentStorage,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._checkpoint_repository = checkpoint_repository
        self._execution_repository = execution_repository
        self._attempt_repository = attempt_repository
        self._content_storage = content_storage
        self._unit_of_work = unit_of_work

    def create(
        self,
        checkpoint_id: CheckpointId,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
        runtime_id: RuntimeId,
        content: bytes,
        created_at: datetime,
        metadata: Mapping[str, object] | None = None,
    ) -> Checkpoint:
        """Store opaque runtime state and persist its immutable metadata."""

        with self._unit_of_work():
            self._validate_provenance(
                execution_id,
                attempt_id,
                runtime_id,
            )

            if self._checkpoint_repository.get(checkpoint_id) is not None:
                raise ValueError(f"Checkpoint already exists: {checkpoint_id}")

        storage_ref = self._content_storage.store(content)
        content_digest = sha256(content).hexdigest()

        frozen_metadata = freeze_json(metadata or {})
        if not isinstance(frozen_metadata, FrozenObject):
            raise TypeError("Checkpoint metadata must be a JSON object.")

        checkpoint = Checkpoint(
            id=checkpoint_id,
            execution_id=execution_id,
            attempt_id=attempt_id,
            runtime_id=runtime_id,
            created_at=created_at,
            storage_ref=storage_ref,
            content_digest=content_digest,
            metadata=frozen_metadata,
        )

        with self._unit_of_work():
            self._validate_provenance(
                execution_id,
                attempt_id,
                runtime_id,
            )

            if self._checkpoint_repository.get(checkpoint_id) is not None:
                raise ValueError(f"Checkpoint already exists: {checkpoint_id}")

            self._checkpoint_repository.save(checkpoint)

        return checkpoint

    def restore(
        self,
        checkpoint_id: CheckpointId,
        expected_execution_id: ExecutionId,
        expected_attempt_id: ExecutionAttemptId,
        expected_runtime_id: RuntimeId,
    ) -> bytes:
        """Restore opaque state after validating its complete execution scope."""

        with self._unit_of_work():
            checkpoint = self._checkpoint_repository.get(checkpoint_id)

            if checkpoint is None:
                raise ValueError(f"Checkpoint not found: {checkpoint_id}")

            if (
                checkpoint.execution_id != expected_execution_id
                or checkpoint.attempt_id != expected_attempt_id
                or checkpoint.runtime_id != expected_runtime_id
            ):
                raise ValueError("Checkpoint scope does not match.")

            self._validate_provenance(
                expected_execution_id,
                expected_attempt_id,
                expected_runtime_id,
                require_active=False,
            )

        content = self._content_storage.read(checkpoint.storage_ref)

        if sha256(content).hexdigest() != checkpoint.content_digest:
            raise ValueError("Checkpoint content digest does not match.")

        return content

    def list_by_attempt(
        self,
        attempt_id: ExecutionAttemptId,
    ) -> list[Checkpoint]:
        """List checkpoints belonging to an execution attempt."""
        with self._unit_of_work():
            return self._checkpoint_repository.list_by_attempt(attempt_id)

    def _validate_provenance(
        self,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
        runtime_id: RuntimeId,
        *,
        require_active: bool = True,
    ) -> None:
        execution = self._execution_repository.get(execution_id)

        if execution is None:
            raise ValueError(f"Execution not found: {execution_id}")

        if execution.request.runtime_id != runtime_id:
            raise ValueError("Checkpoint runtime does not match execution runtime.")

        attempts = self._attempt_repository.list_by_execution(execution_id)
        attempt = next(
            (item for item in attempts if item.id == attempt_id),
            None,
        )

        if attempt is None:
            raise ValueError(
                f"Attempt not found or does not belong to execution: {attempt_id}"
            )

        if require_active:
            if execution.current_attempt_id != attempt_id:
                raise ValueError("Checkpoint attempt is not the current attempt.")

            if execution.status not in {
                ExecutionStatus.RUNNING,
                ExecutionStatus.SUSPENDED,
            }:
                raise ValueError("Execution is not active.")

            if attempt.status not in {
                AttemptStatus.RUNNING,
                AttemptStatus.SUSPENDED,
            }:
                raise ValueError("Attempt is not active.")
