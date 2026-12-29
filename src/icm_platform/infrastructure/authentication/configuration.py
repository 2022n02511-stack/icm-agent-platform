"""Configuration for trusted OpenID Connect identity providers."""

from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator


class OIDCProviderConfiguration(BaseModel):
    """Trusted configuration for an OpenID Connect provider."""

    model_config = ConfigDict(frozen=True)

    issuer: str = Field(min_length=1)
    client_id: str = Field(min_length=1)
    jwks_uri: str = Field(min_length=1)
    allowed_signing_algorithms: tuple[str, ...] = ("RS256",)

    @field_validator("issuer", "jwks_uri")
    @classmethod
    def validate_https_url(cls, value: str) -> str:
        url = value.strip()

        try:
            parsed = urlsplit(url)
            port = parsed.port
        except ValueError:
            raise ValueError("OIDC URLs must be valid HTTPS URLs.") from None

        if (
            not url
            or any(character.isspace() for character in url)
            or parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or port == 0
        ):
            raise ValueError("OIDC URLs must be valid HTTPS URLs.")

        return url

    @field_validator("client_id")
    @classmethod
    def normalize_client_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("OIDC client ID cannot be empty.")
        return normalized

    @field_validator("allowed_signing_algorithms")
    @classmethod
    def validate_signing_algorithms(
        cls,
        value: tuple[str, ...],
    ) -> tuple[str, ...]:
        supported = {"RS256", "ES256"}

        if not value:
            raise ValueError("At least one signing algorithm is required.")

        if any(algorithm not in supported for algorithm in value):
            raise ValueError("Unsupported OIDC signing algorithm.")

        if len(value) != len(set(value)):
            raise ValueError("Signing algorithms must be unique.")

        return value
