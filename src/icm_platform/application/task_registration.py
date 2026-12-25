"""Application service for task registration and revision management."""

from collections.abc import Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Protocol

from icm_platform.domain.primitives import TaskId, TaskRevisionId
from icm_platform.domain.tasks import Task, TaskRevision


class TaskRepository(Protocol):
    """Persistence interface for tasks."""

    def get(self, task_id: TaskId) -> Task | None:
        """Retrieve a task by identity."""

    def save(self, task: Task) -> None:
        """Persist a task identity."""

    def get_revision(self, revision_id: TaskRevisionId) -> TaskRevision | None:
        """Retrieve a task revision."""

    def save_revision(self, revision: TaskRevision) -> None:
        """Insert an immutable task revision."""

    def list_revisions(self, task_id: TaskId) -> Sequence[TaskRevision]:
        """List revisions belonging to a task."""


class UnitOfWork(Protocol):
    """Transaction boundary for atomic application operations."""

    def __call__(self) -> AbstractContextManager[None]:
        """Return a transaction context manager."""


class TaskRegistrationApplicationService:
    """Coordinate task registration and revision persistence."""

    def __init__(
        self,
        repository: TaskRepository,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._repository = repository
        self._unit_of_work = unit_of_work

    def register(
        self,
        task_id: TaskId,
        revision: TaskRevision,
        created_at: datetime,
    ) -> Task:
        """Register a task and its initial revision atomically."""
        with self._unit_of_work():
            if self._repository.get(task_id) is not None:
                raise ValueError(f"Task already exists: {task_id}")

            if revision.task_id != task_id:
                raise ValueError("Initial revision does not belong to this task.")

            if revision.revision_number != 1:
                raise ValueError("Initial task revision number must be 1.")

            task = Task(
                id=task_id,
                created_at=created_at,
                current_revision_id=revision.id,
            )
            self._repository.save(task)
            self._repository.save_revision(revision)
            return task

    def create_revision(self, revision: TaskRevision) -> Task:
        """Append a revision and update the current pointer atomically."""
        with self._unit_of_work():
            task = self._repository.get(revision.task_id)
            if task is None:
                raise ValueError(f"Task not found: {revision.task_id}")

            revisions = self._repository.list_revisions(task.id)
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

            updated_task = task.model_copy(update={"current_revision_id": revision.id})
            self._repository.save(updated_task)
            return updated_task

    def get(self, task_id: TaskId) -> Task | None:
        """Retrieve a task by identity."""
        with self._unit_of_work():
            return self._repository.get(task_id)

    def get_revision(
        self,
        revision_id: TaskRevisionId,
    ) -> TaskRevision | None:
        """Retrieve an exact task revision."""
        with self._unit_of_work():
            return self._repository.get_revision(revision_id)
