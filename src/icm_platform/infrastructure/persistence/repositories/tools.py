"""SQLite repository for registered tool definitions."""

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Row

from icm_platform.domain.primitives import ToolId, thaw_json
from icm_platform.domain.tools import ToolDefinition
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables import tools


class SQLiteToolRepository:
    """Persist registered tool definitions using SQLite."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    def get(self, tool_id: ToolId) -> ToolDefinition | None:
        """Retrieve a registered tool by its identifier."""
        statement = select(tools).where(tools.c.id == tool_id)
        row = self._connection_provider.connection.execute(statement).one_or_none()

        if row is None:
            return None

        return self._to_tool(row)

    def save(self, tool: ToolDefinition) -> None:
        """Insert a tool definition without permitting replacement."""
        values = {
            "id": str(tool.id),
            "name": tool.name,
            "description": tool.description,
            "operations": json.dumps(list(tool.operations), separators=(",", ":")),
            "approval_required_operations": json.dumps(
                list(tool.approval_required_operations),
                separators=(",", ":"),
            ),
            "operation_schemas": json.dumps(
                thaw_json(tool.operation_schemas),
                separators=(",", ":"),
            ),
        }

        self._connection_provider.connection.execute(tools.insert().values(**values))

    @staticmethod
    def _to_tool(row: Row[Any]) -> ToolDefinition:
        values = row._mapping
        return ToolDefinition(
            id=values["id"],
            name=values["name"],
            description=values["description"],
            operations=tuple(json.loads(values["operations"])),
            approval_required_operations=tuple(
                json.loads(values["approval_required_operations"])
            ),
            operation_schemas=json.loads(values["operation_schemas"]),
        )
