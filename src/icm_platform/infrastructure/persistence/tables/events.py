"""SQLAlchemy Core table for execution event persistence."""

from sqlalchemy import (
    Column,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)

from icm_platform.infrastructure.persistence.metadata import metadata

execution_events = Table(
    "execution_events",
    metadata,
    Column("id", String(255), primary_key=True),
    Column(
        "execution_id",
        String(255),
        ForeignKey("executions.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column(
        "attempt_id",
        String(255),
        nullable=False,
    ),
    Column("correlation_id", String(255), nullable=True),
    Column("sequence", Integer, nullable=False),
    Column("event_type", String(64), nullable=False),
    Column("timestamp", String(40), nullable=False),
    Column("payload", Text, nullable=False),
    ForeignKeyConstraint(
        ["execution_id", "attempt_id"],
        ["execution_attempts.execution_id", "execution_attempts.id"],
        ondelete="CASCADE",
        name="fk_execution_event_execution_attempt",
    ),
    UniqueConstraint(
        "execution_id",
        "sequence",
        name="uq_execution_event_sequence",
    ),
)
