"""Tests for tool definitions and authorization domain models."""

import pytest
from pydantic import ValidationError

from icm_platform.domain.primitives import FrozenObject
from icm_platform.domain.tools import (
    AuthorizationDecision,
    AuthorizationOutcome,
    ToolDefinition,
    ToolGrant,
    ToolInvocation,
)


def test_tool_definition_normalizes_fields() -> None:
    tool = ToolDefinition(
        id="web-search",
        name=" Web Search ",
        description=" Search the web ",
        operations=(" search ", " fetch "),
    )

    assert tool.name == "Web Search"
    assert tool.description == "Search the web"
    assert tool.operations == ("search", "fetch")


def test_tool_definition_accepts_valid_operation_schema() -> None:
    tool = ToolDefinition(
        id="web-search",
        name="Web Search",
        description="Search the web",
        operations=("search",),
        operation_schemas={
            "search": {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    )

    assert "search" in tool.operation_schemas


def test_tool_definition_rejects_invalid_operation_schema() -> None:
    with pytest.raises(ValidationError, match="Invalid JSON Schema"):
        ToolDefinition(
            id="web-search",
            name="Web Search",
            description="Search the web",
            operations=("search",),
            operation_schemas={
                "search": {"type": "not-a-valid-json-schema-type"},
            },
        )


def test_tool_definition_rejects_schema_for_unsupported_operation() -> None:
    with pytest.raises(ValidationError, match="supported tool operations"):
        ToolDefinition(
            id="web-search",
            name="Web Search",
            description="Search the web",
            operations=("search",),
            operation_schemas={
                "fetch": {"type": "object"},
            },
        )


@pytest.mark.parametrize(
    "operations",
    [
        (),
        ("",),
        ("search", " search "),
    ],
)
def test_tool_definition_rejects_invalid_operations(
    operations: tuple[str, ...],
) -> None:
    with pytest.raises(ValidationError):
        ToolDefinition(
            id="web-search",
            name="Web Search",
            description="Search the web",
            operations=operations,
        )


def test_tool_grant_normalizes_operations() -> None:
    grant = ToolGrant(
        tool_id="web-search",
        allowed_operations=(" search ", "fetch"),
    )

    assert grant.allowed_operations == ("search", "fetch")


@pytest.mark.parametrize(
    "operations",
    [
        (),
        ("",),
        ("search", " search "),
    ],
)
def test_tool_grant_rejects_invalid_operations(
    operations: tuple[str, ...],
) -> None:
    with pytest.raises(ValidationError):
        ToolGrant(
            tool_id="web-search",
            allowed_operations=operations,
        )


def test_tool_invocation_freezes_arguments() -> None:
    arguments = {
        "query": "ICM platform",
        "options": {"limit": 5},
    }

    invocation = ToolInvocation(
        execution_id="execution-1",
        tool_id="web-search",
        operation=" search ",
        arguments=arguments,
    )

    arguments["options"]["limit"] = 20

    assert invocation.operation == "search"
    assert invocation.arguments["options"]["limit"] == 5
    assert isinstance(invocation.arguments["options"], FrozenObject)


def test_tool_invocation_rejects_non_object_arguments() -> None:
    with pytest.raises(ValidationError, match="JSON object"):
        ToolInvocation(
            execution_id="execution-1",
            tool_id="web-search",
            operation="search",
            arguments=["invalid"],
        )


def test_tool_invocation_rejects_non_json_arguments() -> None:
    with pytest.raises(ValidationError, match="Invalid tool arguments"):
        ToolInvocation(
            execution_id="execution-1",
            tool_id="web-search",
            operation="search",
            arguments={"invalid": object()},
        )


def test_tool_invocation_is_frozen() -> None:
    invocation = ToolInvocation(
        execution_id="execution-1",
        tool_id="web-search",
        operation="search",
    )

    with pytest.raises(ValidationError):
        invocation.operation = "fetch"  # type: ignore[misc]


def test_authorization_decision_normalizes_reason() -> None:
    decision = AuthorizationDecision(
        outcome=AuthorizationOutcome.ALLOW,
        reason="  Tool grant permits this operation.  ",
    )

    assert decision.reason == "Tool grant permits this operation."


def test_authorization_decision_rejects_empty_reason() -> None:
    with pytest.raises(ValidationError):
        AuthorizationDecision(
            outcome=AuthorizationOutcome.DENY,
            reason="   ",
        )


def test_authorization_decision_is_frozen() -> None:
    decision = AuthorizationDecision(
        outcome=AuthorizationOutcome.DENY,
        reason="No matching grant.",
    )

    with pytest.raises(ValidationError):
        decision.outcome = AuthorizationOutcome.ALLOW  # type: ignore[misc]
