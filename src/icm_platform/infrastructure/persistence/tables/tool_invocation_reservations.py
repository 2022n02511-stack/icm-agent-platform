"""SQLAlchemy Core table for tool invocation reservations."""

from sqlalchemy import Column, ForeignKeyConstraint, String, Table, UniqueConstraint

from icm_platform.infrastructure.persistence.metadata import metadata

tool_invocation_reservations = Table(
    "tool_invocation_reservations",
    metadata,
    Column("id", String(255), primary_key=True),
    Column("execution_id", String(255), nullable=False),
    Column("attempt_id", String(255), nullable=False),
    Column("correlation_id", String(255), nullable=False, unique=True),
    Column("status", String(32), nullable=False),
    ForeignKeyConstraint(
        ["execution_id", "attempt_id"],
        ["execution_attempts.execution_id", "execution_attempts.id"],
        name="fk_tool_invocation_reservation_attempt",
        ondelete="CASCADE",
    ),
    UniqueConstraint(
        "id",
        "execution_id",
        "attempt_id",
        name="uq_tool_invocation_reservation_scope",
    ),
)
