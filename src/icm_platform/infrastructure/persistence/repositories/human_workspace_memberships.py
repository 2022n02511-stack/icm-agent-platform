"""SQLite repository for human workspace memberships."""

from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.engine import Row

from icm_platform.domain.primitives import (
    HumanWorkspaceMembershipId,
    PrincipalId,
    WorkspaceId,
)
from icm_platform.domain.workspaces import HumanWorkspaceMembership
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables.workspaces import (
    human_workspace_memberships,
)


class SQLiteHumanWorkspaceMembershipRepository:
    """Persist and retrieve human workspace memberships."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    def get(
        self,
        membership_id: HumanWorkspaceMembershipId,
    ) -> HumanWorkspaceMembership | None:
        statement = select(human_workspace_memberships).where(
            human_workspace_memberships.c.id == str(membership_id)
        )
        row = self._connection_provider.connection.execute(statement).one_or_none()
        return None if row is None else self._to_domain(row)

    def get_for_principal(
        self,
        workspace_id: WorkspaceId,
        principal_id: PrincipalId,
    ) -> HumanWorkspaceMembership | None:
        statement = select(human_workspace_memberships).where(
            human_workspace_memberships.c.workspace_id == str(workspace_id),
            human_workspace_memberships.c.principal_id == str(principal_id),
        )
        row = self._connection_provider.connection.execute(statement).one_or_none()
        return None if row is None else self._to_domain(row)

    def list_for_workspace(
        self,
        workspace_id: WorkspaceId,
    ) -> tuple[HumanWorkspaceMembership, ...]:
        statement = (
            select(human_workspace_memberships)
            .where(human_workspace_memberships.c.workspace_id == str(workspace_id))
            .order_by(
                human_workspace_memberships.c.created_at,
                human_workspace_memberships.c.id,
            )
        )
        rows = self._connection_provider.connection.execute(statement).all()
        return tuple(self._to_domain(row) for row in rows)

    def create(self, membership: HumanWorkspaceMembership) -> None:
        self._connection_provider.connection.execute(
            human_workspace_memberships.insert().values(
                id=str(membership.id),
                workspace_id=str(membership.workspace_id),
                principal_id=str(membership.principal_id),
                role=membership.role.value,
                status=membership.status.value,
                created_at=membership.created_at.isoformat(),
                updated_at=membership.updated_at.isoformat(),
            )
        )

    def update(self, membership: HumanWorkspaceMembership) -> None:
        current = self.get(membership.id)
        if current is None:
            raise ValueError(
                f"Human workspace membership '{membership.id}' does not exist."
            )

        if (
            current.workspace_id != membership.workspace_id
            or current.principal_id != membership.principal_id
            or current.created_at != membership.created_at
        ):
            raise ValueError("Membership update cannot change its identity.")

        result = self._connection_provider.connection.execute(
            update(human_workspace_memberships)
            .where(human_workspace_memberships.c.id == str(membership.id))
            .values(
                role=membership.role.value,
                status=membership.status.value,
                updated_at=membership.updated_at.isoformat(),
            )
        )
        if result.rowcount != 1:
            raise ValueError(
                f"Human workspace membership '{membership.id}' could not be updated."
            )

    @staticmethod
    def _to_domain(row: Row[Any]) -> HumanWorkspaceMembership:
        values = row._mapping
        return HumanWorkspaceMembership(
            id=HumanWorkspaceMembershipId(values["id"]),
            workspace_id=WorkspaceId(values["workspace_id"]),
            principal_id=PrincipalId(values["principal_id"]),
            role=values["role"],
            status=values["status"],
            created_at=datetime.fromisoformat(values["created_at"]),
            updated_at=datetime.fromisoformat(values["updated_at"]),
        )

    def list_for_principal(
        self,
        principal_id: PrincipalId,
    ) -> tuple[HumanWorkspaceMembership, ...]:
        statement = (
            select(human_workspace_memberships)
            .where(human_workspace_memberships.c.principal_id == str(principal_id))
            .order_by(
                human_workspace_memberships.c.workspace_id,
                human_workspace_memberships.c.created_at,
                human_workspace_memberships.c.id,
            )
        )
        rows = self._connection_provider.connection.execute(statement).all()
        return tuple(self._to_domain(row) for row in rows)
