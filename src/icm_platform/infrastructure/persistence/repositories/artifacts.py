"""SQLite repository for artifact persistence."""

import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Row

from icm_platform.domain.artifacts import Artifact
from icm_platform.domain.primitives import (
    ArtifactId,
    ExecutionAttemptId,
    thaw_json,
)
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables import artifacts


class SQLiteArtifactRepository:
    """Persist and retrieve artifact records using SQLite."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    def save(self, artifact: Artifact) -> None:
        """Insert an immutable artifact record."""
        values = {
            "id": str(artifact.id),
            "execution_id": str(artifact.execution_id),
            "attempt_id": str(artifact.attempt_id),
            "name": artifact.name,
            "media_type": artifact.media_type,
            "content_digest": artifact.content_digest,
            "size_bytes": artifact.size_bytes,
            "storage_ref": artifact.storage_ref,
            "created_at": artifact.created_at.isoformat(),
            "supersedes_artifact_id": (
                str(artifact.supersedes_artifact_id)
                if artifact.supersedes_artifact_id is not None
                else None
            ),
            "metadata": json.dumps(
                thaw_json(artifact.metadata),
                separators=(",", ":"),
                sort_keys=True,
            ),
        }

        self._connection_provider.connection.execute(
            artifacts.insert().values(**values)
        )

    def get(self, artifact_id: ArtifactId) -> Artifact | None:
        """Retrieve an artifact by its stable identifier."""
        statement = select(artifacts).where(artifacts.c.id == artifact_id)
        row = self._connection_provider.connection.execute(statement).one_or_none()

        if row is None:
            return None

        return self._to_domain(row)

    def list_by_attempt(
        self,
        attempt_id: ExecutionAttemptId,
    ) -> list[Artifact]:
        """List artifacts produced by an attempt in deterministic order."""
        statement = (
            select(artifacts)
            .where(artifacts.c.attempt_id == attempt_id)
            .order_by(artifacts.c.created_at, artifacts.c.id)
        )
        rows = self._connection_provider.connection.execute(statement).all()

        return [self._to_domain(row) for row in rows]

    @staticmethod
    def _to_domain(row: Row[Any]) -> Artifact:
        """Reconstruct an immutable artifact domain object."""
        values = row._mapping

        return Artifact(
            id=values["id"],
            execution_id=values["execution_id"],
            attempt_id=values["attempt_id"],
            name=values["name"],
            media_type=values["media_type"],
            content_digest=values["content_digest"],
            size_bytes=values["size_bytes"],
            storage_ref=values["storage_ref"],
            created_at=datetime.fromisoformat(values["created_at"]),
            supersedes_artifact_id=values["supersedes_artifact_id"],
            metadata=json.loads(values["metadata"]),
        )
