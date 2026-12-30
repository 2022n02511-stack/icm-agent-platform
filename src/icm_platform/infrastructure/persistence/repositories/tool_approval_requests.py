"""SQLite repository for tool approval requests."""

from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.engine import Row

from icm_platform.domain.primitives import (
    ApprovalRequestId,
    ToolInvocationId,
)
from icm_platform.domain.tools import (
    ToolApprovalRequest,
    ToolApprovalStatus,
)
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables import (
    tool_approval_requests,
)


class SQLiteToolApprovalRequestRepository:
    """Persist and retrieve invocation-specific approval requests."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    def get(
        self,
        request_id: ApprovalRequestId,
    ) -> ToolApprovalRequest | None:
        """Retrieve an approval request by its identifier."""
        statement = select(tool_approval_requests).where(
            tool_approval_requests.c.id == request_id
        )
        row = self._connection_provider.connection.execute(statement).one_or_none()

        return None if row is None else self._to_domain(row)

    def get_by_invocation(
        self,
        invocation_id: ToolInvocationId,
    ) -> ToolApprovalRequest | None:
        """Retrieve the approval request for an invocation."""
        statement = select(tool_approval_requests).where(
            tool_approval_requests.c.invocation_id == invocation_id
        )
        row = self._connection_provider.connection.execute(statement).one_or_none()

        return None if row is None else self._to_domain(row)

    def create(self, request: ToolApprovalRequest) -> None:
        """Insert a new pending approval request."""
        if request.status != ToolApprovalStatus.PENDING:
            raise ValueError("New approval requests must be pending.")

        self._connection_provider.connection.execute(
            tool_approval_requests.insert().values(
                id=str(request.id),
                invocation_id=str(request.invocation_id),
                execution_id=str(request.execution_id),
                attempt_id=str(request.attempt_id),
                tool_id=str(request.tool_id),
                operation=request.operation,
                requested_by_principal_id=str(request.requested_by_principal_id),
                status=request.status.value,
                created_at=request.created_at.isoformat(),
                expires_at=(
                    None
                    if request.expires_at is None
                    else request.expires_at.isoformat()
                ),
                resolved_by_principal_id=None,
                resolved_at=None,
            )
        )

    def resolve(self, request: ToolApprovalRequest) -> None:
        """Persist a terminal transition from pending."""
        if request.status == ToolApprovalStatus.PENDING:
            raise ValueError("An approval request must resolve to a terminal status.")

        if request.resolved_at is None:
            raise ValueError(
                "A resolved approval request must have a resolution timestamp."
            )

        result = self._connection_provider.connection.execute(
            update(tool_approval_requests)
            .where(
                tool_approval_requests.c.id == request.id,
                tool_approval_requests.c.status == ToolApprovalStatus.PENDING,
            )
            .values(
                status=request.status.value,
                resolved_by_principal_id=(
                    None
                    if request.resolved_by_principal_id is None
                    else str(request.resolved_by_principal_id)
                ),
                resolved_at=request.resolved_at.isoformat(),
            )
        )

        if result.rowcount != 1:
            raise ValueError(
                f"Tool approval request '{request.id}' "
                "does not exist or is already resolved."
            )

    @staticmethod
    def _to_domain(row: Row[Any]) -> ToolApprovalRequest:
        """Reconstruct an immutable approval request."""
        values = row._mapping
        return ToolApprovalRequest(
            id=values["id"],
            invocation_id=values["invocation_id"],
            execution_id=values["execution_id"],
            attempt_id=values["attempt_id"],
            tool_id=values["tool_id"],
            operation=values["operation"],
            requested_by_principal_id=values["requested_by_principal_id"],
            status=values["status"],
            created_at=datetime.fromisoformat(values["created_at"]),
            expires_at=(
                None
                if values["expires_at"] is None
                else datetime.fromisoformat(values["expires_at"])
            ),
            resolved_by_principal_id=values["resolved_by_principal_id"],
            resolved_at=(
                None
                if values["resolved_at"] is None
                else datetime.fromisoformat(values["resolved_at"])
            ),
        )
