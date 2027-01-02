"""Tests for immutable execution policy."""

import pytest
from pydantic import ValidationError

from icm_platform.domain.executions import ExecutionPolicy
from icm_platform.domain.primitives import FrozenObject


def make_policy(**overrides: object) -> ExecutionPolicy:
    """Create a valid execution policy with optional overrides."""
    data: dict[str, object] = {}
    data.update(overrides)
    return ExecutionPolicy(**data)


def test_execution_policy_defaults() -> None:
    policy = make_policy()

    assert policy.timeout_seconds is None
    assert policy.max_retries == 0
    assert policy.retry_delay_seconds == 0.0
    assert policy.max_tool_calls is None
    assert policy.resource_limits == FrozenObject(())
    assert policy.metadata == FrozenObject(())


def test_execution_policy_accepts_valid_limits() -> None:
    policy = make_policy(
        timeout_seconds=300,
        max_retries=3,
        retry_delay_seconds=1.5,
        max_tool_calls=20,
    )

    assert policy.timeout_seconds == 300
    assert policy.max_retries == 3
    assert policy.retry_delay_seconds == 1.5
    assert policy.max_tool_calls == 20


def test_execution_policy_accepts_zero_limits() -> None:
    policy = make_policy(
        max_retries=0,
        retry_delay_seconds=0,
        max_tool_calls=0,
    )

    assert policy.max_retries == 0
    assert policy.retry_delay_seconds == 0
    assert policy.max_tool_calls == 0


@pytest.mark.parametrize("timeout", [0, -1, -100])
def test_execution_policy_rejects_invalid_timeout(timeout: int) -> None:
    with pytest.raises(ValidationError):
        make_policy(timeout_seconds=timeout)


@pytest.mark.parametrize("retries", [-1, -5])
def test_execution_policy_rejects_negative_retries(retries: int) -> None:
    with pytest.raises(ValidationError):
        make_policy(max_retries=retries)


@pytest.mark.parametrize("delay", [-0.1, -1.0, -10.5])
def test_execution_policy_rejects_negative_retry_delay(delay: float) -> None:
    with pytest.raises(ValidationError):
        make_policy(retry_delay_seconds=delay)


@pytest.mark.parametrize("tool_calls", [-1, -10])
def test_execution_policy_rejects_negative_tool_call_limit(
    tool_calls: int,
) -> None:
    with pytest.raises(ValidationError):
        make_policy(max_tool_calls=tool_calls)


def test_execution_policy_deeply_freezes_resource_limits() -> None:
    resource_limits = {
        "cpu": {"cores": 2},
        "memory": {"megabytes": 1024},
    }

    policy = make_policy(resource_limits=resource_limits)

    assert policy.resource_limits["cpu"]["cores"] == 2
    assert policy.resource_limits["memory"]["megabytes"] == 1024

    resource_limits["cpu"]["cores"] = 8
    resource_limits["memory"]["megabytes"] = 4096

    assert policy.resource_limits["cpu"]["cores"] == 2
    assert policy.resource_limits["memory"]["megabytes"] == 1024


def test_execution_policy_deeply_freezes_metadata() -> None:
    metadata = {
        "owner": {"team": "platform"},
        "tags": ["production"],
    }

    policy = make_policy(metadata=metadata)

    assert policy.metadata["owner"]["team"] == "platform"
    assert policy.metadata["tags"] == ("production",)

    metadata["owner"]["team"] = "other"
    metadata["tags"].append("changed")

    assert policy.metadata["owner"]["team"] == "platform"
    assert policy.metadata["tags"] == ("production",)


@pytest.mark.parametrize(
    "field",
    ["resource_limits", "metadata"],
)
@pytest.mark.parametrize("value", [[], "invalid", 123])
def test_execution_policy_rejects_non_object_json_fields(
    field: str,
    value: object,
) -> None:
    with pytest.raises(ValidationError):
        make_policy(**{field: value})


@pytest.mark.parametrize(
    "field",
    ["resource_limits", "metadata"],
)
def test_execution_policy_rejects_unsupported_json_values(
    field: str,
) -> None:
    with pytest.raises(ValidationError):
        make_policy(**{field: {"invalid": object()}})


def test_execution_policy_is_immutable() -> None:
    policy = make_policy()

    with pytest.raises(ValidationError):
        policy.max_retries = 5  # type: ignore[misc]


def test_execution_policy_accepts_independent_json_fields() -> None:
    policy = make_policy(
        resource_limits={"memory": 2048},
        metadata={"environment": "test"},
    )

    assert policy.resource_limits["memory"] == 2048
    assert policy.metadata["environment"] == "test"

def test_default_approval_timeout_is_one_hour() -> None:
    policy = ExecutionPolicy()

    assert policy.approval_timeout_seconds == 3600


def test_approval_timeout_can_be_configured() -> None:
    policy = ExecutionPolicy(approval_timeout_seconds=900)

    assert policy.approval_timeout_seconds == 900


@pytest.mark.parametrize("timeout", [0, -1])
def test_approval_timeout_must_be_positive(timeout: int) -> None:
    with pytest.raises(ValidationError):
        ExecutionPolicy(approval_timeout_seconds=timeout)