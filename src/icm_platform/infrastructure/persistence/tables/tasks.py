"""SQLAlchemy Core tables for task persistence."""

from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)

from icm_platform.infrastructure.persistence.metadata import metadata

tasks = Table(
    "tasks",
    metadata,
    Column("id", String(255), primary_key=True),
    Column("created_at", String(40), nullable=False),
    Column("current_revision_id", String(255), nullable=True),
    Column("status", String(32), nullable=False),
)

task_revisions = Table(
    "task_revisions",
    metadata,
    Column("id", String(255), primary_key=True),
    Column(
        "task_id",
        String(255),
        ForeignKey("tasks.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("revision_number", Integer, nullable=False),
    Column("name", String(255), nullable=False),
    Column("description", Text, nullable=True),
    Column("instructions", Text, nullable=False),
    Column("input_schema", Text, nullable=True),
    Column("expected_output_schema", Text, nullable=True),
    Column("constraints", Text, nullable=False),
    Column("created_at", String(40), nullable=False),
    UniqueConstraint(
        "task_id",
        "revision_number",
        name="uq_task_revision_number",
    ),
)
