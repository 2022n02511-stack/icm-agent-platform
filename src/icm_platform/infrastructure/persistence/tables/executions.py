"""SQLAlchemy Core tables for execution persistence."""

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

executions = Table(
    "executions",
    metadata,
    Column("id", String(255), primary_key=True),
    Column("request", Text, nullable=False),
    Column("created_at", String(40), nullable=False),
    Column("status", String(32), nullable=False),
    Column("current_attempt_id", String(255), nullable=True),
)

execution_attempts = Table(
    "execution_attempts",
    metadata,
    Column("id", String(255), primary_key=True),
    Column(
        "execution_id",
        String(255),
        ForeignKey("executions.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("attempt_number", Integer, nullable=False),
    Column("status", String(32), nullable=False),
    Column("created_at", String(40), nullable=False),
    Column("started_at", String(40), nullable=True),
    Column("finished_at", String(40), nullable=True),
    Column("recovered_from_attempt_id", String(255), nullable=True),
    UniqueConstraint(
        "execution_id",
        "attempt_number",
        name="uq_execution_attempt_number",
    ),
    UniqueConstraint(
        "execution_id",
        "id",
        name="uq_execution_attempt_execution_id_id",
    ),
)
