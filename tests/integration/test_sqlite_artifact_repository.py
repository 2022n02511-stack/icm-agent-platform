"""Tests for SQLite artifact repository persistence."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError

from icm_platform.domain.artifacts import Artifact
from icm_platform.domain.primitives import (
    ArtifactId,
    ExecutionAttemptId,
    ExecutionId,
    PrincipalId,
)
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories.artifacts import (
    SQLiteArtifactRepository,
)
from icm_platform.infrastructure.persistence.tables import (
    execution_attempts,
    executions,
)
from icm_platform.infrastructure.persistence.tables.identities import principals
from icm_platform.infrastructure.persistence.unit_of_work import SQLiteUnitOfWork

CREATED_AT = datetime(2026, 12, 25, tzinfo=UTC)
INITIATED_BY = PrincipalId("principal-1")


@pytest.fixture
def database(tmp_path):
    db = SQLiteDatabase(tmp_path / "artifacts.db")
    metadata.create_all(db.engine)

    with db.engine.begin() as connection:
        connection.execute(
            insert(principals).values(
                id=INITIATED_BY,
                type="human",
                status="active",
                created_at=CREATED_AT.isoformat(),
            )
        )
        connection.execute(
            insert(executions).values(
                id="execution-1",
                initiated_by_principal_id=INITIATED_BY,
                request="{}",
                created_at=CREATED_AT.isoformat(),
                status="succeeded",
                current_attempt_id=None,
            )
        )
        connection.execute(
            insert(execution_attempts).values(
                id="attempt-1",
                execution_id="execution-1",
                attempt_number=1,
                status="succeeded",
                created_at=CREATED_AT.isoformat(),
                started_at=CREATED_AT.isoformat(),
                finished_at=CREATED_AT.isoformat(),
                recovered_from_attempt_id=None,
            )
        )
        connection.execute(
            executions.update()
            .where(executions.c.id == "execution-1")
            .values(current_attempt_id="attempt-1")
        )

    yield db
    db.close()


@pytest.fixture
def repository(database):
    return SQLiteArtifactRepository(database.connection_provider)


def make_artifact(**overrides: object) -> Artifact:
    values: dict[str, object] = {
        "id": ArtifactId("artifact-1"),
        "execution_id": ExecutionId("execution-1"),
        "attempt_id": ExecutionAttemptId("attempt-1"),
        "name": "report.json",
        "media_type": "application/json",
        "content_digest": "a" * 64,
        "size_bytes": 128,
        "storage_ref": "sha256:" + "a" * 64,
        "created_at": CREATED_AT,
        "metadata": {"provider": "test", "version": 1},
    }
    values.update(overrides)
    return Artifact.model_validate(values)


def test_saves_and_retrieves_artifact(database, repository):
    artifact = make_artifact()

    with SQLiteUnitOfWork(database)():
        repository.save(artifact)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(artifact.id)

    assert restored == artifact


def test_get_returns_none_for_missing_artifact(database, repository):
    with SQLiteUnitOfWork(database)():
        assert repository.get(ArtifactId("missing")) is None


def test_lists_artifacts_by_attempt_in_deterministic_order(
    database,
    repository,
):
    second = make_artifact(
        id=ArtifactId("artifact-2"),
        name="second.json",
    )
    first = make_artifact()

    with SQLiteUnitOfWork(database)():
        repository.save(second)
        repository.save(first)

    with SQLiteUnitOfWork(database)():
        restored = repository.list_by_attempt(ExecutionAttemptId("attempt-1"))

    assert [artifact.id for artifact in restored] == [
        ArtifactId("artifact-1"),
        ArtifactId("artifact-2"),
    ]


def test_returns_empty_list_for_attempt_without_artifacts(
    database,
    repository,
):
    with SQLiteUnitOfWork(database)():
        assert repository.list_by_attempt(ExecutionAttemptId("attempt-1")) == []


def test_rejects_duplicate_artifact_id(database, repository):
    artifact = make_artifact()

    with SQLiteUnitOfWork(database)():
        repository.save(artifact)

        with pytest.raises(IntegrityError):
            repository.save(artifact)


def test_rejects_artifact_for_missing_attempt(database, repository):
    artifact = make_artifact(attempt_id=ExecutionAttemptId("missing"))

    with SQLiteUnitOfWork(database)():
        with pytest.raises(IntegrityError):
            repository.save(artifact)


def test_rejects_mismatched_execution_and_attempt(database, repository):
    with database.engine.begin() as connection:
        connection.execute(
            insert(executions).values(
                id="execution-2",
                initiated_by_principal_id=INITIATED_BY,
                request="{}",
                created_at=CREATED_AT.isoformat(),
                status="succeeded",
                current_attempt_id=None,
            )
        )

    artifact = make_artifact(execution_id=ExecutionId("execution-2"))

    with SQLiteUnitOfWork(database)():
        with pytest.raises(IntegrityError):
            repository.save(artifact)


def test_rejects_missing_superseded_artifact(database, repository):
    artifact = make_artifact(
        supersedes_artifact_id=ArtifactId("missing"),
    )

    with SQLiteUnitOfWork(database)():
        with pytest.raises(IntegrityError):
            repository.save(artifact)


def test_repository_requires_active_transaction(database, repository):
    with pytest.raises(RuntimeError, match="active transaction"):
        repository.get(ArtifactId("artifact-1"))

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.save(make_artifact())

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.list_by_attempt(ExecutionAttemptId("attempt-1"))


def test_artifact_metadata_round_trips_as_immutable_json(
    database,
    repository,
):
    artifact = make_artifact(
        metadata={
            "details": {"enabled": True},
            "tags": ["report", "json"],
        }
    )

    with SQLiteUnitOfWork(database)():
        repository.save(artifact)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(artifact.id)

    assert restored == artifact
    assert restored is not None
    assert restored.metadata == artifact.metadata
