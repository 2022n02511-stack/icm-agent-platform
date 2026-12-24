"""Tests for task identity and immutable revision models."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from icm_platform.domain.primitives import FrozenObject
from icm_platform.domain.tasks import Task, TaskRevision, TaskStatus


def make_revision(**overrides: object) -> TaskRevision:
    values: dict[str, object] = {
        "id": "task-revision-1",
        "task_id": "task-1",
        "revision_number": 1,
        "name": "Research Task",
        "description": "A task for research.",
        "instructions": "Research the given topic and summarize findings.",
        "input_schema": {"topic": {"type": "string"}},
        "expected_output_schema": {"summary": {"type": "string"}},
        "constraints": ["Use reliable sources", "Cite references"],
        "created_at": datetime(2026, 12, 24, tzinfo=UTC),
    }
    values.update(overrides)
    return TaskRevision.model_validate(values)


def test_task_has_stable_identity_and_default_status() -> None:
    task = Task(
        id="task-1",
        created_at=datetime(2026, 12, 24, tzinfo=UTC),
    )

    assert task.id == "task-1"
    assert task.current_revision_id is None
    assert task.status is TaskStatus.ACTIVE


def test_task_can_reference_current_revision() -> None:
    task = Task(
        id="task-1",
        created_at=datetime(2026, 12, 24, tzinfo=UTC),
        current_revision_id="task-revision-2",
    )

    assert task.current_revision_id == "task-revision-2"


def test_task_is_frozen() -> None:
    task = Task(
        id="task-1",
        created_at=datetime(2026, 12, 24, tzinfo=UTC),
    )

    with pytest.raises(ValidationError):
        task.status = TaskStatus.ARCHIVED  # type: ignore[misc]


def test_task_revision_preserves_definition() -> None:
    revision = make_revision()

    assert revision.name == "Research Task"
    assert revision.revision_number == 1
    assert revision.instructions.startswith("Research the given topic")
    assert revision.constraints == (
        "Use reliable sources",
        "Cite references",
    )


def test_task_revision_schemas_are_deeply_immutable() -> None:
    revision = make_revision()

    assert isinstance(revision.input_schema, FrozenObject)
    assert isinstance(revision.expected_output_schema, FrozenObject)

    nested = revision.input_schema["topic"]
    assert isinstance(nested, FrozenObject)

    with pytest.raises(TypeError):
        revision.input_schema["new_key"] = True  # type: ignore[index]


def test_task_revision_allows_optional_schemas() -> None:
    revision = make_revision(
        input_schema=None,
        expected_output_schema=None,
    )

    assert revision.input_schema is None
    assert revision.expected_output_schema is None


@pytest.mark.parametrize(
    "field",
    ["input_schema", "expected_output_schema"],
)
def test_task_revision_rejects_non_object_schemas(field: str) -> None:
    with pytest.raises(ValidationError, match="JSON objects"):
        make_revision(**{field: ["not", "an", "object"]})


def test_task_revision_rejects_empty_name() -> None:
    with pytest.raises(ValidationError, match="Task name"):
        make_revision(name="   ")


def test_task_revision_rejects_empty_instructions() -> None:
    with pytest.raises(ValidationError, match="Task instructions"):
        make_revision(instructions="   ")


def test_task_revision_normalizes_name_and_instructions() -> None:
    revision = make_revision(
        name="  Research Task  ",
        instructions="  Complete the research.  ",
    )

    assert revision.name == "Research Task"
    assert revision.instructions == "Complete the research."


def test_task_revision_rejects_non_positive_revision_number() -> None:
    with pytest.raises(ValidationError):
        make_revision(revision_number=0)


def test_task_revision_rejects_empty_constraints() -> None:
    with pytest.raises(ValidationError, match="constraints"):
        make_revision(constraints=["Valid constraint", "   "])


def test_task_revision_is_frozen() -> None:
    revision = make_revision()

    with pytest.raises(ValidationError):
        revision.name = "Changed Task"  # type: ignore[misc]
