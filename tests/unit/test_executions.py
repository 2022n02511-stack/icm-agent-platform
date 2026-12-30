"""Tests for execution identity, requests, and attempts."""

from collections import UserDict
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from icm_platform.domain.executions import (
    AttemptStatus,
    Execution,
    ExecutionAttempt,
    ExecutionPolicy,
    ExecutionRequest,
    ExecutionStatus,
    WorkspaceCapture,
)
from icm_platform.domain.primitives import FrozenObject, PrincipalId

CREATED_AT = datetime(2026, 12, 25, tzinfo=UTC)
INITIATED_BY = PrincipalId("principal-1")


def make_request(**overrides: object) -> ExecutionRequest:
    values: dict[str, object] = {
        "agent_revision_id": "agent-revision-1",
        "task_revision_id": "task-revision-1",
        "runtime_id": "langgraph",
        "runtime_revision_id": "runtime-revision-1",
        "model_config_snapshot_id": "model-config-1",
        "workspace_capture": {"snapshot_id": "snapshot-1"},
        "input": {
            "topic": "agent platforms",
            "options": {"include_examples": True},
            "sources": ["documentation", "research"],
        },
    }
    values.update(overrides)
    return ExecutionRequest.model_validate(values)


def make_attempt(**overrides: object) -> ExecutionAttempt:
    values: dict[str, object] = {
        "id": "attempt-1",
        "execution_id": "execution-1",
        "attempt_number": 1,
        "status": AttemptStatus.PENDING,
        "created_at": CREATED_AT,
    }
    values.update(overrides)
    return ExecutionAttempt.model_validate(values)


def test_execution_has_stable_identity_and_default_status() -> None:
    execution = Execution(
        id="execution-1",
        initiated_by_principal_id=INITIATED_BY,
        request=make_request(),
        created_at=CREATED_AT,
    )

    assert execution.id == "execution-1"
    assert execution.status is ExecutionStatus.PENDING
    assert execution.current_attempt_id is None


def test_execution_can_reference_current_attempt() -> None:
    execution = Execution(
        id="execution-1",
        initiated_by_principal_id=INITIATED_BY,
        request=make_request(),
        created_at=CREATED_AT,
        status=ExecutionStatus.RUNNING,
        current_attempt_id="attempt-2",
    )

    assert execution.current_attempt_id == "attempt-2"
    assert execution.status is ExecutionStatus.RUNNING


def test_execution_is_frozen() -> None:
    execution = Execution(
        id="execution-1",
        initiated_by_principal_id=INITIATED_BY,
        request=make_request(),
        created_at=CREATED_AT,
    )

    with pytest.raises(ValidationError):
        execution.status = ExecutionStatus.FAILED  # type: ignore[misc]


def test_execution_request_preserves_context() -> None:
    request = make_request()

    assert request.agent_revision_id == "agent-revision-1"
    assert request.task_revision_id == "task-revision-1"
    assert request.runtime_id == "langgraph"
    assert request.model_config_snapshot_id == "model-config-1"
    assert request.workspace_capture.snapshot_id == "snapshot-1"
    assert request.runtime_revision_id == "runtime-revision-1"


def test_execution_request_input_is_deeply_immutable() -> None:
    request = make_request()

    assert isinstance(request.input, FrozenObject)
    assert isinstance(request.input["options"], FrozenObject)
    assert isinstance(request.input["sources"], tuple)

    with pytest.raises(TypeError):
        request.input["new_key"] = True  # type: ignore[index]


def test_execution_request_freezes_original_input() -> None:
    original = {"settings": {"verbose": True}}

    request = make_request(input=original)
    original["settings"]["verbose"] = False

    settings = request.input["settings"]

    assert isinstance(settings, FrozenObject)
    assert settings["verbose"] is True


def test_execution_request_rejects_non_object_input() -> None:
    with pytest.raises(ValidationError, match="JSON object"):
        make_request(input=["not", "an", "object"])


def test_execution_request_rejects_unsupported_input_values() -> None:
    with pytest.raises(ValidationError):
        make_request(input={"invalid": object()})


def test_workspace_capture_accepts_snapshot() -> None:
    capture = WorkspaceCapture(snapshot_id="snapshot-1")

    assert capture.snapshot_id == "snapshot-1"
    assert capture.failure_reason is None


def test_workspace_capture_accepts_failure() -> None:
    capture = WorkspaceCapture(
        failure_reason="  Workspace was unavailable.  ",
    )

    assert capture.snapshot_id is None
    assert capture.failure_reason == "Workspace was unavailable."


def test_workspace_capture_rejects_missing_outcome() -> None:
    with pytest.raises(ValidationError, match="Exactly one"):
        WorkspaceCapture()


def test_workspace_capture_rejects_both_outcomes() -> None:
    with pytest.raises(ValidationError, match="Exactly one"):
        WorkspaceCapture(
            snapshot_id="snapshot-1",
            failure_reason="Capture failed.",
        )


