"""SQLite repository for agent identities and immutable revisions."""

import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Row

from icm_platform.domain.agents import Agent, AgentRevision
from icm_platform.domain.primitives import AgentId, AgentRevisionId, thaw_json
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables import agent_revisions, agents


class SQLiteAgentRepository:
    """Persist agent identities and immutable revisions using SQLite."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    def get(self, agent_id: AgentId) -> Agent | None:
        """Retrieve an agent by its stable identifier."""
        statement = select(agents).where(agents.c.id == agent_id)
        row = self._connection_provider.connection.execute(statement).one_or_none()

        if row is None:
            return None

        return self._to_agent(row)

    def save(self, agent: Agent) -> None:
        """Insert or update an agent identity."""
        connection = self._connection_provider.connection

        values = {
            "id": str(agent.id),
            "created_at": agent.created_at.isoformat(),
            "current_revision_id": (
                str(agent.current_revision_id)
                if agent.current_revision_id is not None
                else None
            ),
            "status": agent.status.value,
        }

        existing = connection.execute(
            select(agents.c.id).where(agents.c.id == agent.id)
        ).one_or_none()

        if existing is None:
            connection.execute(agents.insert().values(**values))
        else:
            connection.execute(
                agents.update().where(agents.c.id == agent.id).values(**values)
            )

    def get_revision(self, revision_id: AgentRevisionId) -> AgentRevision | None:
        """Retrieve an exact immutable agent revision."""
        statement = select(agent_revisions).where(agent_revisions.c.id == revision_id)
        row = self._connection_provider.connection.execute(statement).one_or_none()

        if row is None:
            return None

        return self._to_revision(row)

    def save_revision(self, revision: AgentRevision) -> None:
        """Insert a revision without permitting replacement."""
        values = {
            "id": str(revision.id),
            "agent_id": str(revision.agent_id),
            "revision_number": revision.revision_number,
            "name": revision.name,
            "description": revision.description,
            "runtime_id": str(revision.runtime_id),
            "model_config_snapshot_id": str(revision.model_config_snapshot_id),
            "configuration": json.dumps(
                thaw_json(revision.configuration),
                separators=(",", ":"),
                sort_keys=True,
            ),
            "tool_grants": json.dumps(
                [grant.model_dump(mode="json") for grant in revision.tool_grants],
                separators=(",", ":"),
                sort_keys=True,
            ),
            "created_at": revision.created_at.isoformat(),
        }

        self._connection_provider.connection.execute(
            agent_revisions.insert().values(**values)
        )

    def list_revisions(self, agent_id: AgentId) -> list[AgentRevision]:
        """List an agent's revisions in ascending revision-number order."""
        statement = (
            select(agent_revisions)
            .where(agent_revisions.c.agent_id == agent_id)
            .order_by(agent_revisions.c.revision_number)
        )
        rows = self._connection_provider.connection.execute(statement)

        return [self._to_revision(row) for row in rows]

    @staticmethod
    def _to_agent(row: Row[Any]) -> Agent:
        values = row._mapping
        return Agent(
            id=values["id"],
            created_at=datetime.fromisoformat(values["created_at"]),
            current_revision_id=values["current_revision_id"],
            status=values["status"],
        )

    @staticmethod
    def _to_revision(row: Row[Any]) -> AgentRevision:
        values = row._mapping
        return AgentRevision(
            id=values["id"],
            agent_id=values["agent_id"],
            revision_number=values["revision_number"],
            name=values["name"],
            description=values["description"],
            runtime_id=values["runtime_id"],
            model_config_snapshot_id=values["model_config_snapshot_id"],
            configuration=json.loads(values["configuration"]),
            tool_grants=json.loads(values["tool_grants"]),
            created_at=datetime.fromisoformat(values["created_at"]),
        )
