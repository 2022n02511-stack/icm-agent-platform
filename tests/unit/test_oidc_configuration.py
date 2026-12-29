import pytest
from pydantic import ValidationError

from icm_platform.infrastructure.authentication.configuration import (
    OIDCProviderConfiguration,
)


def make_configuration(**overrides: object) -> OIDCProviderConfiguration:
    values: dict[str, object] = {
        "issuer": "https://identity.example.com",
        "client_id": "icm-platform",
        "jwks_uri": "https://identity.example.com/.well-known/jwks.json",
    }
    values.update(overrides)
    return OIDCProviderConfiguration(**values)


def test_creates_valid_configuration() -> None:
    configuration = make_configuration()

    assert configuration.issuer == "https://identity.example.com"
    assert configuration.client_id == "icm-platform"
    assert configuration.allowed_signing_algorithms == ("RS256",)


def test_accepts_custom_signing_algorithms() -> None:
    configuration = make_configuration(
        allowed_signing_algorithms=("RS256", "ES256"),
    )

    assert configuration.allowed_signing_algorithms == ("RS256", "ES256")


def test_normalizes_issuer_and_client_id() -> None:
    configuration = make_configuration(
        issuer=" https://identity.example.com ",
        client_id=" icm-platform ",
    )

    assert configuration.issuer == "https://identity.example.com"
    assert configuration.client_id == "icm-platform"


@pytest.mark.parametrize(
    "issuer",
    [
        "",
        "   ",
        "http://identity.example.com",
        "identity.example.com",
        "https://",
        "https://user:password@identity.example.com",
        "https://identity.example.com?tenant=other",
        "https://identity.example.com#fragment",
        "https://identity.example.com:invalid",
        "https://identity.example.com:70000",
        "https://identity example.com",
    ],
)
def test_rejects_invalid_issuer(issuer: str) -> None:
    with pytest.raises(ValidationError):
        make_configuration(issuer=issuer)


@pytest.mark.parametrize("client_id", ["", "   "])
def test_rejects_empty_client_id(client_id: str) -> None:
    with pytest.raises(ValidationError):
        make_configuration(client_id=client_id)


def test_rejects_empty_signing_algorithm_list() -> None:
    with pytest.raises(ValidationError):
        make_configuration(allowed_signing_algorithms=())


def test_rejects_unsigned_tokens() -> None:
    with pytest.raises(ValidationError):
        make_configuration(allowed_signing_algorithms=("none",))


def test_rejects_duplicate_signing_algorithms() -> None:
    with pytest.raises(ValidationError):
        make_configuration(allowed_signing_algorithms=("RS256", "RS256"))


@pytest.mark.parametrize(
    "algorithms",
    [
        ("",),
        (" ",),
        (" RS256",),
    ],
)
def test_rejects_invalid_algorithm_identifiers(
    algorithms: tuple[str, ...],
) -> None:
    with pytest.raises(ValidationError):
        make_configuration(allowed_signing_algorithms=algorithms)


def test_configuration_is_immutable() -> None:
    configuration = make_configuration()

    with pytest.raises(ValidationError):
        configuration.client_id = "another-client"  # type: ignore[misc]


@pytest.mark.parametrize("algorithm", ["HS256", "none", "RS512", "UNKNOWN"])
def test_rejects_unsupported_signing_algorithms(algorithm: str) -> None:
    with pytest.raises(ValidationError):
        make_configuration(allowed_signing_algorithms=(algorithm,))


def test_accepts_valid_jwks_uri() -> None:
    configuration = make_configuration()

    assert configuration.jwks_uri == (
        "https://identity.example.com/.well-known/jwks.json"
    )


def test_normalizes_jwks_uri() -> None:
    configuration = make_configuration(
        jwks_uri=" https://identity.example.com/keys ",
    )

    assert configuration.jwks_uri == "https://identity.example.com/keys"


@pytest.mark.parametrize(
    "jwks_uri",
    [
        "",
        "   ",
        "http://identity.example.com/keys",
        "identity.example.com/keys",
        "https://",
        "https://user:password@identity.example.com/keys",
        "https://identity.example.com/keys?tenant=other",
        "https://identity.example.com:invalid/keys",
        "https://identity.example.com:70000/keys",
        "https://identity example.com/keys",
    ],
)
def test_rejects_invalid_jwks_uri(jwks_uri: str) -> None:
    with pytest.raises(ValidationError):
        make_configuration(jwks_uri=jwks_uri)
