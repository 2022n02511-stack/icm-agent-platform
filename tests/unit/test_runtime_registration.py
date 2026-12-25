"""Tests for runtime registration application service."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest

from icm_platform.domain.primitives import RuntimeId, RuntimeRevisionId
from icm_platform.domain.runtimes import (
    Runtime,
    RuntimeRevision,
    RuntimeStatus,
)

CREATED_AT = datetime(2026, 12, 26, tzinfo=UTC)


def make_revision(**overrides: object) -> RuntimeRevision:
    values: dict[str, object] = {
        "id": RuntimeRevisionId("runtime-revision-1"),
        "runtime_id": RuntimeId("runtime-1"),
        "revision_number": 1,
        "adapter_name": "langgraph",
        "adapter_version": "1.0.0",
        "configuration": {"recursion_limit": 25},
        "created_at": CREATED_AT,
    }
    values.update(overrides)
    return RuntimeRevision(**values)


class InMemoryRuntimeRepository:
    def __init__(self) -> None:
        self.items: dict[RuntimeId, Runtime] = {}
        self.revisions: dict[RuntimeRevisionId, RuntimeRevision] = {}

    def get(self, runtime_id: RuntimeId) -> Runtime | None:
        return self.items.get(runtime_id)

    def save(self, runtime: Runtime) -> None:
        self.items[runtime.id] = runtime

    def get_revision(
        self,
        revision_id: RuntimeRevisionId,
    ) -> RuntimeRevision | None:
        return self.revisions.get(revision_id)

    def save_revision(self, revision: RuntimeRevision) -> None:
        if revision.id in self.revisions:
            raise ValueError("Runtime revision already exists.")
        self.revisions[revision.id] = revision

    def list_revisions(self, runtime_id: RuntimeId) -> list[RuntimeRevision]:
        return sorted(
            (
                revision
                for revision in self.revisions.values()
                if revision.runtime_id == runtime_id
            ),
            key=lambda revision: revision.revision_number,
        )


class InMemoryUnitOfWork:
    def __init__(self, repository: InMemoryRuntimeRepository) -> None:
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
    from icm_platform.application.runtime_registration import (
        RuntimeRegistrationApplicationService,
    )

    repository = InMemoryRuntimeRepository()
    unit_of_work = InMemoryUnitOfWork(repository)
    service = RuntimeRegistrationApplicationService(repository, unit_of_work)
    return service, repository, unit_of_work


def test_registers_runtime_with_initial_revision(application) -> None:
    service, repository, unit_of_work = application
    revision = make_revision()

    runtime = service.register(
        runtime_id=RuntimeId("runtime-1"),
        revision=revision,
        created_at=CREATED_AT,
    )

    assert runtime == repository.get(runtime.id)
    assert runtime.status == RuntimeStatus.ACTIVE
    assert runtime.current_revision_id == revision.id
    assert repository.get_revision(revision.id) == revision
    assert repository.list_revisions(runtime.id) == [revision]
    assert unit_of_work.commits == 1


def test_rejects_duplicate_runtime_identity(application) -> None:
    service, repository, unit_of_work = application
    revision = make_revision()

    service.register(RuntimeId("runtime-1"), revision, CREATED_AT)

    with pytest.raises(ValueError, match="already exists"):
        service.register(RuntimeId("runtime-1"), revision, CREATED_AT)

    assert len(repository.items) == 1
    assert len(repository.revisions) == 1
    assert unit_of_work.rollbacks == 1


def test_rejects_initial_revision_for_another_runtime(application) -> None:
    service, repository, unit_of_work = application
    revision = make_revision(runtime_id=RuntimeId("another-runtime"))

    with pytest.raises(ValueError, match="does not belong"):
        service.register(RuntimeId("runtime-1"), revision, CREATED_AT)

    assert repository.items == {}
    assert repository.revisions == {}
    assert unit_of_work.rollbacks == 1


def test_rejects_noninitial_revision_number_during_registration(
    application,
) -> None:
    service, repository, unit_of_work = application
    revision = make_revision(revision_number=2)

    with pytest.raises(ValueError, match="must be 1"):
        service.register(RuntimeId("runtime-1"), revision, CREATED_AT)

    assert repository.items == {}
    assert repository.revisions == {}
    assert unit_of_work.rollbacks == 1


def test_creates_next_revision_and_updates_current_pointer(application) -> None:
    service, repository, unit_of_work = application
    first = make_revision()
    service.register(RuntimeId("runtime-1"), first, CREATED_AT)

    second = make_revision(
        id=RuntimeRevisionId("runtime-revision-2"),
        revision_number=2,
        adapter_version="1.1.0",
        configuration={"recursion_limit": 50},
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
    service.register(RuntimeId("runtime-1"), first, CREATED_AT)

    second = make_revision(
        id=RuntimeRevisionId("runtime-revision-2"),
        revision_number=3,
    )

    with pytest.raises(ValueError, match="next revision number"):
        service.create_revision(second)

    assert repository.get(RuntimeId("runtime-1")).current_revision_id == first.id
    assert len(repository.revisions) == 1
    assert unit_of_work.rollbacks == 1


def test_rejects_revision_for_unknown_runtime(application) -> None:
    service, repository, unit_of_work = application

    with pytest.raises(ValueError, match="Runtime not found"):
        service.create_revision(make_revision())

    assert repository.items == {}
    assert repository.revisions == {}
    assert unit_of_work.rollbacks == 1


def test_rejects_revision_belonging_to_another_runtime(application) -> None:
    service, repository, unit_of_work = application
    first = make_revision()
    service.register(RuntimeId("runtime-1"), first, CREATED_AT)

    second = make_revision(
        id=RuntimeRevisionId("runtime-revision-2"),
        runtime_id=RuntimeId("another-runtime"),
        revision_number=2,
    )

    with pytest.raises(ValueError, match="Runtime not found"):
        service.create_revision(second)

    assert len(repository.revisions) == 1
    assert unit_of_work.rollbacks == 1


def test_retrieves_runtime_and_revision(application) -> None:
    service, _, _ = application
    revision = make_revision()
    runtime = service.register(RuntimeId("runtime-1"), revision, CREATED_AT)

    assert service.get(runtime.id) == runtime
    assert service.get_revision(revision.id) == revision
    assert service.get(RuntimeId("missing")) is None
    assert service.get_revision(RuntimeRevisionId("missing")) is None


def test_preserves_existing_revisions_when_creating_new_revision(
    application,
) -> None:
    service, repository, _ = application
    first = make_revision()
    service.register(RuntimeId("runtime-1"), first, CREATED_AT)

    second = make_revision(
        id=RuntimeRevisionId("runtime-revision-2"),
        revision_number=2,
    )
    service.create_revision(second)

    assert repository.get_revision(first.id) == first
    assert repository.get_revision(second.id) == second


def test_rejects_duplicate_revision_id(application) -> None:
    service, repository, unit_of_work = application
    first = make_revision()
    service.register(RuntimeId("runtime-1"), first, CREATED_AT)

    duplicate = make_revision(
        revision_number=2,
        adapter_version="2.0.0",
    )

    with pytest.raises(ValueError, match="already exists"):
        service.create_revision(duplicate)

    assert repository.get_revision(first.id) == first
    assert len(repository.revisions) == 1
    assert unit_of_work.rollbacks == 1


def test_rejects_new_revision_for_archived_runtime(application) -> None:
    service, repository, unit_of_work = application
    first = make_revision()
    runtime = service.register(RuntimeId("runtime-1"), first, CREATED_AT)

    archived = runtime.model_copy(update={"status": RuntimeStatus.ARCHIVED})
    repository.save(archived)

    second = make_revision(
        id=RuntimeRevisionId("runtime-revision-2"),
        revision_number=2,
    )

    with pytest.raises(ValueError, match="archived"):
        service.create_revision(second)

    assert repository.get(runtime.id).current_revision_id == first.id
    assert len(repository.revisions) == 1
    assert unit_of_work.rollbacks == 1


def test_calculates_next_revision_from_highest_existing_number(
    application,
) -> None:
    service, repository, _ = application
    first = make_revision()
    service.register(RuntimeId("runtime-1"), first, CREATED_AT)

    # Simulate an existing revision history with a numbering gap.
    third = make_revision(
        id=RuntimeRevisionId("runtime-revision-3"),
        revision_number=3,
    )
    repository.save_revision(third)

    fourth = make_revision(
        id=RuntimeRevisionId("runtime-revision-4"),
        revision_number=4,
    )

    updated = service.create_revision(fourth)

    assert updated.current_revision_id == fourth.id
    assert repository.get_revision(third.id) == third
    assert repository.get_revision(fourth.id) == fourth
