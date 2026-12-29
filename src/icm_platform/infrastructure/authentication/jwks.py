"""Retrieval and caching of trusted OpenID Connect signing keys."""

import json
from collections.abc import Iterator
from contextlib import AbstractContextManager
from threading import RLock
from typing import Protocol

import httpx
from joserfc.jwk import ECKey, KeySet, RSAKey

from icm_platform.infrastructure.authentication.configuration import (
    OIDCProviderConfiguration,
)

_MAX_RESPONSE_BYTES = 1_048_576
_TIMEOUT = httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0)

_ALGORITHM_KEY_TYPES = {
    "RS256": "RSA",
    "ES256": "EC",
}


class JWKSFetchError(Exception):
    """Raised when trusted signing keys cannot be retrieved or parsed."""


class HTTPResponse(Protocol):
    """Minimal streamed HTTP response contract."""

    @property
    def status_code(self) -> int: ...

    def iter_bytes(self, chunk_size: int | None = None) -> Iterator[bytes]: ...

    def raise_for_status(self) -> None: ...


class HTTPClient(Protocol):
    """Minimal HTTP client contract for JWKS retrieval."""

    def stream(
        self,
        method: str,
        url: str,
        *,
        timeout: httpx.Timeout,
        follow_redirects: bool,
    ) -> AbstractContextManager[HTTPResponse]: ...


class JWKSProvider:
    """Fetch and cache signing keys from one configured trusted endpoint."""

    def __init__(
        self,
        configuration: OIDCProviderConfiguration,
        client: HTTPClient,
    ) -> None:
        self._configuration = configuration
        self._client = client
        self._key_set: KeySet | None = None
        self._lock = RLock()

    def get_key_set(self, *, refresh: bool = False) -> KeySet:
        """Return cached signing keys, refreshing when requested."""
        with self._lock:
            if self._key_set is None or refresh:
                self._key_set = self._fetch_key_set()
            return self._key_set

    def _fetch_key_set(self) -> KeySet:
        try:
            with self._client.stream(
                "GET",
                self._configuration.jwks_uri,
                timeout=_TIMEOUT,
                follow_redirects=False,
            ) as response:
                response.raise_for_status()
                body = self._read_bounded_body(response.iter_bytes())

            payload = json.loads(body)
            self._validate_jwks(payload)
            return KeySet.import_key_set(payload)
        except JWKSFetchError:
            raise
        except Exception:
            raise JWKSFetchError("Unable to retrieve trusted signing keys.") from None

    def _validate_jwks(self, payload: object) -> None:
        if not isinstance(payload, dict):
            raise JWKSFetchError("JWKS response has an invalid structure.")

        keys = payload.get("keys")
        if not isinstance(keys, list) or not keys:
            raise JWKSFetchError("JWKS response has an invalid structure.")

        key_ids: set[str] = set()
        supported_keys = 0

        for value in keys:
            if not isinstance(value, dict):
                raise JWKSFetchError("JWKS contains an invalid key.")

            kid = value.get("kid")
            if not isinstance(kid, str) or not kid.strip():
                raise JWKSFetchError("JWKS contains a key without a valid identifier.")

            if kid in key_ids:
                raise JWKSFetchError("JWKS contains duplicate key identifiers.")
            key_ids.add(kid)

            algorithm = value.get("alg")
            if algorithm is not None and algorithm not in (
                self._configuration.allowed_signing_algorithms
            ):
                raise JWKSFetchError("JWKS contains an unsupported key algorithm.")

            key_type = value.get("kty")
            expected_type = (
                _ALGORITHM_KEY_TYPES.get(algorithm) if algorithm is not None else None
            )

            if expected_type is not None and key_type != expected_type:
                raise JWKSFetchError("JWKS key type does not match its algorithm.")

            if key_type not in ("RSA", "EC"):
                raise JWKSFetchError("JWKS contains an unsupported signing key type.")

            allowed_key_types = {
                _ALGORITHM_KEY_TYPES[algorithm]
                for algorithm in self._configuration.allowed_signing_algorithms
                if algorithm in _ALGORITHM_KEY_TYPES
            }

            if key_type not in allowed_key_types:
                raise JWKSFetchError(
                    "JWKS key type is incompatible with configured algorithms."
                )

            use = value.get("use")
            if use is not None and use != "sig":
                raise JWKSFetchError("JWKS contains a non-signing key.")

            key_ops = value.get("key_ops")
            if key_ops is not None and (
                not isinstance(key_ops, list)
                or "verify" not in key_ops
                or any(not isinstance(operation, str) for operation in key_ops)
            ):
                raise JWKSFetchError("JWKS key does not permit signature verification.")

            private_parameters = (
                {"d", "p", "q", "dp", "dq", "qi", "oth"} if key_type == "RSA" else {"d"}
            )
            if private_parameters.intersection(value):
                raise JWKSFetchError("JWKS must not contain private key material.")

            try:
                if key_type == "RSA":
                    rsa_key = RSAKey.import_key(value)
                    if rsa_key.raw_value.key_size < 2048:
                        raise JWKSFetchError(
                            "RSA signing keys must be at least 2048 bits."
                        )
                    rsa_key.check_use("sig")
                    rsa_key.check_key_op("verify")
                    declared_algorithm = rsa_key.alg
                else:
                    ec_key = ECKey.import_key(value)
                    if ec_key.curve_name != "P-256":
                        raise JWKSFetchError("ES256 signing keys must use P-256.")
                    ec_key.check_use("sig")
                    ec_key.check_key_op("verify")
                    declared_algorithm = ec_key.alg
            except JWKSFetchError:
                raise
            except Exception:
                raise JWKSFetchError("JWKS contains an invalid public key.") from None

            if declared_algorithm is not None and (
                declared_algorithm not in self._configuration.allowed_signing_algorithms
            ):
                raise JWKSFetchError("JWKS contains an unsupported key algorithm.")

            supported_keys += 1

        if supported_keys == 0:
            raise JWKSFetchError("JWKS contains no supported signing keys.")

    @staticmethod
    def _read_bounded_body(chunks: Iterator[bytes]) -> bytes:
        body = bytearray()

        for chunk in chunks:
            body.extend(chunk)
            if len(body) > _MAX_RESPONSE_BYTES:
                raise JWKSFetchError("JWKS response exceeds the size limit.")

        return bytes(body)
