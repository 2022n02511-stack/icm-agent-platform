"""Tests for SQLite agent repository persistence."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from icm_platform.domain.agents import Agent, AgentRevision, AgentStatus
from icm_platform.domain.primitives import AgentId, AgentRevisionId
from icm_platform.domain.tools import ToolGrant
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories.agents import (
    SQLiteAgentRepository,
)
from icm_platform.infrastructure.persistence.unit_of_work import SQLiteUnitOfWork


@pytest.fixture
def database(tmp_path):
    db = SQLiteDatabase(tmp_path / "agents.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture
def repository(database):
    return SQLiteAgentRepository(database.connection_provider)


@pytest.fixture
def agent():
    return Agent(
        id=AgentId("agent-1"),
        created_at=datetime(2026, 12, 24, tzinfo=UTC),
    )


@pytest.fixture
def revision():
    return AgentRevision(
        id=AgentRevisionId("agent-revision-1"),
        agent_id=AgentId("agent-1"),
        revision_number=1,
        name="Research Agent",
        description="An agent for research.",
        runtime_id="langgraph",
        model_config_snapshot_id="model-config-1",
        configuration={
            "temperature": 0.2,
            "tools": ["search", "read"],
            "settings": {"verbose": True},
        },
        created_at=datetime(2026, 12, 24, tzinfo=UTC),
    )


def test_saves_and_retrieves_agent(database, repository, agent):
    with SQLiteUnitOfWork(database)():
        repository.save(agent)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(agent.id)

    assert restored == agent


def test_get_returns_none_for_missing_agent(database, repository):
    with SQLiteUnitOfWork(database)():
        assert repository.get(AgentId("missing")) is None


def test_saves_and_retrieves_revision(database, repository, agent, revision):
    with SQLiteUnitOfWork(database)():
        repository.save(agent)
        repository.save_revision(revision)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_revision(revision.id)

    assert restored == revision
    assert restored.configuration["tools"] == ("search", "read")


def test_get_revision_returns_none_for_missing_revision(database, repository):
    with SQLiteUnitOfWork(database)():
        assert repository.get_revision(AgentRevisionId("missing")) is None


def test_lists_revisions_in_revision_number_order(
    database, repository, agent, revision
):
    second = revision.model_copy(
        update={
            "id": AgentRevisionId("agent-revision-2"),
            "revision_number": 2,
            "name": "Research Agent V2",
        }
    )

    with SQLiteUnitOfWork(database)():
        repository.save(agent)
        repository.save_revision(second)
        repository.save_revision(revision)

    with SQLiteUnitOfWork(database)():
        restored = repository.list_revisions(agent.id)

    assert [item.revision_number for item in restored] == [1, 2]


def test_rejects_duplicate_revision_number(database, repository, agent, revision):
    duplicate = revision.model_copy(
        update={"id": AgentRevisionId("agent-revision-duplicate")}
    )

    with SQLiteUnitOfWork(database)():
        repository.save(agent)
        repository.save_revision(revision)

        with pytest.raises(IntegrityError):
            repository.save_revision(duplicate)


def test_rejects_revision_for_missing_agent(database, repository, revision):
    with SQLiteUnitOfWork(database)():
        with pytest.raises(IntegrityError):
            repository.save_revision(revision)


def test_save_revision_rejects_duplicate_id(database, repository, agent, revision):
    changed = revision.model_copy(update={"name": "Changed Agent"})

    with SQLiteUnitOfWork(database)():
        repository.save(agent)
        repository.save_revision(revision)

        with pytest.raises(IntegrityError):
            repository.save_revision(changed)


def test_repository_requires_active_transaction(database, repository, agent, revision):
    with pytest.raises(RuntimeError, match="active transaction"):
        repository.save(agent)

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.get(agent.id)

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.save_revision(revision)

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.get_revision(revision.id)

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.list_revisions(agent.id)


def test_save_updates_agent_identity(database, repository, agent):
    updated = agent.model_copy(update={"status": AgentStatus.ARCHIVED})

    with SQLiteUnitOfWork(database)():
        repository.save(agent)
        repository.save(updated)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(agent.id)

    assert restored == updated


def test_updates_current_revision_pointer(database, repository, agent, revision):
    updated = agent.model_copy(update={"current_revision_id": revision.id})

    with SQLiteUnitOfWork(database)():
        repository.save(agent)
        repository.save_revision(revision)
        repository.save(updated)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(agent.id)

    assert restored is not None
    assert restored.current_revision_id == revision.id


def test_saves_and_retrieves_revision_tool_grants(
    database, repository, agent, revision
):
    revision_with_grants = revision.model_copy(
        update={
            "tool_grants": (
                ToolGrant(
                    tool_id="web-search",
                    allowed_operations=("search", "fetch"),
                ),
                ToolGrant(
                    tool_id="file-reader",
                    allowed_operations=("read",),
                ),
            )
        }
    )

    with SQLiteUnitOfWork(database)():
        repository.save(agent)
        repository.save_revision(revision_with_grants)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_revision(revision.id)

    assert restored is not None
    assert restored.tool_grants == revision_with_grants.tool_grants
    assert restored.tool_grants[0].tool_id == "web-search"
    assert restored.tool_grants[0].allowed_operations == ("search", "fetch")
    assert restored.tool_grants[1].tool_id == "file-reader"
    assert restored.tool_grants[1].allowed_operations == ("read",)

    with pytest.raises(ValidationError):
        restored.tool_grants[0].allowed_operations = ("delete",)


def test_revision_without_tool_grants_restores_empty_tuple(
    database, repository, agent, revision
):
    with SQLiteUnitOfWork(database)():
        repository.save(agent)
        repository.save_revision(revision)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_revision(revision.id)

    assert restored is not None
    assert restored.tool_grants == ()
