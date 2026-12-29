"""Tests for platform identity domain models."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from icm_platform.domain.identities import (
    ExternalIdentity,
    Principal,
    PrincipalStatus,
    PrincipalType,
)
from icm_platform.domain.primitives import PrincipalId

CREATED_AT = datetime(2026, 12, 29, tzinfo=UTC)


def test_creates_human_principal() -> None:
    principal = Principal(
        id=PrincipalId("principal-1"),
        type=PrincipalType.HUMAN,
        created_at=CREATED_AT,
    )

    assert principal.id == "principal-1"
    assert principal.type == PrincipalType.HUMAN
    assert principal.status == PrincipalStatus.ACTIVE


def test_creates_service_principal() -> None:
    principal = Principal(
        id=PrincipalId("service-1"),
        type=PrincipalType.SERVICE,
        created_at=CREATED_AT,
    )

    assert principal.type == PrincipalType.SERVICE


def test_principal_is_immutable() -> None:
    principal = Principal(
        id=PrincipalId("principal-1"),
        type=PrincipalType.HUMAN,
        created_at=CREATED_AT,
    )

    with pytest.raises(ValidationError):
        principal.status = PrincipalStatus.DISABLED  # type: ignore[misc]


def test_creates_external_identity() -> None:
    identity = ExternalIdentity(
        issuer="https://identity.example.com",
        subject="user-123",
        principal_id=PrincipalId("principal-1"),
        created_at=CREATED_AT,
    )

    assert identity.issuer == "https://identity.example.com"
    assert identity.subject == "user-123"
    assert identity.principal_id == "principal-1"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("issuer", ""),
        ("issuer", "   "),
        ("subject", ""),
        ("subject", "   "),
    ],
)
def test_rejects_empty_external_identity_components(
    field: str,
    value: str,
) -> None:
    values = {
        "issuer": "https://identity.example.com",
        "subject": "user-123",
        "principal_id": PrincipalId("principal-1"),
        "created_at": CREATED_AT,
    }
    values[field] = value

    with pytest.raises(ValidationError):
        ExternalIdentity(**values)


def test_external_identity_is_immutable() -> None:
    identity = ExternalIdentity(
        issuer="https://identity.example.com",
        subject="user-123",
        principal_id=PrincipalId("principal-1"),
        created_at=CREATED_AT,
    )

    with pytest.raises(ValidationError):
        identity.subject = "user-456"  # type: ignore[misc]
