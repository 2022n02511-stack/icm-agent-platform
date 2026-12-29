"""Tests for OpenID Connect ID-token authentication."""

import base64
import time
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from joserfc import jwt
from joserfc.jwk import RSAKey

from icm_platform.application.authentication import (
    AuthenticationError,
    AuthenticationRequest,
)
from icm_platform.infrastructure.authentication.configuration import (
    OIDCProviderConfiguration,
)
from icm_platform.infrastructure.authentication.jwks import JWKSProvider
from icm_platform.infrastructure.authentication.oidc import (
    OIDCAuthenticationProvider,
)

ISSUER = "https://identity.example.com"
JWKS_URI = "https://identity.example.com/.well-known/jwks.json"
CLIENT_ID = "icm-platform"
KEY_ID = "test-key"


@pytest.fixture
def signing_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )


def encode_integer(value: int) -> str:
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def make_public_jwk(
    private_key: rsa.RSAPrivateKey,
    kid: str = KEY_ID,
) -> dict[str, str]:
    numbers = private_key.public_key().public_numbers()
    return {
        "kty": "RSA",
        "kid": kid,
        "use": "sig",
        "alg": "RS256",
        "n": encode_integer(numbers.n),
        "e": encode_integer(numbers.e),
    }


@pytest.fixture
def configuration() -> OIDCProviderConfiguration:
    return OIDCProviderConfiguration(
        issuer=ISSUER,
        client_id=CLIENT_ID,
        jwks_uri=JWKS_URI,
    )


@pytest.fixture
def provider(
    configuration: OIDCProviderConfiguration,
    signing_key: rsa.RSAPrivateKey,
) -> OIDCAuthenticationProvider:
    jwks = {"keys": [make_public_jwk(signing_key)]}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert str(request.url) == JWKS_URI
        return httpx.Response(200, json=jwks)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    jwks_provider = JWKSProvider(configuration, client)

    return OIDCAuthenticationProvider(configuration, jwks_provider)


def make_token(
    signing_key: rsa.RSAPrivateKey,
    **overrides: Any,
) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "sub": "user-123",
        "aud": CLIENT_ID,
        "exp": now + 300,
        "iat": now,
        "nonce": "expected-nonce",
    }
    claims.update(overrides)

    return jwt.encode(
        {"alg": "RS256", "kid": KEY_ID},
        claims,
        RSAKey.import_key(signing_key),
    )


def make_request(token: str, nonce: str = "expected-nonce") -> AuthenticationRequest:
    return AuthenticationRequest(
        id_token=token,
        expected_nonce=nonce,
    )


def test_authenticates_valid_id_token(
    provider: OIDCAuthenticationProvider,
    signing_key: rsa.RSAPrivateKey,
) -> None:
    token = make_token(signing_key)

    identity = provider.authenticate(make_request(token))

    assert identity.issuer == ISSUER
    assert identity.subject == "user-123"


def test_rejects_empty_expected_nonce(
    provider: OIDCAuthenticationProvider,
    signing_key: rsa.RSAPrivateKey,
) -> None:
    token = make_token(signing_key)

    with pytest.raises(AuthenticationError, match="Authentication failed"):
        provider.authenticate(make_request(token, nonce=""))


def test_rejects_whitespace_expected_nonce(
    provider: OIDCAuthenticationProvider,
    signing_key: rsa.RSAPrivateKey,
) -> None:
    token = make_token(signing_key)

    with pytest.raises(AuthenticationError, match="Authentication failed"):
        provider.authenticate(make_request(token, nonce="   "))


@pytest.mark.parametrize(
    "claim_override",
    [
        {"iss": "https://attacker.example.com"},
        {"sub": ""},
        {"aud": "another-client"},
        {"exp": int(time.time()) - 300},
        {"nonce": "wrong-nonce"},
        {"iat": int(time.time()) + 300},
    ],
)
def test_rejects_invalid_id_token_claims(
    provider: OIDCAuthenticationProvider,
    signing_key: rsa.RSAPrivateKey,
    claim_override: dict[str, Any],
) -> None:
    token = make_token(signing_key, **claim_override)

    with pytest.raises(AuthenticationError, match="Authentication failed"):
        provider.authenticate(make_request(token))


def test_rejects_missing_subject(
    provider: OIDCAuthenticationProvider,
    signing_key: rsa.RSAPrivateKey,
) -> None:
    token = make_token(signing_key)
    # Re-sign without the required subject claim.
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": CLIENT_ID,
        "exp": now + 300,
        "iat": now,
        "nonce": "expected-nonce",
    }
    token = jwt.encode(
        {"alg": "RS256", "kid": KEY_ID},
        claims,
        RSAKey.import_key(signing_key),
    )

    with pytest.raises(AuthenticationError, match="Authentication failed"):
        provider.authenticate(make_request(token))


