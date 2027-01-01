"""SQLAlchemy Core table for checkpoint metadata."""

from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    Table,
)

from icm_platform.infrastructure.persistence.metadata import metadata

checkpoints = Table(
    "checkpoints",
    metadata,
    Column("id", String(255), primary_key=True),
    Column("execution_id", String(255), nullable=False),
    Column("attempt_id", String(255), nullable=False),
    Column(
        "runtime_id",
        String(255),
        ForeignKey("runtimes.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("created_at", String(40), nullable=False),
    Column("storage_ref", String(255), nullable=False, unique=True),
    Column("content_digest", String(64), nullable=False),
    Column("metadata", String, nullable=False),
    ForeignKeyConstraint(
        ["execution_id", "attempt_id"],
        [
            "execution_attempts.execution_id",
            "execution_attempts.id",
        ],
        name="fk_checkpoint_execution_attempt",
        ondelete="CASCADE",
    ),
    CheckConstraint(
        "length(content_digest) = 64",
        name="ck_checkpoint_digest_length",
    ),
)
