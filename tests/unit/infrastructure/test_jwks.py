"""Tests for trusted OpenID Connect signing-key retrieval."""

import base64

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from joserfc.jwk import KeySet

from icm_platform.infrastructure.authentication.configuration import (
    OIDCProviderConfiguration,
)
from icm_platform.infrastructure.authentication.jwks import (
    JWKSFetchError,
    JWKSProvider,
)

ISSUER = "https://identity.example.com"
JWKS_URI = "https://identity.example.com/.well-known/jwks.json"
CLIENT_ID = "icm-platform"


@pytest.fixture
def configuration() -> OIDCProviderConfiguration:
    return OIDCProviderConfiguration(
        issuer=ISSUER,
        client_id=CLIENT_ID,
        jwks_uri=JWKS_URI,
    )


def make_rsa_jwk(kid: str) -> dict[str, str]:
    """Generate a valid public RSA JWK for testing."""
    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )
    numbers = private_key.public_key().public_numbers()

    def encode_integer(value: int) -> str:
        raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    return {
        "kty": "RSA",
        "kid": kid,
        "use": "sig",
        "alg": "RS256",
        "n": encode_integer(numbers.n),
        "e": encode_integer(numbers.e),
    }


def make_ec_jwk(kid: str) -> dict[str, str]:
    """Generate a valid public P-256 EC JWK for testing."""
    private_key = ec.generate_private_key(ec.SECP256R1())
    numbers = private_key.public_key().public_numbers()

    def encode_coordinate(value: int) -> str:
        raw = value.to_bytes(32, "big")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    return {
        "kty": "EC",
        "kid": kid,
        "use": "sig",
        "crv": "P-256",
        "x": encode_coordinate(numbers.x),
        "y": encode_coordinate(numbers.y),
    }


def make_provider(
    configuration: OIDCProviderConfiguration,
    handler: httpx.MockTransport,
) -> JWKSProvider:
    client = httpx.Client(transport=handler)
    return JWKSProvider(configuration, client)


def test_fetches_and_parses_signing_keys(
    configuration: OIDCProviderConfiguration,
) -> None:
    jwks = {"keys": [make_rsa_jwk("key-1")]}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert str(request.url) == JWKS_URI
        return httpx.Response(200, json=jwks)

    provider = make_provider(configuration, httpx.MockTransport(handler))

    result = provider.get_key_set()

    assert isinstance(result, KeySet)
    assert len(result.keys) == 1


def test_rejects_key_type_incompatible_with_configured_algorithms() -> None:
    restricted_configuration = OIDCProviderConfiguration(
        issuer=ISSUER,
        client_id=CLIENT_ID,
        jwks_uri=JWKS_URI,
        allowed_signing_algorithms=("RS256",),
    )
    jwks = {"keys": [make_ec_jwk("ec-key-1")]}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=jwks)

    provider = make_provider(
        restricted_configuration,
        httpx.MockTransport(handler),
    )

    with pytest.raises(
        JWKSFetchError,
        match="incompatible with configured algorithms",
    ):
        provider.get_key_set()


def test_caches_signing_keys(
    configuration: OIDCProviderConfiguration,
) -> None:
    requests = 0
    jwks = {"keys": [make_rsa_jwk("key-1")]}

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(200, json=jwks)

    provider = make_provider(configuration, httpx.MockTransport(handler))

    first = provider.get_key_set()
    second = provider.get_key_set()

    assert first is second
    assert requests == 1


def test_refreshes_cached_signing_keys(
    configuration: OIDCProviderConfiguration,
) -> None:
    requests = 0
    responses = [
        {"keys": [make_rsa_jwk("key-1")]},
        {"keys": [make_rsa_jwk("key-2")]},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        response = responses[requests]
        requests += 1
        return httpx.Response(200, json=response)

    provider = make_provider(configuration, httpx.MockTransport(handler))

    first = provider.get_key_set()
    second = provider.get_key_set(refresh=True)

    assert first is not second
    assert requests == 2


@pytest.mark.parametrize(
    "body",
    [
        b"not-json",
        b"{}",
        b'{"keys": "invalid"}',
        b'{"keys": []}',
    ],
)
def test_rejects_malformed_jwks(
    configuration: OIDCProviderConfiguration,
    body: bytes,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    provider = make_provider(configuration, httpx.MockTransport(handler))

    with pytest.raises(JWKSFetchError):
        provider.get_key_set()


def test_rejects_http_failure(
    configuration: OIDCProviderConfiguration,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    provider = make_provider(configuration, httpx.MockTransport(handler))

    with pytest.raises(JWKSFetchError):
        provider.get_key_set()


def test_rejects_redirect(
    configuration: OIDCProviderConfiguration,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            302,
            headers={"Location": "https://attacker.example.com/jwks.json"},
        )

    provider = make_provider(configuration, httpx.MockTransport(handler))

    with pytest.raises(JWKSFetchError):
        provider.get_key_set()


def test_rejects_oversized_response(
    configuration: OIDCProviderConfiguration,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b" " * (1_048_577),
        )

    provider = make_provider(configuration, httpx.MockTransport(handler))

    with pytest.raises(JWKSFetchError, match="size limit"):
        provider.get_key_set()


def test_rejects_duplicate_key_identifiers(
    configuration: OIDCProviderConfiguration,
) -> None:
    jwk = make_rsa_jwk("duplicate")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"keys": [jwk, jwk.copy()]})

    provider = make_provider(configuration, httpx.MockTransport(handler))

    with pytest.raises(JWKSFetchError, match="duplicate"):
        provider.get_key_set()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("use", "enc"),
        ("key_ops", ["sign"]),
        ("alg", "HS256"),
        ("kty", "oct"),
    ],
)
def test_rejects_incompatible_signing_key_metadata(
    configuration: OIDCProviderConfiguration,
    field: str,
    value: object,
) -> None:
    jwk = make_rsa_jwk("key-1")
    jwk[field] = value  # type: ignore[assignment]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"keys": [jwk]})

    provider = make_provider(configuration, httpx.MockTransport(handler))

    with pytest.raises(JWKSFetchError):
        provider.get_key_set()


def test_rejects_private_rsa_key_material(
    configuration: OIDCProviderConfiguration,
) -> None:
    jwk = make_rsa_jwk("key-1")
    jwk["d"] = "private-material"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"keys": [jwk]})

    provider = make_provider(configuration, httpx.MockTransport(handler))

    with pytest.raises(JWKSFetchError, match="private key material"):
        provider.get_key_set()


def test_rejects_missing_key_identifier(
    configuration: OIDCProviderConfiguration,
) -> None:
    jwk = make_rsa_jwk("key-1")
    del jwk["kid"]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"keys": [jwk]})

    provider = make_provider(configuration, httpx.MockTransport(handler))

    with pytest.raises(JWKSFetchError, match="identifier"):
        provider.get_key_set()
