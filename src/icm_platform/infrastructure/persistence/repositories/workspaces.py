"""SQLite repository for workspaces and workspace snapshots."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Row, select
from sqlalchemy.engine import Connection

from icm_platform.domain.workspaces import (
    Workspace,
    WorkspaceSnapshot,
    WorkspaceSnapshotFile,
)
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables.workspaces import (
    workspace_snapshot_files,
    workspace_snapshots,
    workspaces,
)


class SQLiteWorkspaceRepository:
    """Persist workspace identities and immutable snapshot aggregates."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    @property
    def _connection(self) -> Connection:
        return self._connection_provider.connection

    def get_workspace(self, workspace_id: str) -> Workspace | None:
        row = self._connection.execute(
            select(workspaces).where(workspaces.c.id == str(workspace_id))
        ).first()
        return self._workspace_from_row(row) if row is not None else None

    def save_workspace(self, workspace: Workspace) -> None:
        values = {
            "id": str(workspace.id),
            "founding_owner_principal_id": str(workspace.founding_owner_principal_id),
            "created_at": workspace.created_at.isoformat(),
            "status": workspace.status.value,
        }
        existing = self._connection.execute(
            select(workspaces.c.id).where(workspaces.c.id == values["id"])
        ).first()

        if existing is None:
            self._connection.execute(workspaces.insert().values(**values))
        else:
            self._connection.execute(
                workspaces.update()
                .where(workspaces.c.id == values["id"])
                .values(**values)
            )

    def get_snapshot(self, snapshot_id: str) -> WorkspaceSnapshot | None:
        row = self._connection.execute(
            select(workspace_snapshots).where(
                workspace_snapshots.c.id == str(snapshot_id)
            )
        ).first()

        if row is None:
            return None

        files = self._connection.execute(
            select(workspace_snapshot_files)
            .where(workspace_snapshot_files.c.snapshot_id == str(snapshot_id))
            .order_by(workspace_snapshot_files.c.path)
        ).all()

        return self._snapshot_from_rows(row, files)

    def save_snapshot(self, snapshot: WorkspaceSnapshot) -> None:
        self._connection.execute(
            workspace_snapshots.insert().values(
                id=str(snapshot.id),
                workspace_id=str(snapshot.workspace_id),
                version=snapshot.version,
                content_digest=snapshot.content_digest,
                created_at=snapshot.created_at.isoformat(),
                created_by=(
                    str(snapshot.created_by)
                    if snapshot.created_by is not None
                    else None
                ),
            )
        )

        if snapshot.files:
            self._connection.execute(
                workspace_snapshot_files.insert(),
                [
                    {
                        "snapshot_id": str(snapshot.id),
                        "path": file.path,
                        "content_digest": file.content_digest,
                        "size_bytes": file.size_bytes,
                        "storage_ref": file.storage_ref,
                    }
                    for file in snapshot.files
                ],
            )

    def list_snapshots(self, workspace_id: str) -> tuple[WorkspaceSnapshot, ...]:
        rows = self._connection.execute(
            select(workspace_snapshots)
            .where(workspace_snapshots.c.workspace_id == str(workspace_id))
            .order_by(workspace_snapshots.c.version)
        ).all()

        snapshots: list[WorkspaceSnapshot] = []
        for row in rows:
            files = self._connection.execute(
                select(workspace_snapshot_files)
                .where(workspace_snapshot_files.c.snapshot_id == row._mapping["id"])
                .order_by(workspace_snapshot_files.c.path)
            ).all()
            snapshots.append(self._snapshot_from_rows(row, files))

        return tuple(snapshots)

    @staticmethod
    def _workspace_from_row(row: Row[Any]) -> Workspace:
        values = row._mapping
        return Workspace(
            id=values["id"],
            founding_owner_principal_id=values["founding_owner_principal_id"],
            created_at=datetime.fromisoformat(values["created_at"]),
            status=values["status"],
        )

    @staticmethod
    def _snapshot_from_rows(
        row: Row[Any],
        file_rows: Sequence[Row[Any]],
    ) -> WorkspaceSnapshot:
        values = row._mapping
        files = tuple(
            WorkspaceSnapshotFile(
                path=file._mapping["path"],
                content_digest=file._mapping["content_digest"],
                size_bytes=file._mapping["size_bytes"],
                storage_ref=file._mapping["storage_ref"],
            )
            for file in file_rows
        )
        return WorkspaceSnapshot(
            id=values["id"],
            workspace_id=values["workspace_id"],
            version=values["version"],
            content_digest=values["content_digest"],
            created_at=datetime.fromisoformat(values["created_at"]),
            created_by=values["created_by"],
            files=files,
        )
