"""Tests for execution and attempt state transition policies."""

import pytest

from icm_platform.domain.execution_services.state_transitions import (
    ExecutionStateTransitionPolicy,
)
from icm_platform.domain.executions.models import (
    AttemptStatus,
    ExecutionStatus,
)


@pytest.fixture
def policy() -> ExecutionStateTransitionPolicy:
    return ExecutionStateTransitionPolicy()


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (ExecutionStatus.PENDING, ExecutionStatus.RUNNING),
        (ExecutionStatus.RUNNING, ExecutionStatus.SUCCEEDED),
        (ExecutionStatus.RUNNING, ExecutionStatus.FAILED),
        (ExecutionStatus.RUNNING, ExecutionStatus.CANCELLED),
        (ExecutionStatus.RUNNING, ExecutionStatus.INTERRUPTED),
        (ExecutionStatus.INTERRUPTED, ExecutionStatus.PENDING),
    ],
)
def test_accepts_valid_execution_transitions(
    policy: ExecutionStateTransitionPolicy,
    current: ExecutionStatus,
    target: ExecutionStatus,
) -> None:
    policy.validate_execution_transition(current, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (ExecutionStatus.PENDING, ExecutionStatus.SUCCEEDED),
        (ExecutionStatus.PENDING, ExecutionStatus.FAILED),
        (ExecutionStatus.PENDING, ExecutionStatus.CANCELLED),
        (ExecutionStatus.PENDING, ExecutionStatus.INTERRUPTED),
        (ExecutionStatus.RUNNING, ExecutionStatus.PENDING),
        (ExecutionStatus.SUCCEEDED, ExecutionStatus.PENDING),
        (ExecutionStatus.FAILED, ExecutionStatus.RUNNING),
        (ExecutionStatus.CANCELLED, ExecutionStatus.RUNNING),
        (ExecutionStatus.INTERRUPTED, ExecutionStatus.RUNNING),
        (ExecutionStatus.SUCCEEDED, ExecutionStatus.FAILED),
    ],
)
def test_rejects_invalid_execution_transitions(
    policy: ExecutionStateTransitionPolicy,
    current: ExecutionStatus,
    target: ExecutionStatus,
) -> None:
    with pytest.raises(ValueError):
        policy.validate_execution_transition(current, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (AttemptStatus.PENDING, AttemptStatus.RUNNING),
        (AttemptStatus.RUNNING, AttemptStatus.SUCCEEDED),
        (AttemptStatus.RUNNING, AttemptStatus.FAILED),
        (AttemptStatus.RUNNING, AttemptStatus.CANCELLED),
        (AttemptStatus.RUNNING, AttemptStatus.INTERRUPTED),
    ],
)
def test_accepts_valid_attempt_transitions(
    policy: ExecutionStateTransitionPolicy,
    current: AttemptStatus,
    target: AttemptStatus,
) -> None:
    policy.validate_attempt_transition(current, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (AttemptStatus.PENDING, AttemptStatus.SUCCEEDED),
        (AttemptStatus.PENDING, AttemptStatus.FAILED),
        (AttemptStatus.PENDING, AttemptStatus.CANCELLED),
        (AttemptStatus.PENDING, AttemptStatus.INTERRUPTED),
        (AttemptStatus.RUNNING, AttemptStatus.PENDING),
        (AttemptStatus.SUCCEEDED, AttemptStatus.RUNNING),
        (AttemptStatus.FAILED, AttemptStatus.RUNNING),
        (AttemptStatus.CANCELLED, AttemptStatus.RUNNING),
        (AttemptStatus.INTERRUPTED, AttemptStatus.RUNNING),
        (AttemptStatus.SUCCEEDED, AttemptStatus.FAILED),
    ],
)
def test_rejects_invalid_attempt_transitions(
    policy: ExecutionStateTransitionPolicy,
    current: AttemptStatus,
    target: AttemptStatus,
) -> None:
    with pytest.raises(ValueError):
        policy.validate_attempt_transition(current, target)


@pytest.mark.parametrize("status", list(ExecutionStatus))
def test_rejects_execution_self_transitions(
    policy: ExecutionStateTransitionPolicy,
    status: ExecutionStatus,
) -> None:
    with pytest.raises(ValueError):
        policy.validate_execution_transition(status, status)


@pytest.mark.parametrize("status", list(AttemptStatus))
def test_rejects_attempt_self_transitions(
    policy: ExecutionStateTransitionPolicy,
    status: AttemptStatus,
) -> None:
    with pytest.raises(ValueError):
        policy.validate_attempt_transition(status, status)
