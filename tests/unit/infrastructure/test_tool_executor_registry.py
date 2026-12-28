"""Tests for the in-memory tool executor registry."""

import pytest

from icm_platform.domain.primitives import ToolId
from icm_platform.infrastructure.tools import InMemoryToolExecutorRegistry


class FakeToolExecutor:
    def execute(self, invocation: object) -> object:
        return invocation


def test_register_and_retrieve_executor() -> None:
    registry = InMemoryToolExecutorRegistry()
    executor = FakeToolExecutor()
    tool_id = ToolId("test-tool")

    registry.register(tool_id, executor)

    assert registry.get(tool_id) is executor


def test_missing_executor_returns_none() -> None:
    registry = InMemoryToolExecutorRegistry()

    assert registry.get(ToolId("missing-tool")) is None


def test_duplicate_registration_is_rejected() -> None:
    registry = InMemoryToolExecutorRegistry()
    tool_id = ToolId("test-tool")

    registry.register(tool_id, FakeToolExecutor())

    with pytest.raises(ValueError, match="Executor already registered"):
        registry.register(tool_id, FakeToolExecutor())
