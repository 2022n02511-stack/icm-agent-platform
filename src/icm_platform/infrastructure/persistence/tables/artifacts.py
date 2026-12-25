"""SQLAlchemy Core table for artifact persistence."""

from sqlalchemy import (
    Column,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Table,
    Text,
)

from icm_platform.infrastructure.persistence.metadata import metadata

artifacts = Table(
    "artifacts",
    metadata,
    Column("id", String(255), primary_key=True),
    Column("execution_id", String(255), nullable=False),
    Column("attempt_id", String(255), nullable=False),
    Column("name", String(255), nullable=False),
    Column("media_type", String(255), nullable=False),
    Column("content_digest", String(64), nullable=False),
    Column("size_bytes", Integer, nullable=False),
    Column("storage_ref", Text, nullable=False),
    Column("created_at", String(40), nullable=False),
    Column(
        "supersedes_artifact_id",
        String(255),
        ForeignKey("artifacts.id"),
        nullable=True,
    ),
    Column("metadata", Text, nullable=False),
    ForeignKeyConstraint(
        ["execution_id", "attempt_id"],
        ["execution_attempts.execution_id", "execution_attempts.id"],
        ondelete="CASCADE",
        name="fk_artifact_execution_attempt",
    ),
)
