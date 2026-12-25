"""SQLite repository for task identities and immutable revisions."""

import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Row

from icm_platform.domain.primitives import TaskId, TaskRevisionId, thaw_json
from icm_platform.domain.tasks import Task, TaskRevision
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables import task_revisions, tasks


class SQLiteTaskRepository:
    """Persist task identities and immutable revisions using SQLite."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    def get(self, task_id: TaskId) -> Task | None:
        """Retrieve a task by its stable identifier."""
        statement = select(tasks).where(tasks.c.id == task_id)
        row = self._connection_provider.connection.execute(statement).one_or_none()

        if row is None:
            return None

        return self._to_task(row)

    def save(self, task: Task) -> None:
        """Insert or update a task identity."""
        connection = self._connection_provider.connection

        values = {
            "id": str(task.id),
            "created_at": task.created_at.isoformat(),
            "current_revision_id": (
                str(task.current_revision_id)
                if task.current_revision_id is not None
                else None
            ),
            "status": task.status.value,
        }

        existing = connection.execute(
            select(tasks.c.id).where(tasks.c.id == task.id)
        ).one_or_none()

        if existing is None:
            connection.execute(tasks.insert().values(**values))
        else:
            connection.execute(
                tasks.update().where(tasks.c.id == task.id).values(**values)
            )

    def get_revision(self, revision_id: TaskRevisionId) -> TaskRevision | None:
        """Retrieve an exact immutable task revision."""
        statement = select(task_revisions).where(task_revisions.c.id == revision_id)
        row = self._connection_provider.connection.execute(statement).one_or_none()

        if row is None:
            return None

        return self._to_revision(row)

    def save_revision(self, revision: TaskRevision) -> None:
        """Insert a revision without permitting replacement."""
        values = {
            "id": str(revision.id),
            "task_id": str(revision.task_id),
            "revision_number": revision.revision_number,
            "name": revision.name,
            "description": revision.description,
            "instructions": revision.instructions,
            "input_schema": (
                json.dumps(
                    thaw_json(revision.input_schema),
                    separators=(",", ":"),
                    sort_keys=True,
                )
                if revision.input_schema is not None
                else None
            ),
            "expected_output_schema": (
                json.dumps(
                    thaw_json(revision.expected_output_schema),
                    separators=(",", ":"),
                    sort_keys=True,
                )
                if revision.expected_output_schema is not None
                else None
            ),
            "constraints": json.dumps(
                list(revision.constraints),
                separators=(",", ":"),
            ),
            "created_at": revision.created_at.isoformat(),
        }

        self._connection_provider.connection.execute(
            task_revisions.insert().values(**values)
        )

    def list_revisions(self, task_id: TaskId) -> list[TaskRevision]:
        """List task revisions in ascending revision-number order."""
        statement = (
            select(task_revisions)
            .where(task_revisions.c.task_id == task_id)
            .order_by(task_revisions.c.revision_number)
        )
        rows = self._connection_provider.connection.execute(statement)

        return [self._to_revision(row) for row in rows]

    @staticmethod
    def _to_task(row: Row[Any]) -> Task:
        values = row._mapping
        return Task(
            id=values["id"],
            created_at=datetime.fromisoformat(values["created_at"]),
            current_revision_id=values["current_revision_id"],
            status=values["status"],
        )

    @staticmethod
    def _to_revision(row: Row[Any]) -> TaskRevision:
        values = row._mapping
        return TaskRevision(
            id=values["id"],
            task_id=values["task_id"],
            revision_number=values["revision_number"],
            name=values["name"],
            description=values["description"],
            instructions=values["instructions"],
            input_schema=(
                json.loads(values["input_schema"])
                if values["input_schema"] is not None
                else None
            ),
            expected_output_schema=(
                json.loads(values["expected_output_schema"])
                if values["expected_output_schema"] is not None
                else None
            ),
            constraints=json.loads(values["constraints"]),
            created_at=datetime.fromisoformat(values["created_at"]),
        )
