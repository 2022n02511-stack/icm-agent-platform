"""SQLite repository for workspace-scoped tool approver designations."""

from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.engine import Row

from icm_platform.domain.primitives import PrincipalId, WorkspaceId
from icm_platform.domain.tools import ToolApproverDesignation
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables.tools import (
    tool_approver_designations,
)


class SQLiteToolApproverDesignationRepository:
    """Persist and retrieve workspace-scoped approver designations."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    def get(self, designation_id: str) -> ToolApproverDesignation | None:
        """Retrieve a designation by its identifier."""
        statement = select(tool_approver_designations).where(
            tool_approver_designations.c.id == designation_id
        )
        row = self._connection_provider.connection.execute(statement).one_or_none()

        return None if row is None else self._to_domain(row)

    def list_for_workspace(
        self,
        workspace_id: WorkspaceId,
    ) -> tuple[ToolApproverDesignation, ...]:
        """Retrieve all designations for a workspace."""
        statement = (
            select(tool_approver_designations)
            .where(tool_approver_designations.c.workspace_id == workspace_id)
            .order_by(
                tool_approver_designations.c.designated_at,
                tool_approver_designations.c.id,
            )
        )
        rows = self._connection_provider.connection.execute(statement).all()

        return tuple(self._to_domain(row) for row in rows)

    def get_active(
        self,
        workspace_id: WorkspaceId,
        principal_id: PrincipalId,
    ) -> ToolApproverDesignation | None:
        """Retrieve an active designation for a principal in a workspace."""
        statement = select(tool_approver_designations).where(
            tool_approver_designations.c.workspace_id == workspace_id,
            tool_approver_designations.c.principal_id == principal_id,
            tool_approver_designations.c.revoked_at.is_(None),
        )
        row = self._connection_provider.connection.execute(statement).one_or_none()

        return None if row is None else self._to_domain(row)

    def create(self, designation: ToolApproverDesignation) -> None:
        """Insert a new active designation."""
        if designation.revoked_at is not None:
            raise ValueError("New tool approver designations must be active.")

        self._connection_provider.connection.execute(
            tool_approver_designations.insert().values(
                id=designation.id,
                workspace_id=str(designation.workspace_id),
                principal_id=str(designation.principal_id),
                designated_by_principal_id=str(designation.designated_by_principal_id),
                designated_at=designation.designated_at.isoformat(),
                revoked_at=None,
                revoked_by_principal_id=None,
            )
        )

    def revoke(self, designation: ToolApproverDesignation) -> None:
        """Persist a revocation from the active state."""
        if designation.revoked_at is None:
            raise ValueError("A revoked designation must have a revocation timestamp.")

        if designation.revoked_by_principal_id is None:
            raise ValueError("A revoked designation must identify its revoker.")

        current = self.get(designation.id)
        if current is None or current.revoked_at is not None:
            raise ValueError(
                f"Tool approver designation '{designation.id}' "
                "does not exist or is already revoked."
            )

        if (
            current.workspace_id != designation.workspace_id
            or current.principal_id != designation.principal_id
            or current.designated_by_principal_id
            != designation.designated_by_principal_id
            or current.designated_at != designation.designated_at
        ):
            raise ValueError("Revocation does not match the persisted designation.")

        result = self._connection_provider.connection.execute(
            update(tool_approver_designations)
            .where(
                tool_approver_designations.c.id == designation.id,
                tool_approver_designations.c.revoked_at.is_(None),
            )
            .values(
                revoked_at=designation.revoked_at.isoformat(),
                revoked_by_principal_id=str(designation.revoked_by_principal_id),
            )
        )

        if result.rowcount != 1:
            raise ValueError(
                f"Tool approver designation '{designation.id}' "
                "does not exist or is already revoked."
            )

    @staticmethod
    def _to_domain(row: Row[Any]) -> ToolApproverDesignation:
        """Reconstruct an immutable designation."""
        values = row._mapping
        return ToolApproverDesignation(
            id=values["id"],
            workspace_id=values["workspace_id"],
            principal_id=values["principal_id"],
            designated_by_principal_id=values["designated_by_principal_id"],
            designated_at=datetime.fromisoformat(values["designated_at"]),
            revoked_at=(
                None
                if values["revoked_at"] is None
                else datetime.fromisoformat(values["revoked_at"])
            ),
            revoked_by_principal_id=values["revoked_by_principal_id"],
        )