def test_rejects_invalid_signature(
    provider: OIDCAuthenticationProvider,
    signing_key: rsa.RSAPrivateKey,
) -> None:
    another_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )
    token = make_token(another_key)

    with pytest.raises(AuthenticationError, match="Authentication failed"):
        provider.authenticate(make_request(token))


@pytest.mark.parametrize(
    "header",
    [
        {"alg": "RS256"},
        {"alg": "HS256", "kid": KEY_ID},
        {"alg": "none", "kid": KEY_ID},
    ],
)
def test_rejects_invalid_signing_headers(
    provider: OIDCAuthenticationProvider,
    signing_key: rsa.RSAPrivateKey,
    header: dict[str, str],
) -> None:
    valid_token = make_token(signing_key)
    parts = valid_token.split(".")
    import json

    encoded_header = (
        base64.urlsafe_b64encode(json.dumps(header).encode("utf-8"))
        .rstrip(b"=")
        .decode("ascii")
    )
    malformed_token = ".".join([encoded_header, parts[1], parts[2]])

    with pytest.raises(AuthenticationError, match="Authentication failed"):
        provider.authenticate(make_request(malformed_token))


def test_refreshes_jwks_when_key_identifier_is_unknown(
    configuration: OIDCProviderConfiguration,
) -> None:
    signing_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )
    requests = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        keys = [
            make_public_jwk(old_key, kid="old-key")
            if requests == 1
            else make_public_jwk(signing_key)
        ]
        return httpx.Response(200, json={"keys": keys})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    jwks_provider = JWKSProvider(configuration, client)
    authentication_provider = OIDCAuthenticationProvider(
        configuration,
        jwks_provider,
    )

    old_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )

    jwks_provider.get_key_set()

    token = make_token(signing_key)

    identity = authentication_provider.authenticate(make_request(token))

    assert identity.subject == "user-123"
    assert requests == 2


@pytest.mark.parametrize(
    "token",
    [
        "not-a-jwt",
        "one.two",
        "invalid-token-with-sensitive-content",
        "eyJhbGciOiJSUzI1NiJ9.!!!.signature",
    ],
)
def test_rejects_malformed_tokens_without_leaking_details(
    provider: OIDCAuthenticationProvider,
    token: str,
) -> None:
    with pytest.raises(AuthenticationError) as exc_info:
        provider.authenticate(make_request(token))

    assert str(exc_info.value) == "Authentication failed."
    assert token not in str(exc_info.value)
    assert exc_info.value.__cause__ is None
    assert exc_info.value.__suppress_context__ is True


def test_accepts_multiple_audiences_with_valid_authorized_party(
    provider: OIDCAuthenticationProvider,
    signing_key: rsa.RSAPrivateKey,
) -> None:
    token = make_token(
        signing_key,
        aud=[CLIENT_ID, "another-audience"],
        azp=CLIENT_ID,
    )

    identity = provider.authenticate(make_request(token))

    assert identity.subject == "user-123"


@pytest.mark.parametrize(
    "claim_overrides",
    [
        {"aud": [CLIENT_ID, "another-audience"]},
        {
            "aud": [CLIENT_ID, "another-audience"],
            "azp": "another-client",
        },
    ],
)
def test_rejects_invalid_authorized_party(
    provider: OIDCAuthenticationProvider,
    signing_key: rsa.RSAPrivateKey,
    claim_overrides: dict[str, Any],
) -> None:
    token = make_token(signing_key, **claim_overrides)

    with pytest.raises(AuthenticationError, match="Authentication failed"):
        provider.authenticate(make_request(token))


def test_rejects_unknown_key_after_jwks_refresh(
    provider: OIDCAuthenticationProvider,
    signing_key: rsa.RSAPrivateKey,
) -> None:
    claims = {
        "iss": ISSUER,
        "sub": "user-123",
        "aud": CLIENT_ID,
        "exp": int(time.time()) + 300,
        "iat": int(time.time()),
        "nonce": "expected-nonce",
    }
    token = jwt.encode(
        {"alg": "RS256", "kid": "unknown-key"},
        claims,
        RSAKey.import_key(signing_key),
    )

    with pytest.raises(AuthenticationError, match="Authentication failed"):
        provider.authenticate(make_request(token))
