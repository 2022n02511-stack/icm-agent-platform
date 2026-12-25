"""Tests for task registration application service."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest

from icm_platform.domain.primitives import TaskId, TaskRevisionId
from icm_platform.domain.tasks import Task, TaskRevision

CREATED_AT = datetime(2026, 12, 26, tzinfo=UTC)


def make_revision(**overrides: object) -> TaskRevision:
    values: dict[str, object] = {
        "id": TaskRevisionId("task-revision-1"),
        "task_id": TaskId("task-1"),
        "revision_number": 1,
        "name": "Research Task",
        "instructions": "Research the supplied topic and summarize findings.",
        "constraints": ("Use reliable sources.",),
        "created_at": CREATED_AT,
    }
    values.update(overrides)
    return TaskRevision(**values)


class InMemoryTaskRepository:
    def __init__(self) -> None:
        self.items: dict[TaskId, Task] = {}
        self.revisions: dict[TaskRevisionId, TaskRevision] = {}

    def get(self, task_id: TaskId) -> Task | None:
        return self.items.get(task_id)

    def save(self, task: Task) -> None:
        self.items[task.id] = task

    def get_revision(self, revision_id: TaskRevisionId) -> TaskRevision | None:
        return self.revisions.get(revision_id)

    def save_revision(self, revision: TaskRevision) -> None:
        if revision.id in self.revisions:
            raise ValueError("Task revision already exists.")
        self.revisions[revision.id] = revision

    def list_revisions(self, task_id: TaskId) -> list[TaskRevision]:
        return sorted(
            (
                revision
                for revision in self.revisions.values()
                if revision.task_id == task_id
            ),
            key=lambda revision: revision.revision_number,
        )


class InMemoryUnitOfWork:
    def __init__(self, repository: InMemoryTaskRepository) -> None:
        self.repository = repository
        self.commits = 0
        self.rollbacks = 0

    @contextmanager
    def __call__(self) -> Iterator[None]:
        items = self.repository.items.copy()
        revisions = self.repository.revisions.copy()

        try:
            yield
        except Exception:
            self.repository.items = items
            self.repository.revisions = revisions
            self.rollbacks += 1
            raise
        else:
            self.commits += 1


@pytest.fixture
def application():
    from icm_platform.application.task_registration import (
        TaskRegistrationApplicationService,
    )

    repository = InMemoryTaskRepository()
    unit_of_work = InMemoryUnitOfWork(repository)
    service = TaskRegistrationApplicationService(repository, unit_of_work)
    return service, repository, unit_of_work


def test_registers_task_with_initial_revision(application) -> None:
    service, repository, unit_of_work = application
    revision = make_revision()

    task = service.register(TaskId("task-1"), revision, CREATED_AT)

    assert task == repository.get(task.id)
    assert task.current_revision_id == revision.id
    assert repository.get_revision(revision.id) == revision
    assert repository.list_revisions(task.id) == [revision]
    assert unit_of_work.commits == 1


def test_rejects_duplicate_task_identity(application) -> None:
    service, repository, unit_of_work = application
    revision = make_revision()
    service.register(TaskId("task-1"), revision, CREATED_AT)

    with pytest.raises(ValueError, match="already exists"):
        service.register(TaskId("task-1"), revision, CREATED_AT)

    assert len(repository.items) == 1
    assert len(repository.revisions) == 1
    assert unit_of_work.rollbacks == 1


def test_rejects_initial_revision_for_another_task(application) -> None:
    service, repository, unit_of_work = application
    revision = make_revision(task_id=TaskId("another-task"))

    with pytest.raises(ValueError, match="does not belong"):
        service.register(TaskId("task-1"), revision, CREATED_AT)

    assert repository.items == {}
    assert repository.revisions == {}
    assert unit_of_work.rollbacks == 1


def test_rejects_noninitial_revision_number_during_registration(application) -> None:
    service, repository, unit_of_work = application
    revision = make_revision(revision_number=2)

    with pytest.raises(ValueError, match="must be 1"):
        service.register(TaskId("task-1"), revision, CREATED_AT)

    assert repository.items == {}
    assert repository.revisions == {}
    assert unit_of_work.rollbacks == 1


def test_creates_next_revision_and_updates_current_pointer(application) -> None:
    service, repository, unit_of_work = application
    first = make_revision()
    service.register(TaskId("task-1"), first, CREATED_AT)

    second = make_revision(
        id=TaskRevisionId("task-revision-2"),
        revision_number=2,
        name="Research Task v2",
        instructions="Research the topic and produce a revised summary.",
    )

    updated = service.create_revision(second)

    assert updated.current_revision_id == second.id
    assert repository.get_revision(first.id) == first
    assert repository.get_revision(second.id) == second
    assert [item.revision_number for item in repository.list_revisions(updated.id)] == [
        1,
        2,
    ]
    assert unit_of_work.commits == 2


def test_rejects_nonsequential_revision_number(application) -> None:
    service, repository, unit_of_work = application
    first = make_revision()
    service.register(TaskId("task-1"), first, CREATED_AT)

    second = make_revision(
        id=TaskRevisionId("task-revision-2"),
        revision_number=3,
    )

    with pytest.raises(ValueError, match="next revision number"):
        service.create_revision(second)

    assert repository.get(TaskId("task-1")).current_revision_id == first.id
    assert len(repository.revisions) == 1
    assert unit_of_work.rollbacks == 1


def test_rejects_revision_for_unknown_task(application) -> None:
    service, repository, unit_of_work = application

    with pytest.raises(ValueError, match="Task not found"):
        service.create_revision(make_revision())

    assert repository.items == {}
    assert repository.revisions == {}
    assert unit_of_work.rollbacks == 1


def test_rejects_revision_belonging_to_another_task(application) -> None:
    service, repository, unit_of_work = application
    first = make_revision()
    service.register(TaskId("task-1"), first, CREATED_AT)

    second = make_revision(
        id=TaskRevisionId("task-revision-2"),
        task_id=TaskId("another-task"),
        revision_number=2,
    )

    with pytest.raises(ValueError, match="Task not found"):
        service.create_revision(second)

    assert len(repository.revisions) == 1
    assert unit_of_work.rollbacks == 1


def test_retrieves_task_and_revision(application) -> None:
    service, _, _ = application
    revision = make_revision()
    task = service.register(TaskId("task-1"), revision, CREATED_AT)

    assert service.get(task.id) == task
    assert service.get_revision(revision.id) == revision
    assert service.get(TaskId("missing")) is None
    assert service.get_revision(TaskRevisionId("missing")) is None
