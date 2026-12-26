"""Environment-backed credential resolution."""

import os


class EnvironmentCredentialResolver:
    """Resolve credentials from environment-variable references."""

    PREFIX = "env://"

    def resolve(self, credential_ref: str) -> str:
        """Resolve an env://VARIABLE_NAME reference."""
        if not isinstance(credential_ref, str):
            raise TypeError("Credential reference must be a string.")

        if not credential_ref.startswith(self.PREFIX):
            raise ValueError("Unsupported credential reference scheme.")

        variable_name = credential_ref.removeprefix(self.PREFIX)

        if not variable_name or not variable_name.isidentifier():
            raise ValueError("Invalid environment variable reference.")

        value = os.environ.get(variable_name)

        if value is None or not value.strip():
            raise LookupError(
                f"Credential environment variable is missing or empty: {variable_name}"
            )

        return value
