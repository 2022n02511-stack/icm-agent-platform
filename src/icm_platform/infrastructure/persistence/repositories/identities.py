"""SQLite repository for platform principals and external identities."""

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Row

from icm_platform.domain.identities import (
    ExternalIdentity,
    Principal,
)
from icm_platform.domain.primitives import PrincipalId
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables import (
    external_identities,
    principals,
)


class SQLiteIdentityRepository:
    """Persist principals and their external identity mappings."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    def get_principal(self, principal_id: PrincipalId) -> Principal | None:
        statement = select(principals).where(principals.c.id == principal_id)
        row = self._connection_provider.connection.execute(statement).one_or_none()

        if row is None:
            return None

        return self._to_principal(row)

    def save_principal(self, principal: Principal) -> None:
        """Insert a principal without allowing replacement."""
        self._connection_provider.connection.execute(
            principals.insert().values(
                id=str(principal.id),
                type=principal.type.value,
                status=principal.status.value,
                created_at=principal.created_at.isoformat(),
            )
        )

    def update_principal(self, principal: Principal) -> None:
        """Update principal status without changing its identity."""
        current = self.get_principal(principal.id)
        if current is None:
            raise ValueError(f"Principal '{principal.id}' does not exist.")

        if current.type != principal.type or current.created_at != principal.created_at:
            raise ValueError("Principal update cannot change its identity.")

        result = self._connection_provider.connection.execute(
            principals.update()
            .where(principals.c.id == str(principal.id))
            .values(status=principal.status.value)
        )
        if result.rowcount != 1:
            raise ValueError(f"Principal '{principal.id}' could not be updated.")

    def get_external_identity(
        self,
        issuer: str,
        subject: str,
    ) -> ExternalIdentity | None:
        statement = select(external_identities).where(
            external_identities.c.issuer == issuer,
            external_identities.c.subject == subject,
        )
        row = self._connection_provider.connection.execute(statement).one_or_none()

        if row is None:
            return None

        return self._to_external_identity(row)

    def save_external_identity(self, identity: ExternalIdentity) -> None:
        """Insert an external identity without allowing remapping."""
        self._connection_provider.connection.execute(
            external_identities.insert().values(
                issuer=identity.issuer,
                subject=identity.subject,
                principal_id=str(identity.principal_id),
                created_at=identity.created_at.isoformat(),
            )
        )

    @staticmethod
    def _to_principal(row: Row[Any]) -> Principal:
        values = row._mapping
        return Principal(
            id=PrincipalId(values["id"]),
            type=values["type"],
            status=values["status"],
            created_at=datetime.fromisoformat(values["created_at"]),
        )

    @staticmethod
    def _to_external_identity(row: Row[Any]) -> ExternalIdentity:
        values = row._mapping
        return ExternalIdentity(
            issuer=values["issuer"],
            subject=values["subject"],
            principal_id=PrincipalId(values["principal_id"]),
            created_at=datetime.fromisoformat(values["created_at"]),
        )
