"""SQLite repository for execution aggregates."""

import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Row

from icm_platform.domain.executions import Execution, ExecutionRequest
from icm_platform.domain.primitives import (
    ExecutionId,
    thaw_json,
)
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables import executions


class SQLiteExecutionRepository:
    """Persist and retrieve execution aggregates using SQLite."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    def get(self, execution_id: ExecutionId) -> Execution | None:
        """Retrieve an execution by its stable identifier."""
        statement = select(executions).where(executions.c.id == execution_id)
        row = self._connection_provider.connection.execute(statement).one_or_none()

        if row is None:
            return None

        return self._to_domain(row)

    def save(self, execution: Execution) -> None:
        """Insert or update an execution."""
        connection = self._connection_provider.connection

        values = {
            "id": str(execution.id),
            "initiated_by_principal_id": str(execution.initiated_by_principal_id),
            "request": json.dumps(
                {
                    "agent_revision_id": str(execution.request.agent_revision_id),
                    "task_revision_id": str(execution.request.task_revision_id),
                    "runtime_id": str(execution.request.runtime_id),
                    "runtime_revision_id": str(execution.request.runtime_revision_id),
                    "model_config_snapshot_id": str(
                        execution.request.model_config_snapshot_id
                    ),
                    "workspace_capture": execution.request.workspace_capture.model_dump(
                        mode="json"
                    ),
                    "policy": {
                        "timeout_seconds": execution.request.policy.timeout_seconds,
                        "max_retries": execution.request.policy.max_retries,
                        "retry_delay_seconds": (
                            execution.request.policy.retry_delay_seconds
                        ),
                        "max_tool_calls": execution.request.policy.max_tool_calls,
                        "resource_limits": thaw_json(
                            execution.request.policy.resource_limits
                        ),
                        "metadata": thaw_json(execution.request.policy.metadata),
                    },
                    "input": thaw_json(execution.request.input),
                    "stage_path": execution.request.stage_path,
                },
                separators=(",", ":"),
                sort_keys=True,
            ),
            "created_at": execution.created_at.isoformat(),
            "status": execution.status.value,
            "current_attempt_id": (
                str(execution.current_attempt_id)
                if execution.current_attempt_id is not None
                else None
            ),
            "recovered_from_execution_id": (
                str(execution.recovered_from_execution_id)
                if execution.recovered_from_execution_id is not None
                else None
            ),
        }

        existing = connection.execute(
            select(executions.c.id).where(executions.c.id == execution.id)
        ).one_or_none()

        if existing is None:
            connection.execute(executions.insert().values(**values))
        else:
            connection.execute(
                executions.update()
                .where(executions.c.id == execution.id)
                .values(**values)
            )

    @staticmethod
    def _to_domain(row: Row[Any]) -> Execution:
        """Reconstruct an immutable execution domain object."""
        values = row._mapping

        return Execution(
            id=values["id"],
            initiated_by_principal_id=values["initiated_by_principal_id"],
            request=ExecutionRequest.model_validate(json.loads(values["request"])),
            created_at=datetime.fromisoformat(values["created_at"]),
            status=values["status"],
            current_attempt_id=values["current_attempt_id"],
            recovered_from_execution_id=values["recovered_from_execution_id"],
        )
