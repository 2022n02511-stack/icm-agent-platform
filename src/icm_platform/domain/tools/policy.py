"""Tool authorization decision models."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AuthorizationOutcome(StrEnum):
    """Possible outcomes of a platform authorization decision."""

    ALLOW = "allow"
    DENY = "deny"
    APPROVAL_REQUIRED = "approval_required"


class AuthorizationDecision(BaseModel):
    """Immutable result of evaluating a tool invocation."""

    model_config = ConfigDict(frozen=True)

    outcome: AuthorizationOutcome
    reason: str = Field(min_length=1)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Authorization reason must not be empty.")
        return normalized
