"""SQLite repository for tool invocation reconciliations."""

from datetime import datetime

from sqlalchemy import insert, select
from sqlalchemy.engine import Row

from icm_platform.domain.primitives import ToolInvocationId
from icm_platform.domain.tools import (
    ToolInvocationReconciliation,
    ToolInvocationStatus,
)
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables import (
    tool_invocation_reconciliations,
)


class SQLiteToolInvocationReconciliationRepository:
    """Persist and retrieve tool invocation reconciliation records."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    def get(
        self,
        reservation_id: ToolInvocationId,
    ) -> ToolInvocationReconciliation | None:
        """Retrieve reconciliation for a reservation."""
        statement = select(tool_invocation_reconciliations).where(
            tool_invocation_reconciliations.c.reservation_id == reservation_id
        )
        row = self._connection_provider.connection.execute(statement).one_or_none()

        return None if row is None else self._to_domain(row)

    def create(self, reconciliation: ToolInvocationReconciliation) -> None:
        """Insert an immutable reconciliation record."""
        if reconciliation.status == ToolInvocationStatus.RESERVED:
            raise ValueError("Reconciliation requires a terminal status.")

        self._connection_provider.connection.execute(
            insert(tool_invocation_reconciliations).values(
                reservation_id=str(reconciliation.reservation_id),
                status=reconciliation.status.value,
                reconciled_at=reconciliation.reconciled_at.isoformat(),
            )
        )

    @staticmethod
    def _to_domain(row: Row[object]) -> ToolInvocationReconciliation:
        """Reconstruct an immutable reconciliation record."""
        values = row._mapping
        return ToolInvocationReconciliation(
            reservation_id=values["reservation_id"],
            status=values["status"],
            reconciled_at=datetime.fromisoformat(values["reconciled_at"]),
        )
