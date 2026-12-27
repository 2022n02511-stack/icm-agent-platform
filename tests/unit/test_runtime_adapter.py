"""Tests for the runtime adapter application port."""

from collections.abc import AsyncIterator
from typing import get_args, get_origin, get_type_hints

import pytest
from pydantic import ValidationError

from icm_platform.application.runtime_adapter import (
    RuntimeAdapter,
    RuntimeInvocation,
)
from icm_platform.domain.runtimes import (
    PreparedExecution,
    RuntimeCapabilities,
    RuntimeEvent,
    RuntimeFailure,
    ValidationResult,
)


def test_runtime_invocation_is_immutable() -> None:
    assert RuntimeInvocation.__dataclass_params__.frozen


def test_validation_result_accepts_success() -> None:
    result = ValidationResult(valid=True)

    assert result.valid
    assert result.failure is None


def test_validation_result_accepts_structured_failure() -> None:
    failure = RuntimeFailure(
        code="unsupported_model",
        message="Model unavailable.",
    )

    result = ValidationResult(valid=False, failure=failure)

    assert not result.valid
    assert result.failure == failure


@pytest.mark.parametrize(
    ("valid", "failure"),
    [
        (True, RuntimeFailure(code="invalid", message="Invalid request.")),
        (False, None),
    ],
)
def test_validation_result_rejects_inconsistent_state(
    valid: bool,
    failure: RuntimeFailure | None,
) -> None:
    with pytest.raises(ValidationError):
        ValidationResult(valid=valid, failure=failure)


def test_runtime_adapter_exposes_expected_methods() -> None:
    expected = {
        "capabilities",
        "validate",
        "prepare",
        "execute",
        "cancel",
        "cleanup",
    }

    assert all(hasattr(RuntimeAdapter, name) for name in expected)


def test_runtime_adapter_capabilities_return_type() -> None:
    annotation = get_type_hints(RuntimeAdapter.capabilities)["return"]

    assert annotation is RuntimeCapabilities


def test_runtime_adapter_validation_return_type() -> None:
    annotation = get_type_hints(RuntimeAdapter.validate)["return"]

    assert annotation is ValidationResult


def test_runtime_adapter_prepare_return_type() -> None:
    annotation = get_type_hints(RuntimeAdapter.prepare)["return"]

    assert annotation is PreparedExecution


def test_runtime_adapter_execute_return_type() -> None:
    annotation = get_type_hints(RuntimeAdapter.execute)["return"]

    assert get_origin(annotation) is AsyncIterator
    assert get_args(annotation) == (RuntimeEvent,)


@pytest.mark.parametrize("method_name", ["cancel", "cleanup"])
def test_runtime_adapter_lifecycle_methods_return_none(
    method_name: str,
) -> None:
    method = getattr(RuntimeAdapter, method_name)
    annotation = get_type_hints(method)["return"]

    assert annotation is type(None)
