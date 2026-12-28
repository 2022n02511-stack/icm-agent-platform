"""Tests for agent registration application service."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest

from icm_platform.domain.agents import Agent, AgentRevision
from icm_platform.domain.primitives import (
    AgentId,
    AgentRevisionId,
    ModelConfigSnapshotId,
    RuntimeId,
)
from icm_platform.domain.tools import ToolGrant

CREATED_AT = datetime(2026, 12, 26, tzinfo=UTC)


def make_revision(**overrides: object) -> AgentRevision:
    values: dict[str, object] = {
        "id": AgentRevisionId("agent-revision-1"),
        "agent_id": AgentId("agent-1"),
        "revision_number": 1,
        "name": "Research Agent",
        "runtime_id": RuntimeId("runtime-1"),
        "model_config_snapshot_id": ModelConfigSnapshotId("model-config-1"),
        "configuration": {"temperature": 0.2},
        "created_at": CREATED_AT,
    }
    values.update(overrides)
    return AgentRevision(**values)


class InMemoryAgentRepository:
    def __init__(self) -> None:
        self.items: dict[AgentId, Agent] = {}
        self.revisions: dict[AgentRevisionId, AgentRevision] = {}

    def get(self, agent_id: AgentId) -> Agent | None:
        return self.items.get(agent_id)

    def save(self, agent: Agent) -> None:
        self.items[agent.id] = agent

    def get_revision(
        self,
        revision_id: AgentRevisionId,
    ) -> AgentRevision | None:
        return self.revisions.get(revision_id)

    def save_revision(self, revision: AgentRevision) -> None:
        if revision.id in self.revisions:
            raise ValueError("Agent revision already exists.")
        self.revisions[revision.id] = revision

    def list_revisions(self, agent_id: AgentId) -> list[AgentRevision]:
        return sorted(
            (
                revision
                for revision in self.revisions.values()
                if revision.agent_id == agent_id
            ),
            key=lambda revision: revision.revision_number,
        )


class InMemoryUnitOfWork:
    def __init__(self, repository: InMemoryAgentRepository) -> None:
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
    from icm_platform.application.agent_registration import (
        AgentRegistrationApplicationService,
    )

    repository = InMemoryAgentRepository()
    unit_of_work = InMemoryUnitOfWork(repository)
    service = AgentRegistrationApplicationService(repository, unit_of_work)
    return service, repository, unit_of_work


def test_registers_agent_with_initial_revision(application) -> None:
    service, repository, unit_of_work = application
    revision = make_revision()

    agent = service.register(
        agent_id=AgentId("agent-1"),
        revision=revision,
        created_at=CREATED_AT,
    )

    assert agent == repository.get(agent.id)
    assert agent.current_revision_id == revision.id
    assert repository.get_revision(revision.id) == revision
    assert repository.list_revisions(agent.id) == [revision]
    assert unit_of_work.commits == 1


def test_rejects_duplicate_agent_identity(application) -> None:
    service, repository, unit_of_work = application
    revision = make_revision()

    service.register(AgentId("agent-1"), revision, CREATED_AT)

    with pytest.raises(ValueError, match="already exists"):
        service.register(AgentId("agent-1"), revision, CREATED_AT)

    assert len(repository.items) == 1
    assert len(repository.revisions) == 1
    assert unit_of_work.rollbacks == 1


def test_rejects_initial_revision_for_another_agent(application) -> None:
    service, repository, unit_of_work = application
    revision = make_revision(agent_id=AgentId("another-agent"))

    with pytest.raises(ValueError, match="does not belong"):
        service.register(AgentId("agent-1"), revision, CREATED_AT)

    assert repository.items == {}
    assert repository.revisions == {}
    assert unit_of_work.rollbacks == 1


def test_creates_next_revision_and_updates_current_pointer(application) -> None:
    service, repository, unit_of_work = application
    first = make_revision()
    service.register(AgentId("agent-1"), first, CREATED_AT)

    second = make_revision(
        id=AgentRevisionId("agent-revision-2"),
        revision_number=2,
        name="Research Agent v2",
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
    service.register(AgentId("agent-1"), first, CREATED_AT)

    second = make_revision(
        id=AgentRevisionId("agent-revision-2"),
        revision_number=3,
    )

    with pytest.raises(ValueError, match="next revision number"):
        service.create_revision(second)

    assert repository.get(AgentId("agent-1")).current_revision_id == first.id
    assert len(repository.revisions) == 1
    assert unit_of_work.rollbacks == 1


def test_rejects_revision_for_unknown_agent(application) -> None:
    service, repository, unit_of_work = application

    with pytest.raises(ValueError, match="Agent not found"):
        service.create_revision(make_revision())

    assert repository.items == {}
    assert repository.revisions == {}
    assert unit_of_work.rollbacks == 1


def test_rejects_revision_belonging_to_another_agent(application) -> None:
    service, repository, unit_of_work = application
    first = make_revision()
    service.register(AgentId("agent-1"), first, CREATED_AT)

    second = make_revision(
        id=AgentRevisionId("agent-revision-2"),
        agent_id=AgentId("another-agent"),
        revision_number=2,
    )

    with pytest.raises(ValueError, match="Agent not found"):
        service.create_revision(second)

    assert len(repository.revisions) == 1
    assert unit_of_work.rollbacks == 1


def test_retrieves_agent_and_revision(application) -> None:
    service, _, _ = application
    revision = make_revision()
    agent = service.register(AgentId("agent-1"), revision, CREATED_AT)

    assert service.get(agent.id) == agent
    assert service.get_revision(revision.id) == revision
    assert service.get(AgentId("missing")) is None
    assert service.get_revision(AgentRevisionId("missing")) is None


def test_rejects_noninitial_revision_number_during_registration(application) -> None:
    service, repository, unit_of_work = application
    revision = make_revision(revision_number=2)

    with pytest.raises(ValueError, match="must be 1"):
        service.register(AgentId("agent-1"), revision, CREATED_AT)

    assert repository.items == {}
    assert repository.revisions == {}
    assert unit_of_work.rollbacks == 1


def test_registers_initial_revision_with_tool_grants(application) -> None:
    service, repository, _ = application
    grants = (
        ToolGrant(
            tool_id="web-search",
            allowed_operations=("search", "fetch"),
        ),
    )
    revision = make_revision(tool_grants=grants)

    agent = service.register(AgentId("agent-1"), revision, CREATED_AT)
    restored = repository.get_revision(revision.id)

    assert agent.current_revision_id == revision.id
    assert restored is not None
    assert restored.tool_grants == grants


def test_new_revision_can_change_tool_grants_without_mutating_previous_revision(
    application,
) -> None:
    service, repository, _ = application
    first_grants = (
        ToolGrant(
            tool_id="web-search",
            allowed_operations=("search",),
        ),
    )
    first = make_revision(tool_grants=first_grants)
    service.register(AgentId("agent-1"), first, CREATED_AT)

    second_grants = (
        ToolGrant(
            tool_id="file-reader",
            allowed_operations=("read",),
        ),
    )
    second = make_revision(
        id=AgentRevisionId("agent-revision-2"),
        revision_number=2,
        tool_grants=second_grants,
    )

    updated = service.create_revision(second)

    assert updated.current_revision_id == second.id
    assert repository.get_revision(first.id).tool_grants == first_grants
    assert repository.get_revision(second.id).tool_grants == second_grants
