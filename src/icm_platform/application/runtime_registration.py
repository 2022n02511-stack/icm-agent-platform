"""Application service for runtime registration and revision management."""

from collections.abc import Sequence
from contextlib import AbstractContextManager
from typing import Protocol

from icm_platform.domain.primitives import RuntimeId, RuntimeRevisionId, Timestamp
from icm_platform.domain.runtimes import Runtime, RuntimeRevision, RuntimeStatus


class RuntimeRepository(Protocol):
    """Persistence contract for runtimes."""

    def get(self, runtime_id: RuntimeId) -> Runtime | None:
        """Retrieve a runtime by identity."""

    def save(self, runtime: Runtime) -> None:
        """Persist a runtime identity."""

    def get_revision(self, revision_id: RuntimeRevisionId) -> RuntimeRevision | None:
        """Retrieve an exact runtime revision."""

    def save_revision(self, revision: RuntimeRevision) -> None:
        """Insert an immutable runtime revision."""

    def list_revisions(self, runtime_id: RuntimeId) -> Sequence[RuntimeRevision]:
        """List revisions belonging to a runtime."""


class UnitOfWork(Protocol):
    """Transaction boundary for atomic application operations."""

    def __call__(self) -> AbstractContextManager[None]:
        """Return a transaction context manager."""


class RuntimeRegistrationApplicationService:
    """Coordinate runtime registration and immutable revision persistence."""

    def __init__(
        self,
        repository: RuntimeRepository,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._repository = repository
        self._unit_of_work = unit_of_work

    def register(
        self,
        runtime_id: RuntimeId,
        revision: RuntimeRevision,
        created_at: Timestamp,
    ) -> Runtime:
        """Register a runtime and its initial revision atomically."""
        with self._unit_of_work():
            if self._repository.get(runtime_id) is not None:
                raise ValueError(f"Runtime already exists: {runtime_id}")

            if revision.runtime_id != runtime_id:
                raise ValueError("Initial revision does not belong to this runtime.")

            if revision.revision_number != 1:
                raise ValueError("Initial runtime revision number must be 1.")

            if self._repository.get_revision(revision.id) is not None:
                raise ValueError(f"Runtime revision already exists: {revision.id}")

            runtime = Runtime(
                id=runtime_id,
                created_at=created_at,
                current_revision_id=revision.id,
            )
            self._repository.save(runtime)
            self._repository.save_revision(revision)
            return runtime

    def create_revision(self, revision: RuntimeRevision) -> Runtime:
        """Append a revision and update the current pointer atomically."""
        with self._unit_of_work():
            runtime = self._repository.get(revision.runtime_id)
            if runtime is None:
                raise ValueError(f"Runtime not found: {revision.runtime_id}")

            if runtime.status == RuntimeStatus.ARCHIVED:
                raise ValueError(
                    f"Cannot create a revision for archived runtime: {runtime.id}"
                )

            if self._repository.get_revision(revision.id) is not None:
                raise ValueError(f"Runtime revision already exists: {revision.id}")

            revisions = self._repository.list_revisions(runtime.id)
            next_number = (
                max(
                    (item.revision_number for item in revisions),
                    default=0,
                )
                + 1
            )

            if revision.revision_number != next_number:
                raise ValueError(
                    f"Expected next revision number {next_number}, "
                    f"received {revision.revision_number}."
                )

            self._repository.save_revision(revision)

            updated_runtime = runtime.model_copy(
                update={"current_revision_id": revision.id}
            )
            self._repository.save(updated_runtime)
            return updated_runtime

    def get(self, runtime_id: RuntimeId) -> Runtime | None:
        """Retrieve a runtime by identity."""
        with self._unit_of_work():
            return self._repository.get(runtime_id)

    def get_revision(
        self,
        revision_id: RuntimeRevisionId,
    ) -> RuntimeRevision | None:
        """Retrieve an exact runtime revision."""
        with self._unit_of_work():
            return self._repository.get_revision(revision_id)
