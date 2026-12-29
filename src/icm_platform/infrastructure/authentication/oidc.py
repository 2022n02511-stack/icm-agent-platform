"""OpenID Connect ID-token authentication."""

from authlib.oauth2.claims import ClaimsOption
from authlib.oidc.core import IDToken
from joserfc import jws, jwt
from joserfc.jws import JWSRegistry

from icm_platform.application.authentication import (
    AuthenticatedExternalIdentity,
    AuthenticationError,
    AuthenticationProvider,
    AuthenticationRequest,
)
from icm_platform.infrastructure.authentication.configuration import (
    OIDCProviderConfiguration,
)
from icm_platform.infrastructure.authentication.jwks import JWKSProvider

_CLOCK_LEEWAY_SECONDS = 60


class OIDCAuthenticationProvider(AuthenticationProvider):
    """Authenticate ID tokens issued by one configured trusted provider."""

    def __init__(
        self,
        configuration: OIDCProviderConfiguration,
        jwks_provider: JWKSProvider,
    ) -> None:
        self._configuration = configuration
        self._jwks_provider = jwks_provider
        self._registry = JWSRegistry(
            algorithms=configuration.allowed_signing_algorithms,
            strict_check_header=True,
        )

    def authenticate(
        self,
        request: AuthenticationRequest,
    ) -> AuthenticatedExternalIdentity:
        """Verify an ID token and return its trusted external identity."""
        try:
            return self._authenticate(request)
        except AuthenticationError:
            raise
        except Exception:
            raise AuthenticationError("Authentication failed.") from None

    def _authenticate(
        self,
        request: AuthenticationRequest,
    ) -> AuthenticatedExternalIdentity:

        if not request.expected_nonce.strip():
            raise AuthenticationError("Authentication failed.")

        compact = jws.extract_compact(
            request.id_token.encode("ascii"),
            registry=self._registry,
        )
        header = compact.headers()

        algorithm = header.get("alg")
        kid = header.get("kid")

        if algorithm not in self._configuration.allowed_signing_algorithms:
            raise AuthenticationError("Authentication failed.")

        if not isinstance(kid, str) or not kid:
            raise AuthenticationError("Authentication failed.")

        key_set = self._jwks_provider.get_key_set()
        matching_keys = [key for key in key_set.keys if key.kid == kid]

        if not matching_keys:
            key_set = self._jwks_provider.get_key_set(refresh=True)
            matching_keys = [key for key in key_set.keys if key.kid == kid]

        if len(matching_keys) != 1:
            raise AuthenticationError("Authentication failed.")

        key = matching_keys[0]

        if key.alg is not None and key.alg != algorithm:
            raise AuthenticationError("Authentication failed.")

        verified_token = jwt.decode(
            request.id_token,
            key,
            algorithms=self._configuration.allowed_signing_algorithms,
            registry=self._registry,
        )

        options: dict[str, ClaimsOption] = {
            "iss": {
                "essential": True,
                "value": self._configuration.issuer,
            },
            "sub": {"essential": True},
            "aud": {
                "essential": True,
                "values": [self._configuration.client_id],
            },
            "exp": {"essential": True},
            "iat": {"essential": True},
        }

        id_token = IDToken(
            verified_token.claims,
            verified_token.header,
            options=options,
            params={
                "client_id": self._configuration.client_id,
                "nonce": request.expected_nonce,
            },
        )
        id_token.validate(leeway=_CLOCK_LEEWAY_SECONDS)

        return AuthenticatedExternalIdentity(
            issuer=id_token["iss"],
            subject=id_token["sub"],
        )
