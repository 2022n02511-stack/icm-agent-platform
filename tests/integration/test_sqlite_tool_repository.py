"""Tests for SQLite tool repository persistence."""

import pytest
from sqlalchemy.exc import IntegrityError

from icm_platform.domain.primitives import ToolId
from icm_platform.domain.tools import ToolDefinition
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories.tools import (
    SQLiteToolRepository,
)
from icm_platform.infrastructure.persistence.unit_of_work import SQLiteUnitOfWork


@pytest.fixture
def database(tmp_path):
    db = SQLiteDatabase(tmp_path / "tools.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture
def repository(database):
    return SQLiteToolRepository(database.connection_provider)


@pytest.fixture
def tool():
    return ToolDefinition(
        id=ToolId("tool-1"),
        name="File Reader",
        description="Reads files from an authorized workspace.",
        operations=("read", "list", "write"),
        approval_required_operations=("write",),
        operation_schemas={
            "read": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    )


def test_saves_and_retrieves_tool(database, repository, tool):
    with SQLiteUnitOfWork(database)():
        repository.save(tool)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(tool.id)

    assert restored == tool
    assert restored.operations == ("read", "list", "write")
    assert restored.operation_schemas == tool.operation_schemas
    assert restored.operation_schemas["read"]["required"] == ("path",)


def test_get_returns_none_for_missing_tool(database, repository):
    with SQLiteUnitOfWork(database)():
        assert repository.get(ToolId("missing")) is None


def test_rejects_duplicate_tool_id(database, repository, tool):
    changed = tool.model_copy(update={"name": "Different Name"})

    with SQLiteUnitOfWork(database)():
        repository.save(tool)

        with pytest.raises(IntegrityError):
            repository.save(changed)


def test_repository_requires_active_transaction(database, repository, tool):
    with pytest.raises(RuntimeError, match="active transaction"):
        repository.save(tool)

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.get(tool.id)
