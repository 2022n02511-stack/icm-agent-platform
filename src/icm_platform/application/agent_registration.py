"""Application service for agent registration and revision management."""

from collections.abc import Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Protocol

from icm_platform.domain.agents import Agent, AgentRevision
from icm_platform.domain.primitives import AgentId, AgentRevisionId


class AgentRepository(Protocol):
    """Persistence interface for agents."""

    def get(self, agent_id: AgentId) -> Agent | None:
        """Retrieve an agent by identity."""

    def save(self, agent: Agent) -> None:
        """Persist an agent identity."""

    def get_revision(self, revision_id: AgentRevisionId) -> AgentRevision | None:
        """Retrieve an agent revision."""

    def save_revision(self, revision: AgentRevision) -> None:
        """Insert an immutable agent revision."""

    def list_revisions(self, agent_id: AgentId) -> Sequence[AgentRevision]:
        """List revisions belonging to an agent."""


class UnitOfWork(Protocol):
    """Transaction boundary for atomic application operations."""

    def __call__(self) -> AbstractContextManager[None]:
        """Return a transaction context manager."""


class AgentRegistrationApplicationService:
    """Coordinate agent registration and revision persistence."""

    def __init__(
        self,
        repository: AgentRepository,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._repository = repository
        self._unit_of_work = unit_of_work

    def register(
        self,
        agent_id: AgentId,
        revision: AgentRevision,
        created_at: datetime,
    ) -> Agent:
        """Register an agent and its initial revision atomically."""
        with self._unit_of_work():
            if self._repository.get(agent_id) is not None:
                raise ValueError(f"Agent already exists: {agent_id}")

            if revision.agent_id != agent_id:
                raise ValueError("Initial revision does not belong to this agent.")

            if revision.revision_number != 1:
                raise ValueError("Initial agent revision number must be 1.")

            agent = Agent(
                id=agent_id,
                created_at=created_at,
                current_revision_id=revision.id,
            )
            self._repository.save(agent)
            self._repository.save_revision(revision)
            return agent

    def create_revision(self, revision: AgentRevision) -> Agent:
        """Append a revision and update the current pointer atomically."""
        with self._unit_of_work():
            agent = self._repository.get(revision.agent_id)
            if agent is None:
                raise ValueError(f"Agent not found: {revision.agent_id}")

            revisions = self._repository.list_revisions(agent.id)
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

            updated_agent = agent.model_copy(
                update={"current_revision_id": revision.id}
            )
            self._repository.save(updated_agent)
            return updated_agent

    def get(self, agent_id: AgentId) -> Agent | None:
        """Retrieve an agent by identity."""
        with self._unit_of_work():
            return self._repository.get(agent_id)

    def get_revision(
        self,
        revision_id: AgentRevisionId,
    ) -> AgentRevision | None:
        """Retrieve an exact agent revision."""
        with self._unit_of_work():
            return self._repository.get_revision(revision_id)
