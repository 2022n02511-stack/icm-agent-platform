"""SQLAlchemy Core table for execution event persistence."""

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
        ForeignKey("execution_attempts.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("correlation_id", String(255), nullable=True),
    Column("sequence", Integer, nullable=False),
    Column("event_type", String(64), nullable=False),
    Column("timestamp", String(40), nullable=False),
    Column("payload", Text, nullable=False),
    UniqueConstraint(
        "execution_id",
        "sequence",
        name="uq_execution_event_sequence",
    ),
)
