"""Tests for agent identity and revision models."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from icm_platform.domain.agents import Agent, AgentRevision, AgentStatus
from icm_platform.domain.primitives.values import FrozenObject
from icm_platform.domain.tools import ToolGrant


def make_revision(**overrides: object) -> AgentRevision:
    values: dict[str, object] = {
        "id": "agent-revision-1",
        "agent_id": "agent-1",
        "revision_number": 1,
        "name": "Research Agent",
        "description": "An agent for research.",
        "runtime_id": "langgraph",
        "model_config_snapshot_id": "model-config-1",
        "configuration": {
            "temperature": 0.2,
            "tools": ["search", "read"],
            "settings": {"verbose": True},
        },
        "created_at": datetime(2026, 12, 24, tzinfo=UTC),
    }
    values.update(overrides)
    return AgentRevision.model_validate(values)


def test_agent_has_stable_identity_and_default_status() -> None:
    agent = Agent(
        id="agent-1",
        created_at=datetime(2026, 12, 24, tzinfo=UTC),
    )

    assert agent.id == "agent-1"
    assert agent.current_revision_id is None
    assert agent.status is AgentStatus.ACTIVE


def test_agent_can_reference_current_revision() -> None:
    agent = Agent(
        id="agent-1",
        created_at=datetime(2026, 12, 24, tzinfo=UTC),
        current_revision_id="agent-revision-2",
    )

    assert agent.current_revision_id == "agent-revision-2"


def test_agent_is_frozen() -> None:
    agent = Agent(
        id="agent-1",
        created_at=datetime(2026, 12, 24, tzinfo=UTC),
    )

    with pytest.raises(ValidationError):
        agent.status = AgentStatus.ARCHIVED  # type: ignore[misc]


def test_agent_revision_preserves_configuration() -> None:
    revision = make_revision()

    assert revision.name == "Research Agent"
    assert revision.revision_number == 1
    assert revision.configuration["temperature"] == 0.2


def test_agent_revision_configuration_is_deeply_immutable() -> None:
    revision = make_revision()

    tools = revision.configuration["tools"]
    settings = revision.configuration["settings"]

    assert isinstance(tools, tuple)
    assert isinstance(settings, FrozenObject)

    with pytest.raises(TypeError):
        tools[0] = "execute"  # type: ignore[index]

    with pytest.raises(TypeError):
        revision.configuration["new_key"] = True  # type: ignore[index]


def test_agent_revision_rejects_non_object_configuration() -> None:
    with pytest.raises(ValidationError, match="JSON object"):
        make_revision(configuration=["not", "an", "object"])


def test_agent_revision_rejects_empty_name() -> None:
    with pytest.raises(ValidationError, match="Agent name"):
        make_revision(name="   ")


def test_agent_revision_rejects_non_positive_revision_number() -> None:
    with pytest.raises(ValidationError):
        make_revision(revision_number=0)


def test_agent_revision_normalizes_name() -> None:
    revision = make_revision(name="  Research Agent  ")

    assert revision.name == "Research Agent"


def test_agent_revision_is_frozen() -> None:
    revision = make_revision()

    with pytest.raises(ValidationError):
        revision.name = "Changed Name"  # type: ignore[misc]


def test_configuration_object_equality_ignores_key_order() -> None:
    first = make_revision(
        configuration={
            "temperature": 0.2,
            "tools": ["search"],
            "settings": {"verbose": True},
        }
    )
    second = make_revision(
        configuration={
            "settings": {"verbose": True},
            "tools": ["search"],
            "temperature": 0.2,
        }
    )

    assert first.configuration == second.configuration


def test_agent_revision_rejects_duplicate_tool_grants() -> None:
    grant = ToolGrant(
        tool_id="filesystem",
        allowed_operations=("read",),
    )

    with pytest.raises(
        ValidationError,
        match="Agent revision tool grants must have unique tool IDs",
    ):
        make_revision(tool_grants=(grant, grant))
