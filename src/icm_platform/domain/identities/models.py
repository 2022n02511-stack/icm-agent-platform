"""Platform principal and external identity models."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from icm_platform.domain.primitives import (
    PrincipalId,
    Timestamp,
    ValidatedIdentifier,
)


class PrincipalType(StrEnum):
    """Type of actor represented by a platform principal."""

    HUMAN = "human"
    SERVICE = "service"


class PrincipalStatus(StrEnum):
    """Lifecycle status of a platform principal."""

    ACTIVE = "active"
    DISABLED = "disabled"


class Principal(BaseModel):
    """Stable platform identity for a human or service actor."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[PrincipalId]
    type: PrincipalType
    created_at: Timestamp
    status: PrincipalStatus = PrincipalStatus.ACTIVE


class ExternalIdentity(BaseModel):
    """External identity mapped to a platform principal."""

    model_config = ConfigDict(frozen=True)

    issuer: str = Field(min_length=1)
    subject: str = Field(min_length=1)
    principal_id: ValidatedIdentifier[PrincipalId]
    created_at: Timestamp

    @field_validator("issuer", "subject")
    @classmethod
    def normalize_identifier(cls, value: str) -> str:
        """Trim and reject empty external identity components."""
        normalized = value.strip()
        if not normalized:
            raise ValueError("External identity components must not be empty.")
        return normalized
