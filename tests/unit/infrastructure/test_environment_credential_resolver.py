"""Tests for environment-backed credential resolution."""

import pytest

from icm_platform.infrastructure.credentials import (
    EnvironmentCredentialResolver,
)


def test_resolves_environment_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ICM_TEST_API_KEY", "test-secret")

    resolver = EnvironmentCredentialResolver()

    assert resolver.resolve("env://ICM_TEST_API_KEY") == "test-secret"


def test_rejects_unsupported_scheme() -> None:
    resolver = EnvironmentCredentialResolver()

    with pytest.raises(ValueError, match="Unsupported"):
        resolver.resolve("secret://providers/gemini")


@pytest.mark.parametrize("reference", ["env://", "env://123INVALID", "env://A-B"])
def test_rejects_invalid_environment_variable_reference(reference: str) -> None:
    resolver = EnvironmentCredentialResolver()

    with pytest.raises(ValueError, match="Invalid"):
        resolver.resolve(reference)


@pytest.mark.parametrize("value", [None, "", "   "])
def test_rejects_missing_or_empty_environment_variable(
    monkeypatch: pytest.MonkeyPatch,
    value: str | None,
) -> None:
    monkeypatch.delenv("ICM_TEST_API_KEY", raising=False)

    if value is not None:
        monkeypatch.setenv("ICM_TEST_API_KEY", value)

    resolver = EnvironmentCredentialResolver()

    with pytest.raises(LookupError, match="missing or empty"):
        resolver.resolve("env://ICM_TEST_API_KEY")


def test_does_not_expose_secret_in_error_message() -> None:
    resolver = EnvironmentCredentialResolver()

    with pytest.raises(ValueError) as error:
        resolver.resolve("secret://private-secret-value")

    assert "private-secret-value" not in str(error.value)


def test_missing_environment_variable_does_not_expose_reference(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ICM_TEST_API_KEY", raising=False)

    resolver = EnvironmentCredentialResolver()

    with pytest.raises(LookupError) as error:
        resolver.resolve("env://ICM_TEST_API_KEY")

    assert "ICM_TEST_API_KEY" not in str(error.value)
