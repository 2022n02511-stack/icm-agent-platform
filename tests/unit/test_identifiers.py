"""Tests for strongly typed domain identifiers."""

import pytest
from pydantic import BaseModel, ValidationError

from icm_platform.domain.primitives.identifiers import (
    AgentId,
    TaskId,
    ValidatedIdentifier,
)


class IdentifierModel(BaseModel):
    agent_id: ValidatedIdentifier[AgentId]
    task_id: ValidatedIdentifier[TaskId]


def test_identifiers_accept_opaque_strings() -> None:
    model = IdentifierModel(
        agent_id=AgentId("agent_abc-123"),
        task_id=TaskId("task/custom-id"),
    )

    assert model.agent_id == "agent_abc-123"
    assert model.task_id == "task/custom-id"


def test_identifiers_strip_surrounding_whitespace() -> None:
    model = IdentifierModel(
        agent_id=AgentId("  agent-1  "),
        task_id=TaskId("  task-1  "),
    )

    assert model.agent_id == "agent-1"
    assert model.task_id == "task-1"


@pytest.mark.parametrize("value", ["", " ", "   "])
def test_identifiers_reject_empty_values(value: str) -> None:
    with pytest.raises(ValidationError):
        IdentifierModel(
            agent_id=AgentId(value),
            task_id=TaskId("task-1"),
        )