def test_workspace_capture_rejects_blank_failure_reason() -> None:
    with pytest.raises(ValidationError):
        WorkspaceCapture(failure_reason="   ")


def test_workspace_capture_is_frozen() -> None:
    capture = WorkspaceCapture(snapshot_id="snapshot-1")

    with pytest.raises(ValidationError):
        capture.snapshot_id = "snapshot-2"  # type: ignore[misc]


def test_execution_attempt_has_default_pending_status() -> None:
    attempt = make_attempt()

    assert attempt.attempt_number == 1
    assert attempt.status is AttemptStatus.PENDING
    assert attempt.started_at is None
    assert attempt.finished_at is None
    assert attempt.recovered_from_attempt_id is None


def test_execution_attempt_supports_recovery_link() -> None:
    attempt = make_attempt(
        id="attempt-2",
        attempt_number=2,
        recovered_from_attempt_id="attempt-1",
    )

    assert attempt.attempt_number == 2
    assert attempt.recovered_from_attempt_id == "attempt-1"


def test_execution_attempt_rejects_non_positive_number() -> None:
    with pytest.raises(ValidationError):
        make_attempt(attempt_number=0)


def test_execution_attempt_is_frozen() -> None:
    attempt = make_attempt()

    with pytest.raises(ValidationError):
        attempt.status = AttemptStatus.RUNNING  # type: ignore[misc]


def test_execution_preserves_original_request() -> None:
    request = make_request()

    execution = Execution(
        id="execution-1",
        initiated_by_principal_id=INITIATED_BY,
        request=request,
        created_at=CREATED_AT,
    )

    assert execution.request is request
    assert execution.request.input["topic"] == "agent platforms"


def test_execution_request_accepts_non_dict_mapping() -> None:
    request = make_request(input=UserDict({"topic": "agent platforms"}))

    assert request.input["topic"] == "agent platforms"
    assert isinstance(request.input, FrozenObject)


def test_execution_attempt_rejects_start_before_creation() -> None:
    with pytest.raises(ValidationError, match="before it was created"):
        make_attempt(
            status=AttemptStatus.RUNNING,
            started_at=datetime(2026, 12, 24, tzinfo=UTC),
        )


def test_execution_attempt_rejects_finish_before_creation() -> None:
    with pytest.raises(ValidationError, match="before it was created"):
        make_attempt(
            status=AttemptStatus.SUCCEEDED,
            started_at=datetime(2026, 12, 23, tzinfo=UTC),
            finished_at=datetime(2026, 12, 24, tzinfo=UTC),
        )


def test_execution_attempt_rejects_finish_before_start() -> None:
    with pytest.raises(ValidationError, match="before it was started"):
        make_attempt(
            status=AttemptStatus.SUCCEEDED,
            started_at=datetime(2026, 12, 26, tzinfo=UTC),
            finished_at=datetime(2026, 12, 25, tzinfo=UTC),
        )


def test_execution_request_uses_default_policy() -> None:
    request = make_request()

    assert request.policy == ExecutionPolicy()


def test_execution_request_preserves_explicit_policy() -> None:
    policy = ExecutionPolicy(max_retries=3, timeout_seconds=120)

    request = make_request(policy=policy)

    assert request.policy is policy
    assert request.policy.max_retries == 3
    assert request.policy.timeout_seconds == 120


def test_execution_requests_have_independent_default_policies() -> None:
    first = make_request()
    second = make_request()

    assert first.policy == second.policy
    assert first.policy is not second.policy


def test_execution_request_policy_is_immutable() -> None:
    request = make_request()

    with pytest.raises(ValidationError):
        request.policy.max_retries = 5  # type: ignore[misc]


def test_execution_request_requires_runtime_revision_id() -> None:
    values: dict[str, object] = {
        "agent_revision_id": "agent-revision-1",
        "task_revision_id": "task-revision-1",
        "runtime_id": "langgraph",
        "model_config_snapshot_id": "model-config-1",
        "workspace_capture": {"snapshot_id": "snapshot-1"},
        "input": {},
    }

    with pytest.raises(ValidationError):
        ExecutionRequest.model_validate(values)


def test_execution_request_stage_path_defaults_to_none() -> None:
    request = make_request()

    assert request.stage_path is None


def test_execution_request_accepts_icm_stage_path() -> None:
    request = make_request(stage_path="stages/02-script")

    assert request.stage_path == "stages/02-script"


@pytest.mark.parametrize(
    "stage_path",
    [
        "",
        " ",
        "/stages/02-script",
        "../stages/02-script",
        "stages/../outside",
        "stages/",
        "stages/02-script/output",
        "other/02-script",
        r"stages\02-script",
    ],
)
def test_execution_request_rejects_invalid_stage_paths(
    stage_path: str,
) -> None:
    with pytest.raises(ValidationError):
        make_request(stage_path=stage_path)
